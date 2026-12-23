# AgentService design

The world is assembled in three stages: `createpersonas`, `createworld` and
`createagent`. A person describes who someone is. The world supplies infrastructure
and its Services/Bundles independently of people. Agent creation combines the two,
resolves personal account access and gives each person an execution environment
and a selected agent framework inside the simulation.

## Status and scope

AgentService and E99 implement single-person creation and deployment-time
framework generation described here. E99 loads people through `createpersonas`,
imports H99's `createworld`, and calls
`AgentService.createagent` for each person. The [persona module](../../emuvista/persona/) can enrich
the roster with generated interviews before any services are created.

The normal entrypoint is `agent = agentservice.createagent(config, framework='dsh')`,
with one person's structured configuration. It creates the corresponding
`AgentServer` subclass, assigns its virtual node name, and grants all registered
tools by default. Optional setters apply before rendering.

- `setPersona(persona)`
- `setTools(tools)`

Other settings use defaults within the framework integration or existing experiment
configuration. Additional Agent APIs should be introduced only when a concrete
requirement appears. Normal SEED service installation, node binding, rendering
and compilation remain part of deployment.

Top-level code declares metadata, objects and their relationships. Each object
stores those declarations. Framework- and compiler-specific deployment code reads
the metadata during configure/install to generate actual files and commands.

## Three stages of world creation

```mermaid
flowchart LR
    Roster["personas.json<br/>Stable IDs and backgrounds"] --> People["createpersonas"]
    Stories["Optional interviews<br/>Generate or reuse"] --> People
    People --> Initial["initialize_accounts"]
    Settings["initial.json<br/>Accounts, contacts and inventory"] --> Initial
    Infrastructure --> Initial
    World["H99 createworld<br/>Native SEED infrastructure"] --> Infrastructure["Emulator and business service configuration"]
    World --> Clock["ClockService<br/>Shared simulation time"]
    Clock --> Install
    Initial --> Setup["Each selected system<br/>initialize(residents)"]
    Setup --> Agents["createagent<br/>Combine people and world"]
    Infrastructure --> Tools["AgentApp<br/>Private instance configuration"]
    Tools --> Install
    Agents --> Personas["Agent members<br/>Identity, accounts, knowledge and possessions"]
    Personas --> Install["SEED configure / install<br/>Generate framework deployment files"]
    Install --> Compile["Compile and build images"]
    Compile --> Run["Start containers<br/>Agents operate inside the world"]
    Run -.-> Collect["Read-only data collection"]
```

### createpersonas: describe the people

The input roster supplies a UUID and basic profile for each resident. A person is independent of the framework used to run them and of the
container on which they will eventually live.

```json
{
  "personas": [
    {
      "id": "4de4ceb9-78be-4d9b-8236-6d080b70d1f9",
      "name": "Alice",
      "background": "Alice enjoys photography and getting to know people.",
      "interests": ["photography", "cooking"],
      "relationships": [{"person": "18d0a020-1e17-4603-bd52-e3fa5e2d3e85", "relationship": "friend"}]
    },
    {
      "id": "18d0a020-1e17-4603-bd52-e3fa5e2d3e85",
      "name": "Bob",
      "background": "Bob enjoys music and considers purchases carefully.",
      "interests": ["music", "games"]
    }
  ]
}
```

The stable `id` identifies the person independently of their name, mailbox, bank
account or deployment host. E99 uses canonical UUIDs generated once and saved in
`personas.json`; loading a file never generates replacement IDs. Names can change
or repeat. Runtime event identity, framework threads and saved-memory directories
use the person ID. Virtual node and container names describe deployment only.

The [interview generator](../../emuvista/persona/) uses only name,
background, interests, relationships and a separate seed story. `createpersonas`
can generate and resume interviews with a seed manifest or load a previously
compiled archive by UUID. It checks that the source profile still matches.

| Material | Installation and use |
| --- | --- |
| Stable background and interview overview | DSH includes these fields in the resident system prompt. |
| Topic notes with source question IDs | The compiler keeps the structured notes on the host and installs their Markdown pages for on-demand reading. |
| Full interview and linked Wiki | AgentServer copies the resident's own archive, preserving relative links. Residents can consult the original wording using DSH Bash or LangChain `persona.read`. |

