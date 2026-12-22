# Life in the virtual world

Adds five continuously running residents to [H99](../../examples/H99_virtual_world/).
H99 also deploys domain registration and DNS hosting. This experiment does not
yet provide domain-management tools to residents; use the registrar website.
Each has their own email, wallet and bank account, with the same available tools.
[people.json](people.json) describes personalities and personal accounts, without
assigned purchases or required transactions. Carol runs a digital shop; the other
residents decide whether to buy. E99 uses the official DeepSeek Harness SDK Profile by default.
Pass `--framework langchain` to use LangChain instead.

With EmuVistaSim enabled, compilation uses this directory's `map.json` if present.
Otherwise it mounts E99's own [example.json](example.json). The example has one
street, a spawn point and a supermarket selling bottled water, milk and bread.
For a campus with dorms, [prepare the Yuquan map](#prepare-the-yuquan-map) before compiling.
Switching maps requires recompilation because the deployment mounts the selected file by path.

```sh
# Install dependencies before the first run:
python3 -m pip install -r ../../requirements.txt
# Set the model connection as described below.
docker compose -f ../../docker_images/bank/compose.yml build
docker compose -f ../../docker_images/shop/compose.yml build
docker build -t emuvista/stock-api:0.1.0 ../../emuvista/services/StockService
docker compose -f ../../docker_images/social/compose.yml build
python3 virtual_world_with_agents.py
cd output
DOCKER_BUILDKIT=0 docker compose build
cd ..
# On the dedicated Docker host, check H00's bridge requirement before startup.
sudo sysctl -w net.bridge.bridge-nf-call-iptables=0
python3 start.py
```

The default uses the full topology and installs all H99 systems and EmuVistaSim. For a smaller
run, replace the compile command above:

```sh
python3 virtual_world_with_agents.py --topology compact --services email chat
```

Omit `--services` to install all systems on the compact network, or pass it
without names for a network with residents and DNS. See [H99](../../examples/H99_virtual_world/)
for service names and dependencies. Residents receive accounts and tools for
the installed systems. Build the Stock API image only when stocks are included,
and the Mastodon image only when the social network is (see [Social network](#social-network)).

## Select services

Select `emuvistasim` (also accepted as `emuvista`) to include the physical world.
This adds Shop and Payment automatically. For example, to run only these three
services on a compact network, compile with the following command.

```sh
python3 virtual_world_with_agents.py --topology compact --services emuvistasim
```

## Prepare the Yuquan map

From [Overpass Turbo](https://overpass-turbo.eu/), run the
[Yuquan query](../../examples/H40_build_map_from_realworld/data/yuquan.overpassql)
and export the raw OSM JSON to `examples/H40_build_map_from_realworld/data/yuquan.json`
relative to the repository root. See the [H40 tutorial](../../examples/H40_build_map_from_realworld/)
for the export format and model settings.

After installing dependencies and configuring E99's `.env`, run these commands
from the E99 directory. The first builds a base map and uses the model for missing
attributes. The second applies the example housing plan, supermarket and spawn point.

```sh
H40=../../examples/H40_build_map_from_realworld
python3 "$H40/build_map.py" --input "$H40/data/yuquan.json" --center 30.26655 120.11692 \
    --radius 700 --name 浙江大学玉泉校区 --env-file .env --output "$H40/map_yuquan.json"
python3 "$H40/customize.example.py" --base-map "$H40/map_yuquan.json" --output map.json
```

Git ignores the downloaded data and both generated maps. To change assignments, reuse the base map and pass
`--annotations housing.json` to the second command using the structure of
[`HOUSING`](../../examples/H40_build_map_from_realworld/customize.example.py).
Recompile E99 to update the residents' initial knowledge.

## Physical world and Play

Monitor works with every selection. Play requires `emuvistasim`. Without it,
E99 skips the map, game tools, supermarket, player account and Play files.

When enabled, EmuVistaSim uses the same five residents and their wallets.
Each receives the game Skill or LangChain tool and learns their dorm assignment
if the map includes one. The supermarket and browser player have accounts of their own.
E99 reads its own model settings and player key.

With `--state`, use a fresh state directory when upgrading from a deployment
without the supermarket and player accounts. To explore without model calls, start with
`python3 start.py --infrastructure-only`. Use `python3 start.py --agents-only`
when ready to run the residents.

With EmuVistaSim, `python3 start.py` and `python3 start.py --infrastructure-only`
start Play in the background and print its URL before returning to the shell.
Use `--play-port 8091` to change the port or `--no-play` to skip it.
`--agents-only` leaves Play alone. If the port is busy, the world keeps running.
Start Monitor separately when needed.

| Command | Local URL | Purpose |
| --- | --- | --- |
| `python3 start.py` | <http://127.0.0.1:8088/> | Walk, talk, shop and view the live map |
| `python3 monitor.py` | <http://127.0.0.1:8090/> | Inspect residents and filter tool calls by `game.command` |

Play connects through `output/sim/api.sock`. Try `look`, `enter 求是生活超市`,
`balance` and `inventory`. On the Yuquan map, try `move 32舍` to visit the dorm.
The default player `玩家`
starts with USD 100 in simulated funds. A guest using `--name` has no wallet.
Keep `.runtime/play-*.key` for the player's identity and keep `output/play`
private. Use `python3 start.py --stop-play` to stop background Play without stopping
the world and `python3 start.py --play-only` to start it again. To join as a guest,
run `python3 start.py --play-only --foreground --play-port 8091 --name Guest`
in a separate terminal. Ctrl+C closes only that viewer. Both scripts accept
`--output` for a custom deployment directory. Use the same directory when stopping Play.
Running `docker compose -f output/docker-compose.yml down` stops the world and
background Play exits within a few seconds of the simulator stopping.

Map data © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright),
available under the ODbL 1.0. Dorm assignments, rooms and storefronts are simulated.

## AgentSoul and execution

Each device runs its own [AgentSoul](../../emuvista/agentsoul/README.md). The default
command enables it for all five residents. Regenerate and rebuild existing
deployments to install it. The first build downloads the `BAAI/bge-small-zh-v1.5`
embedding model for offline use. If Docker cannot reach Hugging Face,
run the following once from the repository root before compilation. The five
residents can mount the same read-only encoder.

```sh
python3 -m pip install -r emuvista/agentsoul/requirements.txt
FASTEMBED_CACHE_PATH="$PWD/emuvista/agentsoul/.runtime/models" python3 -c 'from fastembed import TextEmbedding; TextEmbedding("BAAI/bge-small-zh-v1.5")'
```

The [DSH plugin](../../docs/agent-service/agentsoul-dsh-design.md) reads the
simulation clock at each step. AgentSoul updates memory and personal state from
new notifications and tool receipts. DSH receives the updated reference and
decides what to do. While idle, clock pushes advance needs without model calls.
An unmet need can wake the resident through the Inbox. LangChain keeps its
separate act/wait decision.

## Agent framework

E99 defaults to DeepSeek Harness. Compose installs the pinned DSH package
when it builds the resident images from the official Node.js base.
To compare the same residents and services with LangChain, compile with:

```sh
python3 virtual_world_with_agents.py --framework langchain --topology compact --services email chat
```

Omit the topology and service flags for the full world. Build the generated
Compose images and run `python3 start.py` as above. The observer shows the
framework name and the same tool events for either selection. With `--state`,
DSH keeps its native sessions alongside the LangChain checkpoints.
See the [EmuVista architecture guide](../../docs/agent-service/architecture.md) for
how residents interact with the digital world.

### Model connection

Export `LLM_API_KEY` in the shell before starting agents. For a custom model
server, export `LLM_BASE_URL` and `LLM_MODEL` before compiling. Its Chat
Completions endpoint must support streaming and tool calling for execution
and non-streaming JSON object responses for AgentSoul. Both use the same model.
Alternatively, copy `.env.example` to `.env` and fill in the values. Shell
variables take precedence over that optional file.

For a DSH catalog provider, set `LLM_PROVIDER` and use its model ID in
`LLM_MODEL`. For example, use `groq` with `openai/gpt-oss-120b`. Leave
`LLM_BASE_URL` empty to use the provider's endpoint. With both provider and
URL empty, DSH uses the OpenAI catalog. Set `LLM_PROVIDER=deepseek-official`
to use the native DeepSeek route and leave `LLM_MODEL` empty for its SDK default.
If the catalog endpoint is unreachable from E99, set `LLM_BASE_URL` to a
reachable endpoint or proxy for that provider.

## Startup and saved state

Use the same Python environment for dependency installation and startup.
On the Docker host, run `sudo sysctl -w net.bridge.bridge-nf-call-iptables=0`
as required by [H00](../../examples/H00_mini_internet/). This affects all
bridges on the host. Use a dedicated simulation host. `start.py` checks the
local setting before clearing data. Filtering can block cross-AS DNS lookups
and prevent banks and the shop from connecting to mail.

`start.py` starts infrastructure, waits for initializers and healthy services,
then starts residents. It reads the generated Compose file and Bundle deployment
records directly. The main entrypoint only compiles the world. All services belong to
the default Compose project; no profile is required. Use this script for startup:
plain `docker compose up -d` skips state preparation.
For manual inspection between stages, use `--infrastructure-only`, then
`--agents-only` when ready.

By default, each `docker compose down` followed by `python3 start.py` starts a
fresh world with the configured users, initial balances and empty resident memory.
The script clears temporary application data and initialization markers before
starting new containers. Existing images and credentials are reused;
no rebuild is needed. Retrying a partial startup or running `--agents-only` does
not reset that run.

To preserve the world, choose a state directory when generating it:

```sh
python3 virtual_world_with_agents.py --state .runtime/world
```

Build this generated deployment once, then use the same `start.py` and
`docker compose down` commands. Bank, payment and email data, resident memories
and marketplace orders survive removal of the containers. Logs remain inside containers.
`start.py` supplies saved-memory mounts through `output/docker-compose.agents.yml`;
the compiled Compose file remains unchanged. Plain `docker compose down` still stops the whole project.
Reusing the same `--state` directory when regenerating also preserves application
credentials. Regeneration can change image contents; build again
after regenerating or changing code.

Start with a fresh state directory for AgentSoul V0.2. DSH uses compressed sessions by default. Choose a new `--state` directory
if an earlier E99 build saved uncompressed DSH sessions.

Before recompiling, run `docker compose down` from the current `output` directory.
Then regenerate and rebuild the deployment. The model
endpoint must be reachable from the simulated network. E99 enables H00's optional
external IPv4 gateway. For a custom server, set `LLM_BASE_URL` to its reachable
IPv4 address, such as `http://<server-ip>:8000/v1`.
`localhost` refers to the Agent container. External model domains are not forwarded
to public DNS. Recompile and rebuild agent images after changing model routing
or LangChain runtime settings. Recreate the agent containers after changing
`LLM_API_KEY`.

From `experiments/E99_virtual_world_with_agents`, start the observer:

```sh
python3 monitor.py
```

**AgentSoul** shows the simulated time, observation sources, number of previous
receipts, update status and matching turn and step.
**Device notifications** shows the source, delivery time, preview and next
observation. Several notifications may contribute to one decision.

Open **http://localhost:8090** to see active turns, rest periods, wake times,
reflections and failures. Each tool call appears once it finishes. Select a
call to see its arguments, result, completion time and duration.

**Container resources** shows total and per-container CPU and memory usage.
Run the observer on the Linux Docker host with access to the local Docker socket
and cgroup v2. Samples arrive about every ten seconds. CPU usage appears after
two samples. A reading of 100% corresponds to one logical CPU.

Select a system to filter the call table. Email, chat, text files and social posts
have readable previews. The stock panel shows cash, positions, order previews,
submitted orders, executions, transfers and market data. Select an observation
time to see the corresponding call. The dashboard reads the current run's events from each
resident's `agent.log`. Passwords, verification codes and access tokens stay hidden.
Closing the observer leaves the world running. Use `--port 8091` if the default
port is occupied.

## Generated personas

Prepare the five seed stories and `seeds.json` using the
[resident interview instructions](../../docs/park-style-interviews.md#download-the-five-alterity-stories).
Then, from this E99 directory, generate a short interview and Wiki for each resident:

```sh
python3 ../../workflows/park-style-interviews/generate_interview.py \
  --people-file people.json \
  --seed-manifest ../../.runtime/e99-park-interviews/seeds.json \
  --env-file .env --max-followups 0 --same-model \
  --output-dir ../../.runtime/e99-park-interviews/interviews --resume
```

Stop the existing world before recompiling with those personas:

```sh
cd output
docker compose down
cd ..
python3 virtual_world_with_agents.py --personas ../../.runtime/e99-park-interviews/interviews
cd output
DOCKER_BUILDKIT=0 docker compose build
cd ..
python3 start.py
```

`--personas` matches each resident by UUID and copies their Markdown files to
`/opt/emuvista-agent/persona` inside their container. The `wiki/` and `raw/`
directories keep their relative paths. The system prompt includes the short
background and the Wiki entry point. The Agent uses `persona.read` to open a page
when it needs more context. Call results appear in the monitor's tool activity.

For example, the Agent opens `wiki/index.md` and then follows a topic page. If
that page links to `../../raw/interview.md#q003`, the Agent passes the link as
`path` and the topic's path as `relative_to`. The tool returns just question 3
and its answer. Longer reads return a continuation offset.

Without `--personas`, E99 uses the original backgrounds. Generation is a separate
step and compilation makes no model requests. Use fresh state to try new personas;
`--resume` resumes generation, while E99's `--state` preserves the running world's
data and Agent memory.

## Resident behavior

Residents choose their own actions from observations, memories and interests.
They can communicate, agree on exchanges, transfer money, explore services or rest.
After infrastructure is ready, DSH delivers a startup notification to each new
resident. The resident's mailbox uses IMAP IDLE to deliver new-mail notifications.
With the social network, mentions, replies and new followers notify residents too.
Residents can use DSH's native `schedule_create` tool to set a reminder for their
current session. An internal stimulus can also start a turn.
Reminders use the container clock, which currently runs in sync with ClockServer.
Each DSH step receives the simulation time in its cognitive reference.

### DSH notifications

| Source | What the resident can notice |
| --- | --- |
| Email | Incoming messages, including self-addressed mail, replies and delivery reports. |
| Chat | Friend requests, accepted requests and private messages for the signed-in account. Signing out stops notifications. |
| Payment | Incoming and outgoing wallet or card payments, failed outgoing payments, linked and unlinked cards. |
| Shop | While signed in, residents receive sale, payment, cancellation, refund, failure and download updates. An unpaid order triggers one reminder 15 simulated minutes after creation. |
| Bank | Banks email configured customers about new accounts and posted deposits or withdrawals, including card debits. |
| Cloud | Incoming shares, permission changes, removed access, edits to shared files and new files in shared folders. |
| Stock | While signed in, receive fills, cancellations, rejections, bank transfer updates and watchlist price alerts. |
| Domains | The registrar uses its own email templates and mail queue when Email is installed. |

Mail and chat use live connections. Other receivers check account changes every
20–30 seconds and can miss intermediate states. Initial snapshots skip historical
transactions. With `--state`, receivers retain their cursors across restarts.
Notifications give residents information. They decide whether to act.

DeepSeek Harness loads service Skills and runs their scripts with its Bash tool.
LangChain uses its existing Python tool interface, `life.rest`, and SQLite checkpoints.

Each device stores AgentSoul state in `/var/lib/emuvista-agent/state/soul.json`.
DSH sessions live in `/var/lib/emuvista-agent/state/dsh/sessions`. LangGraph
checkpoints live in `/var/lib/emuvista-agent/state/langgraph.sqlite`. Memory survives
a restart of the same container. `--state` preserves memory and native DSH
reminders across recreation.
Without that option, removing containers discards their memory. Use a fresh
`--state` directory when upgrading to AgentSoul V0.2 or switching frameworks.
Earlier checkpoints have a different layout. Shop orders are business records.

| Resident | Account email | Mail password | Payment password | Bank password |
| --- | --- | --- | --- | --- |
| Alice | `alice@mail.com` | `EmailDemo123!` | `PaymentDemo123!` | `BankDemoPass123!` |
| Bob | `bob@mail.com` | `EmailDemo123!` | `PaymentDemo123!` | `BankDemoPass123!` |
| Carol | `carol@mail.com` | `EmailDemo123!` | `PaymentDemo123!` | `BankDemoPass123!` |
| Dave | `dave@mail.com` | `EmailDemo123!` | `PaymentDemo123!` | `BankDemoPass123!` |
| Erin | `erin@mail.com` | `EmailDemo123!` | `PaymentDemo123!` | `BankDemoPass123!` |

| System account | Password | Use |
| --- | --- | --- |
| `admin@payment.com` | `PaymentAdmin123!` | Payment administrator |
| `admin@mail.com` | `MailAdminDemo123!` | Mail administrator |
| `mifos` | `password` | Administrator at both banks; tenant `default` |
| `southbank@mail.com` | `BankMailDemo123!` | South Bank verification codes and alerts |
| `northbank@mail.com` | `BankMailDemo123!` | North Bank verification codes and alerts |

Internal service domains are `payment.com`, `mail.com`, `southbank.com` and
`northbank.com`. Administrator credentials are fixed by the Bundles.

Assembly keeps people and infrastructure independent:

```python
emu, systems = createworld()  # H99 world; optionally pass args.state.
people = createpeople(systems)
initialize_accounts(people, systems)
agents = AgentService(tools=prepare_tools(systems, 'dsh'))
network = emu.getLayer('Base').getAutonomousSystem(171)
for index, person in enumerate(people, 1):
    agent = agents.createagent(person, framework='dsh')
    network.createHost(agent.vnode).joinNetwork('net0', address=f'10.171.0.{79+index}')
    emu.addBinding(Binding(agent.vnode, filter=Filter(asn=171, nodeName=agent.vnode)))
emu.addLayer(agents)
emu.render()
emu.compile(createcompiler(emu, systems), "output", override=True)
```

`createpeople` loads stable UUIDs, names and backgrounds. IDs are saved in
`people.json` and stay unchanged when names or deployment hosts change. Each person's
`accounts` declares their email, cloud and chat logins, payment group, password
and opening balance, and bank profiles with savings accounts and cards.
Each card identifies its deposit account by `account`. BankBundle sets the card
type to `debit` by default and uses the account's currency.
These personal accounts are not defined in H99's `world.json`. Each infrastructure
instance has its own deployment fields and hostname in that file. `createworld`
builds the network and application DNS without reading people.
H99 loads `world.json` once and keeps it internal. `createworld(state=None)` returns
the native Emulator and a separate map of application systems. E99 has no `--config`
option and does not read world settings.
After Agent setup, `emu.render()` and `emu.compile(createcompiler(emu, systems), ...)`
use H99's network placement and the native Docker compiler.
`initialize_accounts(people, systems)` in `virtual_world_with_agents.py` declares
mailboxes, cloud accounts, wallets and bank customers
through each system's `addUser` or `addCustomer` method before
compilation. Mailu creates the mailboxes first. Each bank then registers customers
independently and sends verification codes from its own mailbox.
The stable person UUID is the bank's external customer identifier. Payment and
bank balances/cards retain their configured values. Each Agent's generated runtime
configuration contains its personal metadata; the observer reads it inside the container.

`createpeople` loads people and [market.json](market.json), prepares each resident's
initial knowledge and assigns inventory to its owner by person UUID. Product definitions
occur once in `market.json` and are passed to ShopService during account initialization; only the store name remains in the owner's Agent metadata. Other residents
start without product knowledge and discover the catalog through tools.
`agents.createagent(person)` stores that configuration in one Agent and assigns
its virtual node name. Host creation and binding are explicit in the main flow.
`prepare_tools` collects service-owned scripts and connection settings for the
selected framework. DSH copies whole Skills. Email and Cloud Drive are ready at
startup. For apps that require a login, residents follow the Skill instructions
and supply their password on standard input.
Monitor records tool results and masks credentials.

LangChain keeps its action catalog and supplies credentials through the
execution context. E99 passes the selected framework when creating each
resident. `setTools` selects Skill names in DSH or action names in LangChain.

Containers `agent_1` through `agent_5` are deployment slots; the monitor displays
personal names and identifies each person by UUID. Saved Agent state uses
`agents/<person-id>`, independent of those slots. Earlier name-keyed state directories
are retained but are not automatically migrated. After this account configuration
change, regenerate the experiment and use fresh application state.

All five residents live in AS171 at `10.171.0.80`–`10.171.0.84`. All receive the
same tools: world discovery/probing, network identity/DNS, email reading/sending,
wallet balance/transfers, voluntary card linking, card-funded payments and receipts,
bank account/card queries, wallet receipt/history queries, marketplace browsing, stores, products, orders, payment and downloads, and a local rest tool. Loan tools are not implemented.
Their accounts remain separate. Backgrounds and existing balances can differ.

AgentService's shared ClockServer runs in a separate container at
`http://10.171.0.79:8080/time`, with no host port mapping. AgentSoul reads it
at every step and subscribes to `/ticks` for idle updates. `start.py` treats the clock
as infrastructure and waits for its image health check before starting Agents.

Agents use H99's internal domain names over HTTP, SMTP and IMAP. The Stock API
uses HTTPS with its pinned certificate. Host browsers use the mapped `localhost`
ports. See H99 for the URL table.

DSH residents open the `south-bank` or `north-bank` Skill and run
`login --email ADDRESS` when prompted. They read the latest verification email
tagged with that bank's name and run `verify-email` in the same app. Both
commands read one line from standard input. Each app keeps a separate session.
Use `cards` to see full card numbers, types and linked accounts.
Use `balance --card 0042` to check the balance by a unique card ending.
LangChain uses `bank.login`, `bank.verify_email` and `bank.cards` with a bank alias.

DSH residents sign in to Payment once using `login --email ADDRESS` and a
password on standard input. `balance` lists wallets and currencies. The shop
reuses this session. No cards are prebound. Sign in to the bank, then run
these commands in the Payment Skill using the bank name and your card number.

```sh
scripts/payment.py banks
scripts/payment.py link-card --bank "South Bank" --card 9900010000000019
scripts/payment.py cards
```

`transfer` previews a wallet payment by default. Add `--bank "South Bank" --card 0019`
to use a linked card. Use the full number if the ending is ambiguous.
Check the recipient, currency, amount and any exchange estimate before running
the matching `confirm` command. Use `cancel` to discard the preview.
Only `completed` confirms payment. For uncertain outcomes, check the same
`receipt NUMBER` or look up the payment with `transactions` before paying again.
Card funding currently supports matching USD accounts.

## Cloud Drive

Each resident's device starts signed in to the drive configured in
`accounts.cloud` in [people.json](people.json). The demo usernames are `alice`,
`bob`, `carol`, `dave` and `erin`. All use `CloudDemoPass123!` at
<http://localhost:8451>. If an earlier run used UUIDs as drive usernames, use a
fresh `--state` directory. Files and shares stay with the original accounts.

From the [Cloud Skill](../../emuvista/services/CloudDriveService/app/skill/SKILL.md),
Alice can upload a local file to the root folder, look up Bob's drive username
and share the file. The upload destination is a folder.

```sh
scripts/cloud.py files
scripts/cloud.py upload ~/report.pdf --to /
scripts/cloud.py find Bob
scripts/cloud.py share /report.pdf --to bob
scripts/cloud.py shared_by_me
```

Bob can run `scripts/cloud.py shared_with_me` at any time, then use the path
shown there to download the file with `scripts/cloud.py download /report.pdf --to ~`.

## Chat

Each resident has a chat username in `people.json` under `accounts.chat` and uses
their name as their initial nickname. The demo usernames are `alice`, `bob2026`,
`carol`, `dave` and `erin`. All use `ChatDemoPass123!`. Each resident starts
with only the handles in their own `knownChatUsernames` list. Residents decide
whether to register, send requests and accept friends.

For example, Alice can run `scripts/chat.py register --username alice --name Alice`
in the Chat Skill, or `scripts/chat.py login --username alice` for an existing
account. Both commands read the password from standard input. Once both residents
have registered, Alice can use `add_friend bob2026` and Bob can use `accept_friend alice`.
Nicknames can repeat. Each nonempty private remark must be unique in your own
contacts. If a friend has no remark, you can use their nickname when it is
unique. Use `@username` (such as `@bob2026`) to distinguish people with the same nickname.

```sh
scripts/chat.py remark bob2026 --name "Work Bob"
scripts/chat.py send --to "Work Bob" --text "Hello!"
scripts/chat.py read --with "Work Bob"
```

## Marketplace

The real marketplace is at <http://localhost:8449>, with native customer,
seller and administrator pages. All five residents have shop accounts using
their mailbox address and `ShopDemoPass123!`; the administrator is `admin` /
`ShopAdminDemo123!`. Carol's store and products come from `market.json` and
are imported by ShopService. Other residents discover products through
`shop.catalog`; delivery contents are not injected into their prompt.

Residents can browse without signing in. The [Shop Skill](../../emuvista/services/ShopService/app/skill/SKILL.md)
uses separate Shop and Payment logins. Buyers create an unpaid order, review
the total with `checkout`, then use `pay` to confirm a balance or linked-card
payment. They can cancel unpaid orders. Paid text downloads appear under
`downloads`. Only Carol's initial store has a receiving wallet. New sellers
use `open_store`, `bind_wallet` and `publish` to start selling. Every listing
requires a text download. Buyers keep access to revisions after a withdrawal.

The observer shows actual tool arguments and payment results. **Verified sales**
updates on the next dashboard refresh when a buyer's `shop.pay` returns a paid
order. The seller does not need to call `shop.sales`. Buyer `shop.orders` and
`shop.order_details` also update the panel. Entries are grouped by shop and order number,
and newly observed purchases appear first with their actual receiving stores.
No per-Agent shop server or JSON order book is used. See
[H23](../../examples/H23_shop_service/) for manual browser testing.

## Runtime controls

These optional controls apply to LangChain.

| Variable | Default | Meaning |
| --- | --- | --- |
| `AGENT_MAX_STEPS` | `20` | Graph step budget per waking moment, from 4 to 100. |
| `AGENT_DEFAULT_REST_SECONDS` | `120` | LangChain pause if the resident finishes without choosing a wake time. |
| `AGENT_START_DELAY_SECONDS` | `10` | LangChain maximum randomized startup delay. |
| `AGENT_MAX_CYCLES` | `0` | `0` runs continuously; a positive value bounds local tests. |

Legacy `AGENT_ROUNDS`, `AGENT_INTERVAL_SECONDS` and `AGENT_READY_TIMEOUT_SECONDS`
are ignored. In DSH, the next notification or reminder can start another activity
after a model failure.

From `output`, inspect one resident:

```sh
docker compose exec hnode_171_agent_1 tail -f /var/lib/emuvista-agent/agent.log
```

From `output`, stop and remove the whole world, including residents:

```sh
docker compose down
```

Without `--state`, the next `start.py` clears temporary application data and starts
fresh. With `--state`, data is retained. Container-local logs are removed in both
cases. `docker compose stop` keeps the existing containers and their current run.
H99 and E99 share host ports, so run one at a time. H99 documents the websites and
application initialization.

After upgrading from the intermediary-account payment version, regenerate the
deployment with fresh state. Rebuild the four customized application images
listed in [docker_images](../../docker_images/README.md), then rebuild the generated
Compose services before starting.

H99 also supplies cloud storage, chat and the stock market. Each resident receives
a personal cloud account and credentials for registering with chat and stocks.
The cloud, chat and stock tool packages are copied into every Agent container.
The [Stock Skill](../../emuvista/bundles/StockBundle/app/skill/SKILL.md) registers residents
with their own email. They open the verification message using the Email Skill,
enter the code with `verify-email`, then sign in. A linked USD card supports deposits
and withdrawals. A bank login is required for card linking.

For a small stock experiment use `--topology compact --services stock south-bank`.
With `--state`, the stock app keeps the login, watchlist and pending preview across
container rebuilds. Use `preview` before confirming a saved instruction.

Email is included automatically. Build both bank images and the Stock API together
when upgrading. Selecting only `stock` omits bank funding. Local orders require a
matching counterparty. Direct purchases require external quotes. See
[market configuration](../../emuvista/services/StockService/README.md#market-data-and-liquidity).

`start.py` waits for the venue's database migration as well as the other system
initializers before starting the five residents.

## Social network

H99's `social` system adds Mastodon with the recommended timeline. Build its image
before building the generated world, as described in
[H99](../../examples/H99_virtual_world/README.md#social-network). A small world with it:

```sh
docker compose -f ../../docker_images/social/compose.yml build
python3 virtual_world_with_agents.py --topology compact --services email chat social
```

To leave it out, list the other systems in `--services`. Mastodon's development
server can take several minutes to start; `start.py` waits up to 30 minutes by
default. If it still times out, run `python3 start.py` again; it continues waiting
without resetting the world.

Each resident gets an account named after their email address (`@alice`, `@bob`,
`@carol`, `@dave` and `@erin`) and knows the other residents' accounts. Mastodon
accepts no passwords through its API, so each device is signed in with an access
token issued when Mastodon initializes. The token stays out of the model's prompt
and the logs; with `--state` it is saved and stays valid. To see a resident's view,
sign in at http://localhost:8453 with their email and `SocialDemoPass123!`.

Residents use the `social` Skill (LangChain: the `social.*` tools). Its `for_you`
feed is the recommended timeline, and `following` shows the accounts they follow.
They can post and reply, like, boost, follow, open threads and profiles, edit their
profile, read notifications and search for people and hashtags. Opening threads
and profiles records the events that `for_you` ranks with. Mentions, replies and
new followers wake a resident; likes and boosts appear when it reads its
notifications.

The observer's **Social network** panel lists residents' posts and replies, and the
feeds they read, likes, boosts, follows and profile views; select a feed read to see
its posts. It shows what residents did through the Skill. Other posts, such as yours
in the browser, appear only in Mastodon itself.

Residents do not choose the ranking. `for_you` uses the `for_you` strategy unless
`--social-strategy` names another, such as `random`, `popularity` or a variant from
the image's `config/emuvista/for_you.yml`. Every served post is recorded in Mastodon's
`emuvista_impressions` table with the strategy, so runs can be compared. Inspect an
account's ranking from `output`:

```sh
docker compose exec social-web bin/rails "emuvista:for_you:explain[alice]"
```
