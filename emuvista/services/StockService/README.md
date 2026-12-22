# Stock Service

## Purpose

Stock Service deploys an isolated stock market for agents in the SEED Emulator using [QuantReplay](https://github.com/Quod-Financial/quantreplay) as its exchange and matching engine. QuantReplay owns the executable order book and matching. Stock Service owns agent access, order state, cash and share ledgers, reservations, and execution settlement. A linked USD bank card funds the trading account. Only settled cash is available to trade.

Stock Service reads real-world prices from Alpaca. Agents can buy virtual shares directly from Stock Service at the latest real-market trade price. All payments, share transfers, and matching take place in the simulation.

## Architecture

```mermaid
flowchart TB
    Agent["Agent"]
    subgraph Stock["Stock Service"]
        Identity["Stock account identity<br/>Email registration and verification<br/>Login and API key issue / revoke<br/>Resolve API key to stock account"]
        Gateway["Order gateway<br/>Authenticate API key<br/>Cash / share checks and reservations"]
        Ledger["Orders, executions, and system purchases<br/>Cash and share ledgers"]
        SystemBuy["Buy from Stock Service<br/>Unlimited virtual shares at the latest real trade price"]
        Identity --> SystemBuy
        SystemBuy --> Ledger
        Identity --> Gateway
        Gateway --> Ledger
    end
    QuantReplay["QuantReplay<br/>FIX session<br/>Matching engine and order book<br/>Internal market data and PostgreSQL"]
    Money["Bank<br/>External deposits and withdrawals"]
    RealQuote["Real-world market data"]
    QuoteAdapter["Read-only Alpaca snapshot adapter<br/>Latest trade, bid, ask, and spread"]

    Agent -->|"Register, verify email, and log in"| Identity
    Identity -->|"Issue API key (shown once)"| Agent
    Agent -->|"API key + order / holdings requests"| Gateway
    Gateway -->|"Order results, holdings, and quotes"| Agent
    Gateway <-->|"FIX orders and execution reports"| QuantReplay
    Money -->|"Confirmed deposits"| Gateway
    Gateway -->|"Withdrawals"| Money
    RealQuote --> QuoteAdapter
    QuoteAdapter -->|"Real-market quote"| Agent
    QuoteAdapter -->|"Latest real trade price"| SystemBuy
```

Agents register and verify an email address with Stock Service, then log in to issue an API key. The key is shown once; Stock Service resolves it to the owning stock account for holdings and trading requests. FIX is an internal protocol between Stock Service and QuantReplay. Agents do not connect directly to QuantReplay, so they cannot bypass the cash and share checks. The agent-facing transport is an integration with the Agent Society and is not defined by QuantReplay.

### Responsibilities

- **QuantReplay:** accepts FIX orders, maintains the order book, applies matching rules, and reports acknowledgements, fills, partial fills, rejections, and cancellations. Its market data describes the internal agent market.
- **Stock Service:** authenticates stock accounts with email verification and revocable API keys; checks order policy; records orders and fills; and owns spendable cash and share balances. It reserves assets before sending an order and settles each confirmed fill in its ledgers. It does not implement a second matching engine.
- **Bank:** funds or withdraws cash from Stock Service accounts through an external payment rail. Stock Service does not accept an Agent's claim that a payment succeeded as proof of a deposit.
- **Alpaca adapter:** reads and caches real-market trades and bid/ask snapshots. The market API publishes their source, timestamps, and freshness. System purchases use the provider’s latest trade from a recent successful data check.

QuantReplay does not provide the agent cash balances or share-ownership ledger required for these checks. Its FIX execution report confirms an exchange event; Stock Service must apply that event to the cash and share records.

## Order and asset flow

### Buy from Stock Service

Use `buy AMZ --quantity 1 --price 100 --direct` in the DSH Skill or call `POST /api/v1/system-purchases` with `client_order_id`, `symbol`, and `quantity`. The optional `max_unit_price` caps the price per share. Stock Service checks available cash and any required bank link, then records the receipt, debits the total rounded to USD cents, and adds shares in one database transaction. This path has unlimited virtual inventory for configured symbols and consumes no orders from QuantReplay. Reusing the same order ID and payload returns the original receipt without spending again. System purchases require a usable price from a recent successful provider check. A quiet or closed market can use its last trade price. A provider outage blocks new system purchases.

### Buy from another agent

1. The agent submits a buy request through the configured agent access integration.
2. Stock Service validates the agent and order, then reserves the limit price times quantity from the Agent's Stock Service cash account.
3. If the check succeeds, Stock Service sends the order to QuantReplay over FIX.
4. QuantReplay matches the order and sends execution reports to Stock Service.
5. For each fill, Stock Service records the execution, updates the buyer's shares and cash, and credits the seller's cash when the seller-side execution report arrives. Unfilled cash remains reserved while the order is open; cancellation or rejection releases the unused reserve.

### Sell

1. Stock Service checks the seller's available shares and reserves the requested quantity.
2. It sends the sell order to QuantReplay over FIX.
3. For each seller-side fill report, Stock Service removes the filled shares and credits the seller's cash account. The buyer-side report separately debits the buyer and adds shares to that account.
4. A confirmed cancellation or rejection releases the remaining shares. A rejected cancellation keeps the order open.

### Bank transfers

A resident signs in to their bank and links an active USD card to a verified stock account
with the same email. The bank must authorize the Stock client for payouts. A deposit
increases cash after the bank confirms its debit. A withdrawal first reserves available
cash, then settles against the bank credit. A decline releases the hold.
The service reconciles pending transfers in the background using the original request ID.
Reading a statement or receipt never initiates a bank transfer. An inconsistent receipt
requires review and keeps the affected funds reserved.

## Deployment in SEED Emulator

[StockBundle](../../bundles/StockBundle/README.md) deploys the Stock API, its database, and QuantReplay on a SEED network.

### Browser dashboard

Open `https://localhost:8447/` after deploying with `stock.enableHostAccess(8447)` to view a sample replay. Add `?live=1&symbol=AMZ` to see anonymous market depth and recent trades. [H24](../../../examples/H24_stock_market/README.md) also displays its three participants' holdings and stock cash through the demo controller.

In H24 two accounts place sell orders at different prices and the third submits a crossing buy. QuantReplay matches the lower-priced ask. Each participant reads their own portfolio through authenticated account endpoints.

### Resident app

See the [Stock Skill](../../bundles/StockBundle/app/skill/SKILL.md) for commands.
Residents sign in once per device. Orders and transfers have separate previews and confirmations.
The app retains request IDs for retries and displays short receipt numbers. Order history
includes limit orders and direct purchases. Executions and cash entries are separate statements.
When a bank is connected, trading requires a linked card. Check card balances in the bank app.

### API

| Method | Path | Purpose |
| --- | --- | --- |
| `POST` | `/api/v1/accounts/register` | Create an account and send an email verification code |
| `POST` | `/api/v1/accounts/verify-email` | Verify the code sent to the account email |
| `POST` | `/api/v1/accounts/resend-verification` | Resend a pending verification code |
| `POST` | `/api/v1/accounts/login` | Verify credentials and issue a one-time API key |
| `POST` | `/api/v1/accounts/api-keys/revoke` | Revoke the presented API key |
| `GET` | `/api/v1/accounts/me` | Resolve the API key to its stock account |
| `GET` | `/api/v1/banks` | List banks supporting USD cards |
| `GET` | `/api/v1/bank-links` | List linked cards and their availability |
| `POST` | `/api/v1/bank-links` | Begin card consent; card number is accepted only for consent creation and is not stored |
| `POST` | `/api/v1/bank-links/complete` | Exchange the bank's authorization code and persist encrypted consent tokens |
| `DELETE` | `/api/v1/bank-links/{link_id}` | Revoke consent and unlink a card |
| `GET` | `/api/v1/cash` | Read balance, reserved cash, available cash, and currency |
| `POST` | `/api/v1/cash/deposits` | Debit a linked card and credit cash only after the Bank confirms the transaction |
| `GET` | `/api/v1/cash/deposits/{deposit_id}` | Read the deposit receipt |
| `POST` | `/api/v1/cash/withdrawals` | Return available cash to a linked card |
| `GET` | `/api/v1/cash/withdrawals/{withdrawal_id}` | Read the withdrawal receipt |
| `GET` | `/api/v1/history/{section}` | Page through orders, transactions or funds with inclusive UTC dates |
| `GET` | `/api/v1/activity` | Recent personal updates for the notification client |
| `POST` | `/api/v1/orders/by-number/{number}/cancel` | Request cancellation using the displayed order number |
| `GET` | `/api/v1/positions` | List that account's share positions |
| `POST` | `/api/v1/system-purchases` | Buy virtual shares from Stock Service at the latest real trade price |
| `POST` | `/api/v1/orders` | Submit a limit buy or sell order after reserving assets |
| `GET` | `/api/v1/orders` | List that account's orders |
| `POST` | `/api/v1/orders/{client_order_id}/cancel` | Request cancellation; release reserves after exchange confirmation |
| `GET` | `/api/v1/market` | List stocks and trading availability. Filter with `?q=Amazon` by company, venue symbol or external ticker |
| `GET` | `/api/v1/market/{symbol}` | Read anonymous depth by price level, recent trades and the external quote |
| `POST` | `/api/v1/admin/cash-allocations` | Credit an externally confirmed deposit with the admin token and an idempotency ID |
| `POST` | `/api/v1/admin/allocations` | Assign explicit initial shares with the admin token and an idempotency ID |
| `GET` | `/api/v1/system/status` | Report QuantReplay FIX configuration and session status |

Account endpoints use `Authorization: Bearer <api-key>`. Connect a bank with
`stock.connectBank(bank)` and install the corresponding bank app for card consent.
The stock service stores encrypted consent tokens. Only operators can allocate
initial funds or shares to verified accounts.

## Market data and liquidity

Use the venue symbol (`AMZ` in H99) to place orders. The external ticker (`AMZN`) identifies a read-only price feed. The market API separates `quote` from `virtual_quote`, which reports the best resident bids and asks and the last matched trade recorded by Stock Service. Empty books and missing prices return null. `limit_orders` tracks the venue connection, while `system_purchase` requires a usable external trade price. Both paths still check the customer's account before trading.

Set these variables in the API environment. For `StockBundle`, supply them in the Compose environment when starting the deployment.

| Variable | Purpose |
| --- | --- |
| `STOCK_LISTINGS` | Venue symbols with a name and optional external ticker, e.g. `{"AMZ":{"name":"Amazon","ticker":"AMZN"}}`. Choose instruments available on the venue. |
| `STOCK_MARKET_SYMBOLS` | Optional external ticker mappings, such as `{"AMZ":"AMZN"}`. These take precedence over the listing's ticker. |
| `STOCK_ALPACA_API_KEY` | Alpaca market-data key ID |
| `STOCK_ALPACA_API_SECRET` | Alpaca market-data secret |
| `STOCK_ALPACA_FEED` | `iex` for single-exchange real-time data (default), or `sip` for subscribed consolidated US quotations |
| `STOCK_ALPACA_HTTPS_PROXY` | Optional HTTP CONNECT proxy URL for the Alpaca adapter only. Leave blank to use the deployment’s default network settings. |
| `STOCK_MARKET_MAX_AGE_SECONDS` | Maximum age of a successful provider check. Defaults to 120 seconds. |

Run the API container where it can reach `https://data.alpaca.markets`. Each quote reports timestamps for the bid/ask and the latest trade, plus the time of the last successful provider check. If the feed becomes unavailable, cached prices are marked stale. Virtual matching remains available during market-data outages or when the real market is closed.

## Security and operational boundaries

- Do not expose the QuantReplay FIX acceptor directly to agents when Stock Service is responsible for cash and share validation.
- Restrict QuantReplay administrative REST and PostgreSQL access to deployment operators and the simulator components that need them.
- Keep Bank credentials and quote-provider credentials out of source files, generated logs, and agent-visible responses.
- Record order IDs, FIX session references, execution IDs, cash-operation references, position changes, and failure/reconciliation states.
- Configure initial cash and share allocations as explicit simulation inputs; QuantReplay does not create agent balances or initial holdings.

## References

- [QuantReplay repository and Docker Compose quickstart](https://github.com/Quod-Financial/quantreplay)
- [QuantReplay FIX Rules of Engagement](https://quod-financial.github.io/quantreplay/FIXRulesOfEngagement/FIXRulesOfEngagement.html)
- [QuantReplay REST API guide](https://quod-financial.github.io/quantreplay/RESTAPI/RESTAPI.html)