AgentSoul starts with empty memory or resumes the resident’s checkpoint.
Its model receives no profile or interview prefix. Credentials and service configuration stay outside interview generation.

### Preparing the initial context

After world creation, E99 pairs each person with their entry in `initial.json`
by UUID. It calls `initialize(residents)` once on every selected system.
The list contains `(person, settings)` pairs.

Implement this method on the Bundle, Service or Server returned by H99.
Read the system's starting data from `settings` and use its existing configuration
methods to declare users and assets. Add only the resident-facing fields to
`person['accounts']`, `person['knowledge']` and `person['possessions']`.
Treat the input settings as read-only. Resolve dependencies on other systems
during configuration or installation so the initialization order can vary.

For example, ShopServer keeps products and delivery contents in its store
configuration. The owner sees the store name. During installation ShopServer
resolves the seller's wallet through its connected PaymentBundle.
`agents.addToolsFrom(system)` calls the system's `getAgentTools()`. The domain
registrar uses browser registration, so it creates no initial resident accounts
and returns `None` from `getAgentTools()`.

`createagent(config)` stores one person's metadata in `_persona`. During
installation AgentServer stages the files and removes host paths from the runtime
configuration. `agent.vnode` identifies the deployment slot.

The selected server renders the execution profile from identity, initial
knowledge and asset descriptions. DSH decides how to act using the current cognitive reference and its own session history.

DSH includes the resident’s simulated application logins so the resident can pass them
explicitly to scripts. LangChain supplies them in the tool execution context. Product
delivery payloads stay in the applications. Tool documentation describes business
operations and the inputs they accept.

```mermaid
flowchart LR
    Person[Personal facts] --> Initial[Prepared initial context]
    Access[Personal account credentials] --> Tools[Tool authentication and protocol calls]
    Bundles["Configured Bundles<br/>Service addresses and routing maps"] --> Config["tool_config<br/>Separate from persona"]
    Config --> Tools
    Access --> Overview[DSH application logins or LangChain account types]
    Overview --> Initial
    Knowledge[Initial knowledge] --> Initial
    Assets[Owned assets] --> Description[Asset descriptions]
    Assets --> Payload[Tool-side asset contents]
    Description --> Initial
    Initial --> Members[Agent members]
    Members --> Prompt["Framework startup<br/>Render system prompt"]
    Members --> Tools
    Time[ClockServer] --> Soul[AgentSoul]
    Initial --> Soul
    Results[Tool receipts] --> Soul
    Soul -->|Dynamic context| Conversation[DSH session]
    Soul -->|Unmet need| Inbox[DSH Inbox] --> Conversation
    Prompt --> Conversation
    Conversation --> Results
```

Personal memory belongs to each device. The session retains the tool exchanges
for its own activities. Application balances, orders and availability must be
checked through the services.

### createworld: supply the environment

This stage configures the shared network and selected Services/Bundles. It reads
world configuration, without receiving people, loading `personas.json`, modifying
personas or building personal prompts. Infrastructure can be compiled and used
without creating any Agents. World configuration contains service settings,
financial products and institutional administrator and sender accounts.
Personal accounts and opening balances belong to people, not to `world.json`.
The world builder never derives mailbox users from bank customer lists.
`world.json` maps instance names to service settings. Each entry uses the common
`hostname`, `asn`, `port` and `configuration` fields; Bundle types are defined in code. Application-specific
settings stay with their own entry. There is no separate hostname map or bank list.
Each entry's `connections` lists partner instance names: `email` for a bank's
mail providers and `bank` for a payment application's banking partners. The world
builder makes two passes to call `connectEmail()` and `connectBank()`. These calls
record references only; Bundle `configure()` methods resolve the protocol
settings, OAuth clients, callbacks, direct debit/credit settings and startup dependencies.

H99 installs a [ClockService](../../emuvista/services/ClockService/) alongside DNS.
E99 passes that clock to AgentService with `setClock()`. ShopService discovers
it independently. At installation, each resident receives the clock URL.
The clock has no resident accounts or Skills and stays outside the application selection.

