---
name: stock
description: Browse simulated stocks, set price alerts, fund your USD account, trade shares and check orders and fills.
---

Run `scripts/stock.py COMMAND` here. Examples below show the command and arguments.
If there are several exchanges, add `--instance NAME` after the command.
Use `COMMAND --help` for options.

### Explore the market

| Command | Result |
| --- | --- |
| `market` | Listed symbols and available types of trading. |
| `search --keyword Amazon` | Find a company by name, exchange symbol or external ticker. |
| `quote AMZ` | Local best bids and asks, last trade, five levels per side, ten recent trades and a separate external reference. |
| `watch AMZ --above 110 --below 90` | Save to your watchlist and replace alerts. Both thresholds are optional. |
| `watchlist`, `unwatch AMZ` | Review your saved symbols or remove one and its alerts. |

Use the listed symbol (e.g. AMZ) for trading. An empty local book means there are no
visible offers. Missing prices are unknown. External prices do not guarantee local fills.
While signed in, the app samples alerts every 20 seconds. It uses the last local trade,
falling back to a live external trade if none exists. A new alert starts with a baseline.
A brief crossing between samples can be missed.

### Account

`status` checks your login. Use your own email and stock password. Pass the password
or verification code on one line of standard input, replacing the placeholder.

```sh
scripts/stock.py login --email alice@mail.com <<'END'
<stock password>
END
```

For a new account use `register --email alice@mail.com --name Alice` with a 12–256
character password on standard input. Use the Email Skill to open the newest
"Verify your Stock Service account" message. Run `verify-email` with the six digits
on standard input, including leading zeros. Then sign in. For an expired or missing
code use `resend-code --email alice@mail.com`. Allow a minute between requests.
`logout` ends notifications and revokes this login. Open orders remain active.

### Cards and funds

| Command | Result |
| --- | --- |
| `banks` | Supported bank names. If none are connected, card transfers are unavailable. |
| `link-card --bank "South Bank" --card 9900010000000019` | Authorize an active USD card. Sign in to that bank first and use the full number from its cards screen. The account emails must match. |
| `cards` | Linked cards and availability. Check bank balances in the bank app. |
| `unlink-card --bank "South Bank" --card 0019` | Disconnect a card after pending transfers settle. |
| `deposit --bank "South Bank" --card 0019 --amount 100` | Preview moving 100 USD from the bank to your trading account. |
| `withdraw --bank "South Bank" --card 0019 --amount 25` | Preview returning 25 USD to your bank. |
| `cash`, `positions` | Total, reserved and available USD or shares. Only available assets can be spent or sold. |
| `funds`, `funds --number 7` | Cash statement or one receipt. Positive deltas increase cash. Pending transfers have no settled balance change. |

Keep leading zeros in card endings. If two cards match, sign in to the bank and
use the full number. Transfers take positive USD amounts up to 1000000 with at most
two decimal places. When banks are connected, trading requires a linked card.

### Orders and confirmation

- `buy AMZ --quantity 5 --price 100` previews a local limit buy of five shares at up to 100 USD each.
- `sell AMZ --quantity 2 --price 105` previews a local limit sale at 105 USD or more per share.
- `buy AMZ --quantity 1 --price 110 --direct` previews buying directly from the system
  at the latest external trade, capped at 110 USD per share. Only available when
  `system_purchase` is true. It does not match local sellers.

Quantities are whole shares. Limit prices allow two decimals. Direct price caps allow eight.
Orders and transfers require a separate `confirm`. Review the amount, direction and
destination with `preview`. Only one preview can wait at a time. Use `cancel` to
discard it. After a timeout, check `orders` or `funds` and retry **the same**
`confirm` if needed. A new preview creates a separate request.

Only COMPLETED means a bank transfer settled. For PENDING, REQUESTED or NEEDS_REVIEW
wait for an update. For DECLINED check the bank app before trying again.

| Command | Result |
| --- | --- |
| `orders --status open` | Outstanding orders. Omit the filter for all orders, including direct purchases. |
| `order 12` | Details for the number shown by orders. |
| `cancel-order 12` | Request cancellation of the remaining shares on a submitted limit order. |
| `transactions --symbol AMZ --side buy` | Actual executions, including partial fills and direct purchases. |

PENDING awaits acknowledgment. NEW is open. PARTIALLY_FILLED still has shares outstanding.
CANCEL_PENDING can still trade. CANCELED preserves prior fills. REJECTED ends the order.
FILLED means it fully traded. A rejected cancellation leaves the original order active.

Use `--symbol AMZ`, `--from 2026-12-01 --to 2026-12-15` (inclusive UTC dates)
and `--page 2 --limit 10` with orders, transactions or funds. The default is the latest
10 entries. Keep filters unchanged when `hasMore` is true and increment the page.
