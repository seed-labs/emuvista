# Life in the virtual world

Adds five continuously running residents to [H99](../../examples/H99_virtual_world/).
H99 also deploys domain registration and DNS hosting. This experiment does not
yet provide domain-management tools to residents; use the registrar website.
Each has their own email, wallet and bank account, with the same available tools.
[people.json](people.json) describes personalities and personal accounts, without
assigned purchases or required transactions. Carol runs a digital shop; the other
residents decide whether to buy. E99 uses the official DeepSeek Harness SDK Profile by default.
Pass `--framework langchain` to use LangChain instead.

```sh
# Install dependencies before the first run:
python3 -m pip install -r ../../requirements.txt
# Set the model connection as described below.
docker build -t emuvista/stock-api:0.1.0 ../../services/StockService
docker compose -f ../../docker_images/social/compose.yml build
python3 virtual_world_with_agents.py
cd output
DOCKER_BUILDKIT=0 docker compose build
cd ..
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

## Physical world and Play

Monitor works with every selection. Play requires `emuvistasim`. Without it,
E99 skips the map, game tools, supermarket, player account and Play files.

When enabled, EmuVistaSim uses the same five residents and their wallets.
Each learns their dorm assignment and receives the game Skill or LangChain
tool. The supermarket and browser player have accounts of their own.
E99 reads its own map, model settings and player key.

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

Play connects through `output/sim/api.sock`. Try `look`, `move 32舍`,
`enter 求是生活超市`, `balance` and `inventory`. The default player `玩家`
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
See the [DSH guide](../../docs/agent-service/dsh.md) for
the deployment chain and commands to inspect a running resident.

### Model connection

Export `LLM_API_KEY` in the shell before starting agents. For a custom model
server, export `LLM_BASE_URL` and `LLM_MODEL` before compiling. Its Chat
Completions endpoint must support streaming and tool calling.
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
as required by [H00](../../examples/H00_mini_internet/). Bridge filtering otherwise
blocks routed DNS and application traffic between autonomous systems.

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

DSH uses compressed sessions by default. Choose a new `--state` directory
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

Open **http://localhost:8090** to see current intentions, thinking, tool calls,
rest periods, wake times, reflections and failures. **Container resources**
shows the project's combined CPU and memory usage and a per-container table
sortable by either metric. Run the observer on the Linux Docker host with
access to the local Docker socket and cgroup v2. Resource counters are sampled
about every ten seconds. CPU usage of 100% corresponds to one logical CPU and
appears after two samples. Select an agent and tool, then
a call to inspect all business arguments and full results. Email bodies have a
readable preview. The world activity cards group calls by system and filter the
call table. Chat messages, cloud file transfers/shares and social network activity
have dedicated panels; text files and the posts in social results also have a
preview. Stock observations show cash, holdings, order statuses, bank funding and
market results. Click a business record or observation
time to open its complete tool call. Each stock value retains its observation
time; pending orders or deposits are not presented as completed transactions.
These views use the retained tool logs, not live polling of business accounts.
Passwords, verification codes and access tokens stay hidden.
The observer reads events and business orders, not framework memory. Historical
details absent from events cannot be reconstructed. Closing the observer leaves
the world running. Use `--port 8091` if its default port is occupied. Older running
images still show their earlier behavior until rebuilt and recreated.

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
current session. The resident stays idle between notifications and reminders.
Reminders use the container clock, which currently runs in sync with ClockServer.
The simulation clock is included in each decision's system prompt.

DeepSeek Harness loads service Skills and runs their scripts with its Bash tool.
LangChain uses its existing Python tool interface, `life.rest`, and SQLite checkpoints.

DSH sessions live in `/var/lib/emuvista-agent/state/dsh/sessions`. LangGraph
checkpoints live in `/var/lib/emuvista-agent/state/langgraph.sqlite`. Memory survives
a restart of the same container. `--state` preserves memory and native DSH
reminders across recreation.
Without that option, removing containers discards their memory. Legacy JSON memory
files are retained but not imported. Shop orders are business records, not memory.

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
| `bank@mail.com` | `BankMailDemo123!` | Shared bank sender mailbox |

Internal service domains are `payment.com`, `mail.com`, `southbank.com` and
`northbank.com`. Administrator credentials are fixed by the Bundles.

Assembly keeps people and infrastructure independent:

```python
people = createpeople("people.json")
emu, systems = createworld()  # H99 world; optionally pass args.state.
initialize_accounts(people, systems)
agents = AgentService(tools=prepare_tools(systems))
network = emu.getLayer('Base').getAutonomousSystem(171)
for index, person in enumerate(people, 1):
    agent = agents.createagent(person)
    network.createHost(agent.vnode).joinNetwork('net0', address=f'10.171.0.{79+index}')
    emu.addBinding(Binding(agent.vnode, filter=Filter(asn=171, nodeName=agent.vnode)))