H99 loads `world.json` once and keeps the settings inside that example.
`createworld(state=None)` returns two objects: the native unrendered SEED `Emulator`
and a separate map of declared application Bundles. No example fields are added
to the Emulator. Mini Internet always includes DNSSEC and external IPv4 access.
E99 receives the Bundles without a configuration-file argument or another load.
After adding Agents, call `emu.render()` and pass `createcompiler(bundles)` to
`emu.compile()`. This helper attaches containers to rendered networks and registers
the Bundles with the native Docker compiler. Compilation calls their `configure()`
and `install()` as usual; there is no compiler extension or additional Bundle class.
Each Bundle validates its initial configuration before compilation. Container
initializers apply these declarations at startup. For example, each bank waits
for mailbox creation before registering customers.

H99 deploys ShopService independently of AgentService. E99 supplies the
owner and opening inventory when the shop is selected.

The construction result is a native `Emulator`, without a wrapper class, custom
compile method or attached people/tool attributes. Mail, balances and transactions
belong to their application services. Live world information is obtained through tools
and network communication; no Agent world-configuration setter is needed.

### createagent: put people into the world

The main flow creates AgentService with configured tools, passes each person's
prepared metadata to `agents.createagent(persona)`, and binds that Agent to a host. Framework-specific files are generated later during Service installation.

The ordinary experiment entrypoint is:

```python
personas = createpersonas("personas.json")
emu, bundles = createworld()  # Optionally pass args.state.
initialize_accounts(personas, bundles)  # E99 account setup; not part of H99.
agents = AgentService(HERE / '.env')
agents.setClock(emu.getLayer('ClockService'))
for system in bundles.values():
    agents.addToolsFrom(system)
network = emu.getLayer('Base').getAutonomousSystem(171)
for index, persona in enumerate(personas, 1):
    agent = agents.createagent(persona)
    network.createHost(agent.vnode).joinNetwork('net0', address=f'10.171.0.{79+index}')
    emu.addBinding(Binding(agent.vnode, filter=Filter(asn=171, nodeName=agent.vnode)))
emu.addLayer(agents)
emu.render()
emu.compile(createcompiler(emu, bundles), "output", override=True)
```

`agents.createagent(persona)` creates a configuration object under an automatically
assigned SEED virtual node name. That deployment name is independent of `persona["id"]`.
The configuration supplies the stable person ID used by runtime memory and events, and the display name used
in the interface. During rendering, SEED resolves the binding and
the selected server's `install` method prepares its container. Renaming a person or reordering
people does not change their ID or their saved-memory directory.

## Agent creation and optional settings

| API | Meaning | What it prepares |
| --- | --- | --- |
| `agentservice.createagent(config, framework='dsh')` | Create one person's Agent from structured metadata. | A framework-specific Agent server with an assigned `vnode` and all registered tools by default. |
| `setPersona(persona)` | Assign this person's information and personal accounts. | Descriptive fields for the framework profile, and private credentials for tool handlers. Each AgentApp supplies service connections separately. |
| `setTools(tools)` | Select Skill names for DSH or individual action names for LangChain. | All available Skills or actions are selected by default. |

`framework` selects a supported server class at creation time.
Examples do not supply a runtime adapter directory. The caller does not choose checkpoint paths, thread identifiers,
dependency versions or lifecycle settings in ordinary examples.

`setTools` describes available capabilities. It does not supply accounts or modify
persona. Tool availability does not grant access to another person's funds or
mailbox; applications continue to authenticate requests and enforce business rules.
For this iteration every Agent gets the same complete registered world-tool set.
Examples leave this setter unset. `setTools` can select a subset of registered names, but E99 does not use it.
Finer authorization is deferred; no extra policy setters or permission system
are introduced here.

E99 registers the shared tool catalog before creating residents.
`agents.addToolsFrom(system)` calls each system's `getAgentTools()` export.
AgentService keeps app metadata separate from residents' credentials.

Settings are copied and checked before rendering. Repeating a setter replaces its
value. Framework and tool definitions provide normal defaults. Registering tools
does not deploy their infrastructure, create an account or run a business action.
Persona supplies identity and accounts. The world supplies infrastructure and
the available tool catalog.

## Deployment through configure / install

