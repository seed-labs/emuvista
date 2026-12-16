---
name: stock
description: Register with the stock exchange, check holdings and prices, place orders, and fund your account.
---

Run `scripts/stock.py COMMAND --args -` here. Pass JSON on stdin with an optional
`instance`. Include your stock `email` and `password` except for `market`,
`bank_cards` and `verify_email`.

| Command | Additional inputs |
| --- | --- |
| `register` | Display `name`. Read the new verification message with the Email Skill's `inbox`. |
| `verify_email` | Your registered `email` and `otp`, the six-digit code as a string. Keep leading zeros. |
| `login`, `cash`, `positions`, `orders`, `bank_links` | None. |
| `market` | `symbol`. |
| `place_order` | `client_order_id`, `symbol`, `side` (buy or sell), `quantity`, and `limit_price`. |
| `buy_from_system` | `client_order_id`, `symbol`, `quantity`, and optional `max_unit_price`. |
| `cancel_order` | `client_order_id`. |
| `bank_cards` | Sign in with the corresponding bank app first. Pass only `bank`. |
| `link_bank_card` | `bank` and an active `card_id` from `bank_cards`. Uses the signed-in bank session. |
| `unlink_bank_card` | `bank_link_id`. |
| `deposit` | Fresh request `id`, `bank_link_id`, and `amount`. |
| `deposit_status` | Deposit request `id`. |

Supply credentials through stdin. Check the status of an order or deposit before retrying it.
