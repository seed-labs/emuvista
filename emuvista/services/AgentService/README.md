# AgentService

Runs each person inside a bound SEED host with a selected agent framework.
Select the clock with `setClock()` before rendering. H99 provides [ClockService](../ClockService/).
See [design.md](../../../docs/agent-service/design.md) for the architecture and the
`createpersonas → createworld → createagent` workflow.

```python
agents = AgentService(HERE / '.env')
agents.setClock(emu.getLayer('ClockService'))
for system in systems.values():
    agents.addToolsFrom(system)
agent = agents.createagent(persona)
# Optional: agent.setTools(['email', 'shop'])
emu.addLayer(agents)
emu.addBinding(Binding(agent.vnode, filter=Filter(asn=171, nodeName='host_0')))
```

`createagent(config, framework='dsh')` stores one person's structured
configuration and creates the corresponding `AgentServer` subclass. Use
`framework='langchain'` to select LangChain. It assigns a free virtual node name (`agent_1`,
`agent_2`, ...), available as `agent.vnode`; normal SEED binding chooses the host.
Creation does not run a model or create application accounts.

The deployment object stores the resident's metadata in `_persona`. DSH uses it to
render the system prompt. The `persona` entry in `config.json` keeps only the ID,
name, background and application accounts used by the Monitor, Skills and notification clients.

- `setPersona(dict)`: store the given dictionary of personal information and private
  `accounts`, plus initial `knowledge` and `possessions` when required by the example.
  During configuration, AgentService rejects duplicate resident IDs and uses
  `persona['name']` as the node display name.
- `setTools(list)`: select whole Skills for DSH or individual action names for LangChain.
  E99 makes all available tools accessible to each resident.

`person['id']` is a stable identifier, independent of names and deployment slots.
Runtime memory and events use that person ID. The lower-level
`install(vnode).setPersona(person)` lets callers supply
their own virtual node name. Configure before render. Normal SEED binding
gives each Agent its own container.

Each server installs the framework profile separately from AgentSoul.
DSH uses the resident background and interview overview in its system prompt.
AgentSoul receives simulation time and new events. The [DSH profile](AgentTemplates/DshTemplates.py) registers two plugins.
`main.mjs` starts the SDK and handles device notifications and session status.
`agentsoul.mjs` embeds CPython through [node-calls-python](https://github.com/hmenyus/node-calls-python)
and creates one [AgentSoul](../../agentsoul/agent_soul.py) per resident. Clock ticks
and pre-step observations share this object. DSH makes the action decision.
The [LangChain path](LangChainAgentServer/resident.py)
retains its separate act/wait choice. Each device saves personal memory under
`state/soul.json` alongside its own framework history.

The LangChain application uses a native LangGraph resident graph, a LangChain
conversation subgraph, SQLite checkpoints, summarization and per-activity model
call budgets. One native graph execution owns observation, activity, waiting and
continuation. There is no external loop issuing new tasks. Runtime memory defaults
to `/home/node/emuvista/state/langgraph.sqlite`; E99's `--state` preserves it.

The DSH application installs the pinned DeepSeek Harness package during the node
build and uses its native agent loop, Skills, Bash tool and JSONL sessions.
DSH loads the service's checked-in `SKILL.md` and runs its script through Bash.
The resident selects a command and passes the required inputs, including its own
application credentials. The script returns its result to DSH, which records it in
the resident’s session.

Both frameworks can use the same OpenAI-compatible endpoint. AgentSoul also
needs non-streaming Chat Completions with JSON object output. The local embedding
model comes from a shared read-only host cache or the image build.
See the [EmuVista architecture guide](../../../docs/agent-service/architecture.md)
for how resident decisions, agent frameworks, and world services fit together.

AgentService resolves the selected clock's `getURL()` during installation, after
SEED has bound the hosts. Each framework receives only the URL.
DSH subscribes to `/ticks` for passive state changes and reads `/time` at every step. LangChain also uses it
for rest deadlines. Native DSH reminders use the container clock, which follows
the same host time. ClockServer is not registered as a tool.

`AgentService` reads the experiment's [model settings](../../../experiments/E99_virtual_world_with_agents/.env.example)
from the supplied path (default `.env` in the working directory). Interviews can
reuse `agents.model_settings`. At install time, the service mounts that file
read-only at `/home/node/.env` on each resident. Node loads the file
with `--env-file`. The SDK selects the provider and model, the DSH profile
reads the connection settings via `!!js`, and AgentSoul inherits the same
environment. LangChain loads the file with python-dotenv. Keep unrelated
secrets out of this file.

On a DSH device, `~` is `/home/node`. DSH discovers Skills in
`~/.agents/skills/`. The resident's files live together in `~/emuvista/`.

| Path under `~/emuvista/` | Contents |
| --- | --- |
| `agentsoul/` | Python AgentSoul package |
| `persona/` | Optional Markdown archive with this resident’s `wiki/` and `raw/` |
| `framework/`, `config.json` | SDK launcher, AgentSoul plugin, profile and device settings |
| `state/` | AgentSoul checkpoint and DSH sessions |
| `agent.log` | Process, notification and AgentSoul events |

Use `agents.addToolsFrom(system)` before rendering. Each system's
`getAgentTools()` returns an [AgentApp](AgentApp.py) or `None` for
a system without an app. The app describes its source directory, dependencies,
notification client and a `configuration` map keyed by instance name. AgentService
merges instance settings for the same app. The paths `skill` and `tools` default
to the corresponding subdirectories under `source`.
DSH installs one Skill per app by default.
With `per_instance=True`, it installs a Skill for each configured instance and
fills in `${instance}` and `${display_name}` in its `SKILL.md`. For example,
`agent.setTools(['email', 'south-bank'])` installs one mail client and
South Bank's app. Each bank app uses its own directory name to select its provider.
The Monitor lists installed `SKILL.md` files. A background receiver can still
deliver notifications when its Skill is absent. Scripts and AgentSoul use
`persona.id` for the resident's session, activity log and saved memory.

Each Skill keeps its Python entry point and helper modules together in
`scripts/`. DSH copies the Skill directory without copying the LangChain handlers.
Payment and Stock use the selected bank's installed client for card authorization.
Shop uses the installed Payment client at checkout.

Email publishes a standalone DSH Skill at `app/skill/`. Its script uses system
Python and reads the mailbox settings from the device configuration.
Each application owns its protocol client and error messages.
LangChain loads its own `tools.json` and Python handlers.

For DSH device notifications, an app can declare `notifications`
with an `entrypoint` relative to its source and optional `npm_requirements`.
The entrypoint exports
`listen({account, providers, notify, reportError, signal})`. It calls
`notify({source, type, text, event_id, person})` when its service reports an event.
Supply a stable `event_id` for deduplication and a sender in `person` when known.
Apps that poll for changes can also use the shared `watch` function to keep a cursor,
deduplicate events and retry failures. Streaming clients can call `notify` directly.
The device delivers the notification to the resident's DSH inbox. The plugin
passes new observations to AgentSoul at pre-step. The receiver stops on `signal`.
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

DSH stores tool calls and results in the resident's compressed session under
`state/dsh/sessions/`. The [E99 dashboard](../../../experiments/E99_virtual_world_with_agents/)
decompresses changed session data on the host and pairs events by call ID.
It reads process and cognition events from
`agent.log`. Skills only return results to the caller.

The resident receives the original business data, including verification codes.
Use simulation credentials only. Commands and results may contain those values.
