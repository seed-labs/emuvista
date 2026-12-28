# Virtual world

Email, payment, two banks, a marketplace, domains, cloud storage, chat, stocks and a social network on the shared [H00 mini Internet](../H00_mini_internet/).
H00 supplies root, TLD, recursive and shared hosting DNS servers. `createworld`
registers separate application zones and their A/MX records before rendering.
H99 installs one [ClockService](../../emuvista/services/ClockService/) on AS150
at `10.150.0.55:8080` for both topologies, even without residents. The shop uses
its timestamps for orders. E99 residents use the same clock.
Network placement stays in the example through SEED's
native `addInternalNetwork()` API for Bundles and `Binding` for Services.
Domain registration and DNS hosting use the same Internet and Payment merchant
checkout. Agents are added by [E99](../../experiments/E99_virtual_world_with_agents/).
Use the application images already required by H20–H23; customized images are in [docker_images](../../docker_images/README.md).

```sh
docker compose -f ../../docker_images/bank/compose.yml build
docker build -t emuvista/stock-api:0.1.0 ../../emuvista/services/StockService
docker compose -f ../../docker_images/social/compose.yml build
python3 virtual_world.py
cd output
DOCKER_BUILDKIT=0 docker compose build
docker compose up -d
```

The default uses the full topology and installs all applications. To run a
smaller world, choose a topology and the systems you want before building:

```sh
python3 virtual_world.py --topology compact --services email chat cloud
```

