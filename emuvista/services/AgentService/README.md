# AgentService

Runs each person inside a bound SEED host with a selected agent framework.
See [design.md](../../../docs/agent-service/design.md) for the architecture and the
`createpeople → createworld → createagent` workflow.

```python
agents = AgentService(tools=tools, model_settings={
    'LLM_MODEL': 'my-model',
    'LLM_BASE_URL': 'http://192.0.2.10:8000/v1',
})
emu.addBinding(Binding(agents.clock.vnode, action=Action.NEW,
                      filter=Filter(asn=171, nodeName=agents.clock.vnode, ip='10.171.0.79')))
agent = agents.createagent(person, framework='dsh')
# Optional: agent.setTools(['email', 'shop'])
emu.addLayer(agents)
emu.addBinding(Binding(agent.vnode, filter=Filter(asn=171, nodeName='host_0')))
```

`createagent(config, framework='langchain')` stores one person's structured
configuration and creates the corresponding `AgentServer` subclass. Use
`framework='dsh'` for DeepSeek Harness. It assigns a free virtual node name (`agent_1`,
`agent_2`, ...), available as `agent.vnode`; normal SEED binding chooses the host.
Creation does not run a model or create application accounts.

The deployment object stores the complete personal metadata once in `_persona`;
installation writes that metadata directly into the runtime configuration. Each framework uses the stored metadata to configure the resident. Optional setters include:

- `setPersona(dict)`: store the given dictionary of personal information and private
  `accounts`, plus initial `knowledge` and `possessions` when required by the example.
  During configuration, AgentService validates the persona and sets the default
  node display name from it.
- `setTools(list)`: select whole Skills for DSH or individual action names for LangChain.
  E99 makes all available tools accessible to each resident.

`person['id']` is a stable identifier, independent of names and deployment slots.
Runtime memory and events use that person ID. The lower-level
`install(vnode, framework='langchain').setPersona(person)` lets callers supply
their own virtual node name. Configure before render. Normal SEED binding
gives each Agent its own container.

Each server subclass calls `_installSoul`, then installs its execution framework
and tools. The [DSH plugin](AgentTemplates/DshTemplates.py) calls the resident’s
Python cognition process (`cognition.py`) before each step. AgentSoul provides a
reference, and DSH chooses the action. The [LangChain path](LangChainAgentServer/resident.py)
retains its separate act/wait choice. Each device saves personal memory under
`state/soul.json` alongside its own framework history.

The LangChain application uses a native LangGraph resident graph, a LangChain
conversation subgraph, SQLite checkpoints, summarization and per-activity model
call budgets. One native graph execution owns observation, activity, waiting and
continuation. There is no external loop issuing new tasks. Runtime memory defaults
to `/var/lib/emuvista-agent/state/langgraph.sqlite`; E99's `--state` preserves it.

The DSH application installs the pinned DeepSeek Harness package during the node
build and uses its native agent loop, Skills, Bash tool and JSONL sessions.
DSH loads the service's checked-in `SKILL.md` and runs its script through Bash.
The resident selects a command and passes the required inputs, including its own
application credentials. The script calls the service and writes a structured
observation for Monitor.

Both frameworks can use the same OpenAI-compatible endpoint. AgentSoul also
needs non-streaming Chat Completions with JSON object output. The local embedding
model comes from a shared read-only host cache or the image build.
See the [EmuVista architecture guide](../../../docs/agent-service/architecture.md)
for how resident decisions, agent frameworks, and world services fit together.

AgentService owns one native `ClockServer`, available as `agents.clock`. Bind its
virtual node to a separate host using the normal SEED binding API. Installation
starts an HTTP time server and an image health check, and supplies its internal
address to every Agent. No per-Agent clock configuration is needed.
DSH subscribes to `/ticks` for passive state changes and reads `/time` at every step. LangChain also uses it
for rest deadlines. Native DSH reminders use the container clock, which follows
the same host time. ClockServer is not registered as a tool.

`model_settings` accepts model options as a dictionary and defaults to the host
environment. Set `LLM_API_KEY` in the environment that starts Docker Compose.
SeedEmu passes the key to the agent containers at startup.

Configured application instances export `getAgentTools()` or supply
`ToolPackage(name, source, configuration=...)`. The export contains the tool source
and a `configuration` map keyed by instance name. Exports of the same package
merge instance settings. DSH installs one Skill per package by default.
With `per_instance=True`, it installs a Skill for each configured instance and
fills in `${instance}` and `${display_name}` in its `SKILL.md`. For example,
`agent.setTools(['email', 'south-bank'])` installs one mail client and
South Bank's app. Each bank app uses its own directory name to select its provider.
Pass packages as `tools=` or use `addToolsFrom` and `addPkiTools` before rendering.
Email publishes a standalone DSH Skill at `app/skill/`. Its script uses system
Python and reads the mailbox settings from the device configuration.
Skills under `tools/skills/<package-name>/` use the shared Python clients.
LangChain loads its own `tools.json` and Python handlers.

For DSH device notifications, a tool package can export `notifications`
with an `entrypoint` relative to its source and optional `npm_requirements`.
The entrypoint exports
`listen({account, providers, notify, reportError, signal})`. It calls
`notify({source, type, text, event_id, person})` when its service reports an event.
Supply a stable `event_id` for deduplication and a sender in `person` when known.
The device queues the observation and returns the accepted message ID.
Only an `act` decision supplies an objective to the SDK session. The receiver
uses `signal` to stop listening.
For example, the social app listens to Mastodon's notification stream and
reports mentions and new followers as `mention` and `follow` events.

The system prompt uses the resident's profile, initial knowledge and asset
descriptions. DSH Skills that require a login accept credentials over stdin.
Email uses the device mailbox. The social Skill uses the access token stored
on the device. LangChain reads credentials from its execution context.
Each service enforces its own authentication and authorization.

DSH and its tools run as the device's `node` user with passwordless `sudo`.
Other frameworks use the node image's default user.
Starting the container starts the framework.

Each completed tool call adds one `tool_call` JSON line to
`/var/lib/emuvista-agent/agent.log` with arguments, result, status, completion
time and duration. Email writes this record directly and masks credentials and
verification codes. The [E99 dashboard](../../../experiments/E99_virtual_world_with_agents/)
reads the log to show completed calls and resident activity.
