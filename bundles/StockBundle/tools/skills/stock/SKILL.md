---
name: stock
description: Register with the stock exchange, check holdings and prices, place orders, and fund your account.
---

Run `scripts/stock.py COMMAND --args -` here. Pass your exchange `email` and
`password` in the JSON, with an optional `instance`. You can check `market` without signing in.

| Command | Additional inputs |
| --- | --- |
| `register` | Display `name`. |
| `verify_email` | A `mailbox` object with `email` and `password`. Reads your verification message. |
| `login`, `cash`, `positions`, `orders`, `bank_links` | None. |
| `market` | `symbol`. |
| `place_order` | `client_order_id`, `symbol`, `side` (buy or sell), `quantity`, and `limit_price`. |
| `buy_from_system` | `client_order_id`, `symbol`, `quantity`, and optional `max_unit_price`. |
| `cancel_order` | `client_order_id`. |
| `bank_cards` | `bank`, `bank_account` with bank `email` and `password`, and `mailbox` as above. |
| `link_bank_card` | Same inputs as `bank_cards`, plus an active `card_id`. |
| `unlink_bank_card` | `bank_link_id`. |
| `deposit` | Fresh request `id`, `bank_link_id`, and `amount`. |
| `deposit_status` | Deposit request `id`. |

Supply credentials through stdin. Check the status of an order or deposit before retrying it.
