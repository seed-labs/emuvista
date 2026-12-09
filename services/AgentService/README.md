# AgentService

Runs each person inside a bound SEED host with a selected agent framework.
See [design.md](../../docs/agent-service/design.md) for the architecture and the
`createpeople → createworld → createagent` workflow.

```python
agents = AgentService(tools=tools, environment_file='.env')
emu.addBinding(Binding(agents.clock.vnode, action=Action.NEW,
                      filter=Filter(asn=171, nodeName=agents.clock.vnode, ip='10.171.0.79')))
agent = agents.createagent(person, framework='dsh')
# Optional: agent.setTools(['email.inbox', 'email.send'])
emu.addLayer(agents)
emu.addBinding(Binding(agent.vnode, filter=Filter(asn=171, nodeName='host_0')))
```

`createagent(config, framework='langchain')` copies one person's structured
configuration and creates the corresponding `AgentServer` subclass. Use
`framework='dsh'` for DeepSeek Harness. It assigns a free virtual node name (`agent_1`,
`agent_2`, ...), available as `agent.vnode`; normal SEED binding chooses the host.
Creation does not run a model or create application accounts.

The deployment object stores the complete personal metadata once in `_persona`;
installation writes that metadata directly into the runtime configuration. The
runtime context exposes personal members to tools. Optional setters remain available:

- `setPersona(dict)`: personal information and private `accounts`, plus initial
  `knowledge` and `possessions` when required by the example.
- `setTools(list)`: select registered tool names. All registered tools are available
  by default. E99 gives every person the same tools and their own accounts.

`person['id']` is a stable identifier, independent of names and deployment slots.
Runtime memory and events use that person ID. The lower-level
`install(vnode, framework='langchain').setPersona(person)` lets callers supply
their own virtual node name. Configure before render. Normal SEED binding
gives each Agent its own container.

Each server subclass installs its framework and reuses the service tool
packaging code in `AgentServer`. The subclass configures how residents invoke
those tools, where the framework stores sessions, and how the process starts.

The LangChain application uses a native LangGraph resident graph, a LangChain
conversation subgraph, SQLite checkpoints, summarization and per-activity model
call budgets. One native graph execution owns observation, activity, waiting and
continuation. There is no external loop issuing new tasks. Runtime memory defaults
to `/var/lib/emuvista-agent/state/langgraph.sqlite`; E99's `--state` preserves it.

The DSH application installs the pinned DeepSeek Harness package during the node
build and uses its native agent loop, Skills, Bash tool and JSONL sessions. Each
service Skill describes the permitted operations and provides a script that calls
the same Python handlers as LangChain. The script selects its handler from the
subcommand definitions, reads the resident's local credentials, and writes its
own JSON observations for Monitor.
An OpenAI-compatible streaming endpoint lets both frameworks use the
same `.env` values. See the [DSH deployment and runtime guide](../../docs/agent-service/dsh.md)
for the path from framework selection to startup and how to follow a running resident.

AgentService owns one native `ClockServer`, available as `agents.clock`. Bind its
virtual node to a separate host using the normal SEED binding API. Installation
starts an HTTP time server and an image health check, and supplies its internal
address to every Agent. No per-Agent clock configuration is needed.
Before each model decision, the framework reads `context.clock.now()` over HTTP
and includes the current UTC time in that request. LangChain also uses this clock
for rest deadlines. Native DSH reminders use the container clock, which follows
the same host time. ClockServer is not registered as a tool.

`environment_file` is read-only mounted at startup. Only `LLM_*` and `AGENT_*`
settings are loaded; API keys are not copied into images. Set `LLM_API_KEY`,
`LLM_BASE_URL` and `LLM_MODEL` in the example's `.env`.

Configured application instances export `getAgentTools()` or supply
`ToolPackage(name, source, configuration=...)`. The export contains the tool source
and a `configuration` map keyed by instance name. Exports of the same package
merge instance settings, so two banks share one tool implementation.
The shared catalog can be passed as `tools=`; existing `addToolPackage`,
`addToolsFrom`, `addNetworkTools` and `addPkiTools` helpers also register packages
at Service level. Each package owns `tools.json`, Python handlers and dependencies.
Handlers use `handler(arguments, context)`. Personal account credentials come from
`context.accounts`; service addresses and routing data come separately
from `context.tool_config[package_name]`. Handlers combine them for protocol calls.
Bundle configuration never enters the persona or system prompt. Tool source is
framework-independent.

For DSH device notifications, a tool package can also export `notifications`
with an `entrypoint` relative to its source, `requires_tool`, and optional
`npm_requirements`. The entrypoint exports
`listen({account, providers, notify, reportError, signal})`. It calls
`notify({source, type, text, event_id})` when its service reports an event.
`event_id` is optional. The resident sends the notification as one observation
through the official SDK and returns the accepted message ID. The receiver
uses `signal` to stop listening.

The framework renders a system prompt at startup from the structured profile,
initial knowledge and asset descriptions. E99 does not prebuild an `instructions`
string. Private credentials and asset delivery payloads stay out of that prompt.
Account credentials stay
in the runtime context and are redacted from observable events. Simulated email,
bank and payment clients use SMTP, IMAP and HTTP. Full business arguments/results, including mail bodies, are retained in logs. Applications still
enforce authentication and business permissions; selecting a tool is not account
authorization or a sandbox for arbitrary framework code.

DSH and its tools run as the device's `node` user with passwordless `sudo`.
Other frameworks use the node image's default user.
Starting the container starts the framework. Logs are in
`/var/lib/emuvista-agent/agent.log`. The E99 dashboard reads events and shop orders,
not checkpoint tables. See [E99](../../experiments/E99_virtual_world_with_agents/) for startup.
