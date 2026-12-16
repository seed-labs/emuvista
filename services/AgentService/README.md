# AgentService

Runs each person inside a bound SEED host with a selected agent framework.
See [design.md](../../docs/agent-service/design.md) for the architecture and the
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

Each server subclass installs its framework, stages application files and
configures its own startup and session storage.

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

Both frameworks can use the same OpenAI-compatible streaming endpoint.
See the [DSH deployment and runtime guide](../../docs/agent-service/dsh.md)
for the path from framework selection to startup and how to follow a running resident.

AgentService owns one native `ClockServer`, available as `agents.clock`. Bind its
virtual node to a separate host using the normal SEED binding API. Installation
starts an HTTP time server and an image health check, and supplies its internal
address to every Agent. No per-Agent clock configuration is needed.
Before each model decision, the framework reads `context.clock.now()` over HTTP
and includes the current UTC time in that request. LangChain also uses this clock
for rest deadlines. Native DSH reminders use the container clock, which follows
the same host time. ClockServer is not registered as a tool.

`model_settings` accepts model options as a dictionary and defaults to the host
environment. Set `LLM_API_KEY` in the environment that starts Docker Compose.
SeedEmu passes the key to the agent containers at startup.

Configured application instances export `getAgentTools()` or supply
`ToolPackage(name, source, configuration=...)`. The export contains the tool source
and a `configuration` map keyed by instance name. Exports of the same package
merge instance settings, so two banks share one tool implementation.
Pass packages as `tools=` or use `addToolsFrom` and `addPkiTools` before rendering.
A service publishes a DSH Skill at `tools/skills/<package-name>/`, with a
`SKILL.md` and one or more scripts. LangChain loads its own `tools.json` and
Python handlers. Both paths can reuse the service's protocol clients.

For DSH device notifications, a tool package can export `notifications`
with an `entrypoint` relative to its source and optional `npm_requirements`.
The entrypoint exports
`listen({account, providers, notify, reportError, signal})`. It calls
`notify({source, type, text, event_id})` when its service reports an event.
`event_id` is optional. The resident sends the notification as one observation
through the official SDK and returns the accepted message ID. The receiver
uses `signal` to stop listening.

The system prompt uses the resident's profile, initial knowledge and asset
descriptions. For DSH it also includes that resident's simulated application
logins. The model passes credentials to scripts over stdin; the social Skill
instead uses the access token stored on the device, as a signed-in app does. LangChain reads
credentials from its execution context. Monitor redacts credentials and retains
business arguments and results, including mail bodies. Application permissions
are enforced by the service's own authentication and authorization.

DSH and its tools run as the device's `node` user with passwordless `sudo`.
Other frameworks use the node image's default user.
Starting the container starts the framework. Logs are in
`/var/lib/emuvista-agent/agent.log`. The E99 dashboard reads events and shop orders,
not checkpoint tables. See [E99](../../experiments/E99_virtual_world_with_agents/) for startup.