emu.addLayer(agents)
emu.render()
emu.compile(createcompiler(emu, systems), "output", override=True)
```

`createpeople` loads stable UUIDs, names and backgrounds. IDs are saved in
`people.json` and stay unchanged when names or deployment hosts change. Each person's
`accounts` declares their email address/password, payment group/password/opening
balance, bank profiles with savings accounts and cards, and shop credentials.
These personal accounts are not defined in H99's `world.json`. Each infrastructure
instance has its own deployment fields and hostname in that file. `createworld`
builds the network and application DNS without reading people.
H99 loads `world.json` once and keeps it internal. `createworld(state=None)` returns
the native Emulator and a separate map of application systems. E99 has no `--config`
option and does not read world settings.
After Agent setup, `emu.render()` and `emu.compile(createcompiler(emu, systems), ...)`
use H99's network placement and the native Docker compiler.
`initialize_accounts(people, systems)` in `virtual_world_with_agents.py` declares
mailboxes, wallets and bank customers
through each system's `addUser` or `addCustomer` method before
compilation. Mailu creates the mailboxes first. South Bank and North Bank then register
customers sequentially against those mailboxes, using the shared `bank@mail.com` sender.
The stable person UUID is the bank's external customer identifier. Payment and
bank balances/cards retain their configured values. Each Agent's generated runtime
configuration contains its personal metadata; the observer reads it inside the container.

`createpeople` loads people and [market.json](market.json), builds their contact
directory, and assigns inventory to its owner by person UUID. Product definitions
occur once in `market.json` and are passed to ShopService during account initialization; only the store name remains in the owner's Agent metadata. Other residents
start without product knowledge and discover the catalog through tools.
`agents.createagent(person)` stores that configuration in one Agent and assigns
its virtual node name. Host creation and binding are explicit in the main flow.
`prepare_tools` collects service-owned scripts and connection settings for the
selected framework. DSH copies whole Skills. Its system prompt includes each
resident's own application logins, which the resident passes explicitly to
scripts over stdin. The scripts look up endpoints and return business results.
Monitor records these results and masks credentials.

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
`http://10.171.0.79:8080/time`, with no host port mapping. The framework reads it
before each model decision; it is not an Agent tool. `start.py` treats the clock
as infrastructure and waits for its image health check before starting Agents.

Agents use H99's internal domain names over HTTP, SMTP and IMAP. The Stock API
uses HTTPS with its pinned certificate. Host browsers use the mapped `localhost`
ports. See H99 for the URL table.

Residents can query their own cards at South Bank or North Bank with `bank.cards`,
choose a bank from `payment.banks`, and bind a specific card with `world.link_card`.
No cards are prebound. `payment.cards` lists linked source IDs; `payment.card_payment`
pays from a chosen source while `payment.transfer` uses wallet balance.
`payment.card_payments` checks receipts, including uncertain outcomes. Only
`completed` confirms a card payment; reuse the same operation UUID for retries.
Card funding currently supports matching USD accounts.

## Marketplace

The real marketplace is at <http://localhost:8449>, with native customer,
seller and administrator pages. All five residents have shop accounts using
their mailbox address and `ShopDemoPass123!`; the administrator is `admin` /
`ShopAdminDemo123!`. Carol's store and products come from `market.json` and
are imported by ShopService. Other residents discover products through
`shop.catalog`; delivery contents are not injected into their prompt.

Residents can create an unpaid order with `shop.order`, inspect its Payment
link with `shop.checkout` and pay with `shop.pay`. Omit `source` for balance or
select a bound card ID from `payment.cards`. Payment directly pays each seller;
the shop independently verifies the receipt. `shop.orders` and `shop.sales`
show buyer and seller views. `shop.downloads` and `shop.read_download` expose
purchased digital content only after payment. Sellers can open stores and
publish more products using `shop.open_store` and `shop.publish`.

The observer shows actual tool arguments and payment results. **Verified sales**
updates on the next dashboard refresh when a buyer's `shop.pay` returns a paid
order; the seller does not need to call `shop.sales`. Buyer `shop.orders` results
also update the panel. Repeated observations are deduplicated by checkout ID,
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
Stocks connect to both banks and the shared email service. Use `stock.register` and `stock.verify_email`
before stock operations; use `chat.register` once before chat operations.
The social network gives residents accounts that their devices are already
signed in to; see below.

When stocks are selected, build the Stock API image before building the generated world:

```sh
docker build -t emuvista/stock-api:0.1.0 ../../services/StockService
```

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