Available systems are `email`, `payment`, `south-bank`, `north-bank`, `shop`,
`domains`, `stock`, `cloud`, `chat` and `social`. Selecting a bank or stocks also
adds email. Selecting the marketplace or domains also adds payment. Optional
connections, such as bank-card payments, are enabled when their systems are
selected. An empty `--services` starts the network, DNS and shared clock without applications.
Experiments supplying a map, such as [E99](../../experiments/E99_virtual_world_with_agents/README.md#select-services),
also offer `emuvistasim`. Selecting it adds `shop` and its dependency `payment`.
Standalone H99 has no map and offers only the digital services listed above.

Build the Stock API image only for deployments that include `stock`, and the
Mastodon image only for those that include `social` (see [Social network](#social-network)).
Before changing topology or applications, run `docker compose down` from the
current `output` directory.

| Application | Host URL | Access |
| --- | --- | --- |
| Marketplace | http://localhost:8449 | `admin` / `ShopAdminDemo123!` |
| Payment | http://localhost:8443/login-mail | Register in the Payments community |
| South Bank | http://localhost:8444 | Register a new bank profile |
| North Bank | http://localhost:8447 | Register a new bank profile |
| Bank staff | http://localhost:8446 / http://localhost:8448 | `mifos` / `password`, tenant `default` |
| Webmail | http://localhost:8445/webmail/ | `admin@mail.com` / `MailAdminDemo123!` |
| Domain registrar | http://localhost:18080 | Register a customer account |
| Registrar administration | http://localhost:18080/admin | `admin@domains.com` / `DomainAdminDemo123!` |
| Domain registry | http://localhost:18081 | `admin@domains.com` / `RegistryAdminDemo123!` |
| Cloud drive | http://localhost:8451 | `admin` / `CloudAdminDemo123!` |
| Chat | http://localhost:8452 | Register a chat account |
| Stock API | https://localhost:8450/health | Self-signed HTTPS; register through the API or Agent tools |
| Social network | http://localhost:8453 | `admin@social.com` / `mastodonadmin` |
| Internet Map | http://localhost:8080 | — |

| Account | Password | Use |
| --- | --- | --- |
| `admin@payment.com` | `PaymentAdmin123!` | Built-in payment administrator |
| `admin@mail.com` | `MailAdminDemo123!` | Built-in mail administrator |
| `mifos` | `password` | Built-in administrator at both banks; tenant `default` |
| `southbank@mail.com` | `BankMailDemo123!` | South Bank verification codes and alerts |
| `northbank@mail.com` | `BankMailDemo123!` | North Bank verification codes and alerts |
| `payment@mail.com` | `PaymentMailDemo123!` | Payment registration and notification sender |
| `domains@mail.com` | `DomainMerchantDemo123!` | Registrar's Payment account; initial balance zero |

Wait for initializers before logging in. H99 starts infrastructure and administrator and sender
accounts only, with no residents or personal opening balances. The registrar has
an institutional wallet to receive invoice payments. `world.json` defines domains,
bank products, sender mailboxes and domain-service settings.
Administrator credentials are built into each Bundle. Personal mailboxes, wallet balances, bank
accounts and cards are declared in [E99 initial.json](../../experiments/E99_virtual_world_with_agents/initial.json).
Run E99 to initialize those residents and their Agents. Once Mailu creates the
mailboxes, each bank can register customers independently.

Inside the town, DNS resolves these HTTP addresses:

| Application | Internal URL |
| --- | --- |
| Payment | http://payment.com |
| South Bank | http://southbank.com |
| North Bank | http://northbank.com |
| Webmail | http://mail.com/webmail/ |
| Bank staff | http://staff.southbank.com / http://staff.northbank.com |
| Domain registrar | http://domains.com:8080 |
| Marketplace | http://shop.com |
| Cloud drive | http://cloud.com |
| Chat | http://chat.com:6060 |
| Stock API | https://stock.com:8447 |
| Social network | http://social.com |

`world.json` contains one entry per application (`email`, `payment`,
`south-bank`, `north-bank`, `shop`, `emuvistasim`, `domains`, `stock`, `cloud`, `chat`, `social`). Common fields have the same meaning:

| Field | Meaning |
| --- | --- |
| `hostname` | Internal service domain |
| `asn` | Deployment autonomous system; this example uses its `net0` network |
| `address` | Last byte of the first container address in `net0`, default 10, for systems that share an AS |
| `port` | Host browser port |
| `configuration` | Application configuration and institutional accounts |
| `connections` | Partner instance names, grouped by `email`, `bank`, `payment` or `shop` |

Bank-specific deployment fields include `name` and `staffPort`. Bank initialization
contains its sender mailbox. Connections do not require intermediary accounts or prefunded wallets.
Bundle types are defined once in `virtual_world.py`; JSON only supplies their settings.
Every bundle receives its domain through `setHostname()` and its business data
through `setInitialConfiguration()`.
There is no separate hostname map or bank list. DNS records and container
placement use the same per-instance settings.
Host access keeps the mapped ports above and does not require host DNS changes.

Payment **Bank cards** supports selecting a bank, entering a card number and
completing bank login/consent. Bank **Summary** and **Savings** show full card
numbers to their owner. Choose wallet balance or a linked card when paying.
No cards are prebound. See [payment-api.md](payment-api.md) for API use.

Card payments directly debit the selected bank account and credit the recipient
wallet in the same currency. The payer's wallet is unchanged. Bank history records
the payment platform, actual recipient, description and debit transaction ID.
Cross-currency card funding is not implemented.

## Buy a domain

1. Prepare a Payment account with a balance or link a funded bank card, as described below.
2. Open <http://localhost:18080>, register a registrar customer, and complete the
   contact details, including address, country and phone number. Registrar and
   Payment accounts are independent.
3. Order an available `.com`, `.net` or `.org` domain. Registration costs USD 11.99
   by default. Choose **Payment balance or bank card** on the invoice and click
   **Continue to Payment**.
4. Sign in to Payment and choose wallet balance or a previously linked card.
   Confirm payment, then select **Return to merchant**.
5. The invoice becomes paid and the domain order activates. USD 11.99 is credited
   directly to the registrar's Payment wallet. The registrar verifies the receipt
   server-to-server; a return-page visit does not prove payment.
6. Order the free DNS hosting product, attach the purchased domain, and use its
   management page to add records. The provided nameservers are
   `ns1.hosting.com` (`10.170.0.10`) and `ns2.hosting.com` (`10.171.0.10`). Set
   those nameservers on the domain. Registry publishes parent delegations about
   every 30 seconds. Query the town resolver at `10.150.0.54` to verify resolution.

Infrastructure domains are reserved. H99 uses no FakePayment instance: domain
invoices and marketplace orders share the existing Payment checkout, including
its bank-card support. H12 retains its standalone simulated gateway.
The registry and both DNS hosting nodes have their own emulated IPs; only the
registrar and registry websites publish host ports.

## Create users while the world is running

1. **Email:** open <http://localhost:8445/admin/user/signup/mail.com>, choose an address
   and password, then use <http://localhost:8445/webmail/> to read verification messages.
2. **Payment:** open <http://localhost:8443/groups/SEED/signup>. Register, follow the
   confirmation email, log in and submit your member profile. The payment administrator
   opens `/groups/SEED/admin/accounts` and **Accepts** the member request. The wallet starts at zero.
3. **Bank:** open South Bank or North Bank and select **Register**. Enter your name,
   email and a password of 15–64 characters with uppercase, lowercase, a number and a symbol.
   Verify the email code, then log in using the next email code.
4. **Account and card:** open **Savings → Open account**, choose **USD** and submit.
   Open the new account, then choose **Apply for a debit card**. Accounts and cards
   are created immediately in this simulation; the opening balance is zero.
5. **Money:** bank staff log in with `mifos` / `password`, tenant `default`. Under
   **Institution → Clients**, select the person and savings account. Choose
   **Deposit**, enter e.g. `100`, select **Simulation**, and submit. This records a
   simulated cash deposit; it does not require another account to supply the money.
6. **Spend:** register and approve another payment user as the recipient. The payer
   opens **Bank cards** in Payment, selects the bank, enters the new card number and
   completes bank authorization. Pay the recipient with that card. A USD 10 payment
   from the USD 100 account leaves USD 90 at the bank and credits USD 10 to the
   recipient wallet; the payer wallet remains zero. The recipient can then pay from
   their wallet balance.

No JSON edits, recompilation or restart are needed for these operations. Users and
cards created at runtime remain in application state. Email links use localhost
when host access is enabled; inside the emulator, use the corresponding service
URL with the same path and token. E99 remains the optional way to initialize people
and run Agents automatically.

## Build a world from Python

H99 loads `world.json` once. `createworld(state=None)` returns a native, unrendered
SEED `Emulator` and a separate system map. Add any extra services before calling
`compile_world`.

```python
emu, systems = createworld()
compile_world(emu, systems, "output")
```

For experiments with residents, follow the [E99 entry point](../../experiments/E99_virtual_world_with_agents/virtual_world_with_agents.py).

1. Call `parse_world_arguments(parser, with_map=True)` to include map options.
   `create_experiment_world` uses the experiment's directory, name and scenario
   to prepare the map and Play account when EmuVistaSim is selected.
2. Initialize accounts, register tools and create agents in the experiment. Call
   `bind_resident` once per agent to place its host, label saved state and register
   the host with EmuVistaSim when enabled.
3. Add the agent layer and call `compile_world`. H99 renders the network, attaches
   containers with `createcompiler` and invokes the native Docker compiler. After
   compilation, deployments with EmuVistaSim receive the Play client and socket directory.

Each application declares its partners in `world.json`, for example:

```json
"connections": {"email": ["email"]}
```

A payment instance uses `"connections": {"bank": ["south-bank", "north-bank"]}`.
Separate passes read these lists and call:

```python
bank.connectEmail(email)
payment.connectBank(bank)
```

These calls record references. During `configure()`, the Bundles resolve mail
access, register OAuth clients and callbacks, configure direct debit and external credit, and generate browser URL mappings and readiness dependencies. Repeating
`connectBank()` adds another bank; repeating `connectEmail()` adds another mailbox
provider. Multiple payment instances can connect to the same bank; each receives
its own client ID, secret and callbacks. Users still link their own cards through
login and consent. No concrete instance pairing is hardcoded in Python.

Without `--state`, compilation starts fresh. `--state .runtime/world` preserves
bank, email, wallet, marketplace, domain, cloud, chat, stock and social network state. Stop the world with `docker compose down`
before recompiling. H99 and E99 use the same host ports; run one at a time.

After upgrading from the intermediary-account payment version, regenerate the
deployment with fresh state. Rebuild the four customized application images
listed in [docker_images](../../docker_images/README.md), then rebuild the generated
Compose services before starting.

## Marketplace

Open <http://localhost:8449> (inside the world: <http://shop.com>).
Administrator: `admin` / `ShopAdminDemo123!`. H99 starts with no customer stores
or products. Register at `/my-account/`, open a store at `/store-registration/`,
connect your Payment receiving wallet under **Account details**, and publish
products in `/dashboard/products`.

Buyers checkout through Payment and choose balance or a linked bank card.
The shop verifies the payment before completing the order and unlocking digital
downloads. Seller dashboards show their own orders. `world.json` declares
`"connections": {"email": ["email"], "payment": ["payment"]}` for the shop.
See [H23](../H23_shop_service/) for a prepopulated marketplace and walkthrough.

## Cloud, chat and stocks

H99 includes CloudDriveService, ChatService and StockBundle. Cloud storage uses
three native nodes in AS170, and chat uses one node in AS163. StockBundle uses
five containers in AS162 and connects to the mail provider and both banks.
Company applications are covered by [H98](../H98_virtual_company/).

Internal addresses are `http://cloud.com`, `http://chat.com:6060` and
`https://stock.com:8447`. Stock's HTTPS certificate is self-signed. Its API is
separate from H24's scripted three-agent dashboard; H99 does not deploy that demo.
H99 and E99 inherit the pinned AMD64 QuantReplay images from [StockBundle](../../emuvista/bundles/StockBundle/README.md#quantreplay-compatibility). They keep the venue's default synthetic orders enabled on fresh databases.
Build the Stock API image before building the generated deployment:

```sh
docker build -t emuvista/stock-api:0.1.0 ../../emuvista/services/StockService
```

Chat downloads and verifies its pinned server archive during image construction;
no local package is required. Cloud administrator credentials are shown above.
H99 does not create resident accounts. E99 adds personal cloud accounts and chat
and stock credentials, registers the service-owned tools, and lets residents
register their own chat and stock accounts. Stock registration sends a verification
email through `stock@mail.com`. Residents can link their own bank cards and fund
their stock accounts. Live external quotes require separate market-data credentials;
they are not required to start the local venue or use its simulated order book.

## Social network

`social` deploys [SocialNetworkBundle](../../emuvista/bundles/SocialNetworkBundle/): Mastodon's
development version with its recommended timeline, in seven containers. Build its
image before building the generated deployment:

```sh
docker compose -f ../../docker_images/social/compose.yml build
```

The build uses a Mastodon checkout beside this repository, or the path or Git URL
in `MASTODON_SOURCE`, as described in [docker_images](../../docker_images/README.md).
Without a checkout, use the Git URL and commit from
[H25's example.yaml](../H25_social_network_service/example.yaml), as the smoke tests do.
To leave the social network out, list the other systems in `--services`.
The containers share AS163 with chat, at `10.163.0.20` (gateway) to `10.163.0.26`.
Mastodon's development server needs several minutes to start; its initializer and
health checks show when it is ready. H99 creates only the built-in administrator.
[E99](../../experiments/E99_virtual_world_with_agents/) adds an account for each
resident and gives their devices the social Skill.

H99 and E99 use `social.recommendationStrategy` in [world.json](world.json)
for the recommended timeline. It defaults to `for_you`. To override it for one
deployment, pass `--social-strategy random` or `--social-strategy popularity`
when including `social`.