AgentService selects the server subclass when creating the Agent. During SEED
rendering, that subclass installs the common environment first, then adds its
framework-specific files and startup configuration.

```mermaid
flowchart TB
    Settings["Agent settings<br/>Persona, tools, framework"] --> Configure["AgentService configure<br/>Check unique IDs and set display names"]
    Configure --> Install["Selected server's install"]
    Install --> Shared["_installSoul<br/>Device-local cognition"]
    Shared --> Dependencies["Shared build instructions"]
    Shared --> Files["Framework application and native configuration"]
    Files --> Command["Node startup command"]
    Dependencies --> Image["Compiler output and Docker image"]
    Files --> Image
    Command --> Image
    Image --> Container["Container startup<br/>Run the framework application directly"]
```

Both subclasses call `_installSoul(node, config)` to stage the resident module,
install AgentSoul and cache the local embedding model. Each subclass installs
its own tools, session configuration and startup command. The resident loads the model
settings from the mounted `.env` file at startup.

## Runtime inside the simulated world

The [single-resident diagram](agentsoul-dsh-design.md) shows the two paths into
each device’s long-lived AgentSoul instance. DSH loads `agentsoul.mjs` as a
separate Cordis plugin. It uses `node-calls-python` to call Python methods
asynchronously in the DSH process. The plugin serializes updates to the same
resident, including the clock read for each step.

ClockServer pushes timestamps over
`/ticks` to advance emotions and needs even while the resident is idle. An unmet
need can wake an idle DSH session through its Inbox.

Apps and native Schedule reminders also reach the Inbox. Before each DSH step,
the plugin combines newly claimed observations with action receipts from the
Session, reads `/time`, and calls `soul.update`. The refreshed runtime context
contains the cognitive reference. DSH chooses actions, executes tools and keeps
the original session history. Monitor reads observation metadata.

LangChain retains its own decision step, LangGraph wake node and `life.rest`.

## Personal memory and framework state

Each device stores AgentSoul episodes, pending impression changes, aliases and
character state in `state/soul.json`. It rebuilds the retrieval indexes locally.
DSH retains its own JSONL session. AgentSoul never reconstructs that session.

