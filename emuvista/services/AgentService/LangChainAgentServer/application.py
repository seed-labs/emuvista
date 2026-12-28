"""Native checkpointed resident graph, generated into each Agent image at install."""

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import random
import signal
import threading
from typing import TypedDict

from dotenv import load_dotenv
from langchain.agents import AgentState, create_agent
from langchain.agents.middleware import ModelCallLimitMiddleware, SummarizationMiddleware, wrap_model_call
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import StructuredTool
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph

from resident import ObservationFailed, Resident
from emuvista_agent.events import JsonEvents
from emuvista_agent.persona import build_system_prompt, number
from emuvista_agent.runtime import AgentContext


class ConversationState(AgentState):
    cycle: int
    moment_started: float


class ResidentState(TypedDict, total=False):
    # A subgraph returns its complete, framework-managed message state, including
    # summaries/removals. Replace that channel rather than resurrecting old messages.
    messages: list
    cycle: int
    moment_started: float
    wake_at: float
    rest_reason: str
    failures: int
    acting: bool
    scheduled: bool
    retry_event: dict | None
    natural_wake: bool


class ResidentStopped(Exception):
    """End a local process without losing the framework's last checkpoint."""


def observation(value, limit=12000):
    encoded = json.dumps(value, ensure_ascii=False, default=str)
    return encoded if len(encoded) <= limit else json.dumps({'truncated': True, 'preview': encoded[:limit]})


