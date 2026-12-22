# StockBundle

The complete cash-aware deployment has three parts:

| Part | Components | Responsibility |
| --- | --- | --- |
| Stock Service | Order gateway, order management, cash/share ledgers, and Stock database | Agent access, pre-trade checks, order coordination, reservations, and settlement |
| QuantReplay | Market Simulator, PostgreSQL, and Liquibase | FIX trading session, order book, matching, and simulator state |
| Bank | BankBundle | Deposits and withdrawals through linked USD cards |

The initial QuantReplay deployment for one simulated venue consists of:

| Component | Role |
| --- | --- |
| QuantReplay Market Simulator | FIX trading session, order book, matching, and internal market data |
| PostgreSQL | QuantReplay configuration and persisted simulator state |
| Liquibase | Initializes and upgrades the QuantReplay database schema |

`StockBundle` packages the API, a separate Stock PostgreSQL database, and the three QuantReplay roles as one SEED `ContainerBundle`. Use a SeedEmu version with `PreparedContainer.setDockerfileLines()`, such as the `master` ref used by example CI. Configure a rendered network with five free addresses, persistent storage, SMTP, and pinned image references for the three QuantReplay roles:

```python
from seedemu.compiler import Docker, Platform
from emuvista.bundles.StockBundle import StockBundle

emu.render()
stock = StockBundle(emu, images={
    "quantreplay": "ghcr.io/quod-financial/deploy_marketsim:<pinned-tag>",
    "quantreplay-db": "ghcr.io/quod-financial/postgres_marketsim:<pinned-tag>",
    "quantreplay-liquibase": "ghcr.io/quod-financial/liquibase:<pinned-tag>",
})
stock.addInternalNetwork(
    "150", "net0", [f"10.150.0.{i}" for i in range(10, 15)], "10.150.0.254"
)
stock.setEmailServer("smtp.example.org", username="stock", password="replace-me")
stock.setSavePath("./stock-state")
stock.enableHostAccess(8447)  # optional, bound to 127.0.0.1
stock.connectBank(bank, alias="south-bank")  # optional deposits and withdrawals

compiler = Docker(platform=Platform.AMD64)
compiler.addContainerBundle(stock)
emu.compile(compiler, "./output", override=True)
print("Stock admin token:", stock.getAdminToken())
```

From the repository root, build the [Stock Service API](../../services/StockService/README.md) image before compiling the emulator. You can also set the `api` image to an image reference available to the Docker host:

```sh
docker compose -f docker_images/bank/compose.yml build
docker build -t emuvista/stock-api:0.1.0 emuvista/services/StockService
```

Run `docker compose build` and `docker compose up -d` in `output/`. On routed networks the Stock API and ledger database use the emulated router as their default route. Keep the printed admin token secret. Without `setSavePath`, database state and credentials use a temporary host directory and do not survive a new compilation. The API's TLS certificate is self-signed; trust `stock/config/server.crt` in clients.

Call `setMarketData({"AMZ": "AMZN"}, env_file="../.env.market")` before assigning addresses to map simulation symbols to external quotes. Pass `disable_random_orders=True` to add a sixth container that disables QuantReplay-generated orders for those symbols after database migration. H24 uses this setup.

The upstream Quickstart uses `ghcr.io/quod-financial/deploy_marketsim` for the simulator, `ghcr.io/quod-financial/postgres_marketsim` for PostgreSQL, and `ghcr.io/quod-financial/liquibase` for migrations. It maps REST administration to port `9050` and FIX trading to `9051`. Pin and validate image versions for a deployment instead of relying on mutable tags. The upstream example targets a Linux AMD64 simulator image; configure the SEED Docker compiler and host accordingly.

The upstream REST API is for simulator administration and is documented as unsecured for simulated test environments. Keep it and the database on restricted internal networks; do not expose them to agents. Persist the database and simulator state when experiments need to survive container recreation. Run the generated deployment from the compiler output using the normal SEED Docker Compose workflow.

## Shared-world integration

`setInitialConfiguration()` accepts an `images` role map and an optional `sender`
mailbox. `connectEmail(email)` records the mail provider and resolves SMTP during
configuration. Set the hostname before declaring bank connections when network
placement will be assigned later. An optional constructor `resolver` selects the
world DNS resolver for all Stock components. H99 and E99 reuse these APIs.

The [Stock Skill](app/skill/SKILL.md) and [notification client](app/notifications.mjs)
share a device login. `setInitialConfiguration()` also accepts a `listings` map such as
`{"AMZ": {"name": "Amazon", "ticker": "AMZN"}}`. The ticker is optional.
Rebuild the bank and stock images together before using card transfers.