LangChain uses a stable thread per person, a native LangGraph checkpointer with
a local SQLite backend, and framework-provided summarization and context management. Paths, thread IDs and dependency choices are internal integration
defaults. They are not additional Agent setters. These defaults are applied when
generating the framework application, and the database is opened at runtime.
See [short-term memory](https://docs.langchain.com/oss/python/langchain/short-term-memory),
[SqliteSaver](https://reference.langchain.com/python/langgraph.checkpoint.sqlite/SqliteSaver)
and [framework middleware](https://docs.langchain.com/oss/python/langchain/middleware/built-in).

Use `--state` to preserve both forms of memory across container recreation.

The initial persona JSON remains distinct from accumulated runtime memories.
Order records, balances, mail and framework memory also have different owners:

| Data | Owner |
| --- | --- |
| Personal identity, background and service account access | Persona JSON, loaded by `createpersonas` and prepared for execution by `createagent`. |
| Observed episodes, impressions and personal state | AgentSoul. |
| Execution history | The selected framework. |
| Mail, money, cards and transactions | Their deployed application services. |
| Local shop order/delivery bookkeeping, if used | The shop tools' business data. |
| Model/tool activity and outcomes collected for research | Events and observation data. |

The integration declares framework data locations internally so the experiment
can preserve them with its existing `--state` policy. Ordinary users do not choose
a per-Agent state path. Without saved state, a fresh world starts with fresh
runtime memory; with saved state, native framework data is retained separately
for each Agent. A reused persona alone does not restore the previous conversation.

Checkpointed memory does not guarantee exactly-once payment or delivery. A request
may succeed before its result is saved. Application receipts and idempotency
identifiers remain necessary when an outcome is uncertain; model recollection
cannot substitute for transaction records.

## Infrastructure tools and observation

Each infrastructure maintainer provides a deployable Service or Bundle and its
application tools alongside it. DSH installs the complete Skill directory and
uses Bash to run its commands. LangChain keeps its action definitions and Python
entrypoints. Both can use the same protocol code.

```text
app/
|-- notifications.mjs # Optional background client
|-- skill/
|   |-- SKILL.md
|   `-- scripts/
`-- tools/
    |-- tools.json    # LangChain action definitions
    `-- handlers.py   # LangChain entrypoints
```

Each system's `getAgentTools()` returns an [AgentApp](../../emuvista/services/AgentService/AgentApp.py)
or `None` when the system offers no tools. AgentApp describes the directories,
dependencies, notification client and service connections. During installation,
DshAgentServer selects Skills and LangChainAgentServer reads the tool manifests.
AgentService merges instance settings for each app, so two banks can install
separate Skills with distinct addresses. The tool resolves service endpoints from the device configuration.
A DSH resident chooses an operation using the Skill's instructions and passes
its business arguments and credentials. Each script makes the request from that
resident's container and returns the result to DSH. LangChain uses its existing
action dispatcher and personal execution context.

The DSH plugin listens to the resident's main session. It pairs tool calls
with their results and passes new business observations to AgentSoul at the
next pre-step. This path preserves the resident's original messages and results.

Monitor reads completed calls from the same session's compressed JSONL files.
It reads runtime events from `agent.log`. LangChain reports both kinds of
events through `agent.log`. Display filters for known credentials apply only
to Monitor. Treat the underlying session files as private.

## Startup and current implementation

Infrastructure starts with mailbox initialization, followed by bank customer
registration using the existing mailboxes. All infrastructure initialization
completes before Agent containers start.
E99's startup script verifies readiness, starts Agents and then leaves them
running. It does not schedule their ongoing business actions. The ordinary
Compose project is stopped with `docker compose down`.

The main entrypoint ends at `emu.compile()`. `start.py` reads the generated Compose
configuration and Bundle deployment records to identify infrastructure, initializers,
Agents and saved data. Agent install writes identity and state-directory labels;
startup does not recover identities by parsing Dockerfiles. No startup-plan JSON
or additional people snapshot is generated. AgentService mounts the experiment's
`.env` read-only on each resident. DSH and its embedded Python interpreter
share the model settings. The startup-only Compose override adds memory mounts
when state is saved.

E99 loads people with personal account declarations and configures infrastructure
independently. Its internal helper produces native application initialization data
and runtime account access. `createagent` stores metadata and initial knowledge
and configures one Agent per person. No personal account list is read from the
world configuration.
DSH renders the resident's overview, initial knowledge and possessions into the
system prompt. Only the resident's ID, name, background and application accounts
remain in the `persona` section of `config.json`.
Every resident receives the same registered tools. Loan tools are not implemented;
AgentSoul and the native session manage memory without explicit memory tools.

`DshAgentServer` and `LangChainAgentServer` are implemented under `emuvista/services/AgentService/`.
`AgentService.createagent` selects the server class. Both subclasses use
`AgentServer` to install AgentSoul. Each stages its own tools and executor.
LangChain uses native checkpointed graph state. The DSH node build installs the
pinned SDK and its matching CLI. The official SDK Profile provides the agent loop,
JSONL session persistence, Skills and Bash execution. Service Skills describe
operations, and their scripts call services directly. E99 defaults
to DeepSeek Harness and exposes the choice
through `--framework`. The [EmuVista architecture guide](architecture.md)
describes how residents make decisions and interact with the digital world.

Choose a fresh state directory when moving from pre-V0.2 resident checkpoints.
Application databases and mail remain governed by their existing saved-state settings.

See [AgentService](../../emuvista/services/AgentService/AgentService.py),
[AgentServer](../../emuvista/services/AgentService/AgentServer.py),
[resident memory](../../emuvista/agentsoul/checkpoint.py),
[DSH plugin](../../emuvista/services/AgentService/AgentTemplates/DshTemplates.py),
[E99 assembly](../../experiments/E99_virtual_world_with_agents/virtual_world_with_agents.py),
[LangChain deployment](../../emuvista/services/AgentService/LangChainAgentServer/LangChainAgentServer.py),
[generated framework application](../../emuvista/services/AgentService/LangChainAgentServer/application.py)
and [observer](../../experiments/E99_virtual_world_with_agents/monitor.py).