def build_graph(context, model, checkpoints, stop, *, default_rest=120, maximum=0,
                model_limit=9, summarize=True, summary_trigger=40):
    """Assemble native graph nodes/subgraph; no external per-moment invoke loop."""
    counters = {'calls': 0, 'error': None, 'first_cycle': None}
    translated = []
    aliases = set()
    tool_aliases = context.config['framework']['tool_aliases']
    for definition in context.tools.list():
        name = definition['name']
        alias = tool_aliases[name]
        if alias in aliases:
            raise ValueError('tool name alias collision')
        aliases.add(alias)

        def bind(actual):
            def dispatch(**arguments):
                if stop.is_set():
                    raise ResidentStopped()
                try:
                    if actual == 'game.command':
                        return observation(resident.game_command(context, arguments))
                    return observation(context.tools.invoke(actual, arguments))
                except ResidentStopped:
                    raise
                except Exception as error:
                    return observation(getattr(error, 'result', {'error': str(error)}))
            return dispatch

        translated.append(StructuredTool.from_function(
            func=bind(name), name=alias, description=definition['description'],
            args_schema=definition['input_schema'], return_direct=name == 'life.rest',
        ))

    @wrap_model_call
    def model_observation(request, handler):
        if stop.is_set():
            raise ResidentStopped()
        counters['calls'] += 1
        try:
            return handler(request)
        except ResidentStopped:
            raise
        except Exception as error:
            # Only model failures become a pause. Application calls are never
            # automatically retried here, since they may already have succeeded.
            counters['error'] = str(error)
            context.emit('moment_failed', error=str(error))
            return AIMessage(content='The model connection was interrupted. Rest before continuing.',
                             additional_kwargs={'emuvista_error': True})

    middleware = [ModelCallLimitMiddleware(run_limit=model_limit, exit_behavior='end')]
    if summarize:
        middleware.append(SummarizationMiddleware(model=model, trigger=('messages', summary_trigger),
                                                  keep=('messages', min(20, summary_trigger // 2))))
    middleware.append(model_observation)
    conversation = create_agent(
        model, tools=translated, system_prompt=build_system_prompt(context.persona),
        middleware=middleware, state_schema=ConversationState,
    )

    def generate(messages, *, response_format):
        return model.invoke(messages, response_format=response_format).content

    resident = Resident(context.config, generate, context.emit)

    def wake(state):
        if stop.is_set():
            raise ResidentStopped()
        cycle = state.get('cycle', 0) + 1
        if counters['first_cycle'] is None:
            counters['first_cycle'] = cycle
        counters.update(calls=0, error=None)
        if state.get('retry_event'):
            event = state['retry_event']
        elif state.get('natural_wake') or resident.wake_if_rested(context):
            event = {'source': 'device', 'type': 'natural_wake', 'text': '我已经睡够了，自然醒来并起床了。'}
        elif state.get('scheduled'):
            event = {'source': 'schedule', 'type': 'due', 'text': state['rest_reason']}
        else:
            text = 'Your device has started.' if cycle == 1 else 'Time has passed since your last observation.'
            event = {'source': 'device', 'type': 'started' if cycle == 1 else 'elapsed', 'text': text}
        try:
            action = resident.observe([event], lambda: context.clock.now().isoformat())
        except ObservationFailed:
            return {'cycle': cycle, 'acting': False, 'retry_event': event}
        if action is None:
            return {'cycle': cycle, 'acting': False, 'retry_event': None}
        context.emit('waking', cycle=cycle, observation_id=action['observation_id'])
        return {'cycle': cycle, 'acting': True, 'retry_event': None, 'moment_started': resident.observed_at.timestamp(),
                'messages': [*state.get('messages', []), HumanMessage(content=action['objective'])]}

    def plan_rest(state):
        now = context.clock.now().timestamp()
        if not state['acting']:
            return {'wake_at': now + default_rest, 'scheduled': False}
        selected = None
        for message in reversed(state['messages']):
            if isinstance(message, ToolMessage) and message.name == 'life__rest':
                try:
                    value = json.loads(message.content)
                    if value.get('setAt', 0) >= state['moment_started']:
                        selected = value
                except (ValueError, TypeError):
                    pass
                break
        failed = counters['error'] is not None
        resident.finish('Execution interrupted. Check before retrying.' if failed else
                        'Activity ended. Only receipts confirm changes.')
        failures = state.get('failures', 0) + 1 if failed else 0
        seconds = min(1800, default_rest * 2**min(failures - 1, 4)) if failed else default_rest
        wake_at = selected['wakeAt'] if selected and not failed else now + seconds
        reason = (selected['reason'] if selected and not failed else
                  'Model connection interrupted; retry later' if failed else 'Time between activities')
        last_model = next((message for message in reversed(state['messages'])
                           if isinstance(message, AIMessage)), None)
        reflection = last_model.content if last_model and not last_model.tool_calls else reason
        if not failed:
            context.emit('moment_completed', cycle=state['cycle'], message=reflection,
                         model_calls=counters['calls'], outcome='finished')
        context.emit('recovering' if failed else 'resting', cycle=state['cycle'], reason=reason,
                     seconds=round(max(0, wake_at - now), 1),
                     wake_at=datetime.fromtimestamp(wake_at, timezone.utc).isoformat())
        return {'wake_at': wake_at, 'rest_reason': reason, 'failures': failures,
                'scheduled': bool(selected and not failed)}

    def should_continue(state):
        if stop.is_set():
            return END
        first = counters['first_cycle']
        if maximum and first is not None and state.get('cycle', 0) - first + 1 >= maximum:
            return END
        return 'wait'

    def wait(state):
        while True:
            now = context.clock.now()
            remaining = state.get('wake_at', 0) - now.timestamp()
            if remaining <= 0:
                return {'natural_wake': False}
            if not resident.soul.sleeping:
                if stop.wait(remaining):
                    raise ResidentStopped()
                return {'natural_wake': False}
            if resident.wake_if_rested(context, now):
                return {'natural_wake': True}
            if stop.wait(min(60, remaining)):
                raise ResidentStopped()

    graph = StateGraph(ResidentState)
    graph.add_node('wake', wake)
    graph.add_node('act', conversation)
    graph.add_node('plan_rest', plan_rest)
    graph.add_node('wait', wait)
    graph.add_edge(START, 'wake')
    graph.add_conditional_edges('wake', lambda state: 'act' if state['acting'] else 'plan_rest',
                                ['act', 'plan_rest'])
    graph.add_edge('act', 'plan_rest')
    graph.add_conditional_edges('plan_rest', should_continue, {'wait': 'wait', END: END})
    graph.add_edge('wait', 'wake')
    return graph.compile(checkpointer=checkpoints)


def main():
    load_dotenv(Path.home() / '.env', interpolate=False, override=True)
    context = AgentContext.load()
    context.observer = JsonEvents(context.identity)
    context.emit('run_started', framework='langchain')
    stop = threading.Event()
    previous_signals = {}
    try:
        key, model_name = os.environ.get('LLM_API_KEY', ''), os.environ.get('LLM_MODEL', '')
        if not key or not model_name:
            raise RuntimeError(
                'Set LLM_API_KEY and LLM_MODEL in the experiment .env before starting agents')
        steps = number('AGENT_MAX_STEPS', 20, 4, 100, integer=True)
        maximum = number('AGENT_MAX_CYCLES', 0, 0, 1000000, integer=True)
        default_rest = number('AGENT_DEFAULT_REST_SECONDS', 120, 30, 1800)
        startup_delay = number('AGENT_START_DELAY_SECONDS', 10, 0, 3600)
        for name in (signal.SIGINT, signal.SIGTERM):
            previous_signals[name] = signal.signal(name, lambda *_: stop.set())
        model = ChatOpenAI(model=model_name, api_key=key, base_url=os.environ.get('LLM_BASE_URL') or None,
                           timeout=45, max_retries=2)
        framework = context.config['framework']
        path = Path(framework['checkpoint'])
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        legacy = path.parent / 'experience.json'
        if legacy.exists() and not path.exists():
            context.emit('memory_format_changed',
                         message='Legacy JSON memory is retained but not imported into native checkpoints.')
        with SqliteSaver.from_conn_string(str(path)) as checkpoints:
            graph = build_graph(context, model, checkpoints, stop, default_rest=default_rest,
                                maximum=maximum, model_limit=max(1, (steps - 2) // 2))
            # This is a lifetime limit for the resident graph's native execution,
            # not a model/tool budget. Each activity has its own native call limit.
            config = {'configurable': {'thread_id': framework['thread_id']},
                      'recursion_limit': 2**63 - 1}
            snapshot = graph.get_state(config)
            context.emit('resident_started', mode='continuous', remembered_moments=snapshot.values.get('cycle', 0),
                         memory='langgraph-sqlite', resuming=bool(snapshot.next))
            if snapshot.next:
                context.emit('framework_resumed', nodes=list(snapshot.next))
            else:
                seconds = max(0, snapshot.values.get('wake_at', 0) - context.clock.now().timestamp()
                              ) if snapshot.values else random.uniform(0, startup_delay)
                context.emit('starting', seconds=round(seconds, 1))
                if stop.wait(seconds):
                    raise ResidentStopped()
            # One framework invocation owns the whole resident execution. On
            # restart LangGraph resumes its native pending checkpoint, if present.
            graph.invoke(None if snapshot.next else (dict(snapshot.values) or {'messages': [], 'cycle': 0}), config=config,
                         durability='sync')
        context.emit('resident_stopped', reason='Optional cycle limit reached')
        context.emit('run_finished', status='complete')
        return 0
    except ResidentStopped:
        context.emit('resident_stopped', reason='Signal received; native checkpoint retained')
        context.emit('run_finished', status='complete')
        return 0
    except Exception as error:
        context.emit('run_failed', status='failed', error=str(error))
        return 1
    finally:
        for name, handler in previous_signals.items():
            signal.signal(name, handler)


if __name__ == '__main__':
    raise SystemExit(main())
