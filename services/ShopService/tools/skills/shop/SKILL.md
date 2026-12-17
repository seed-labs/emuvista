---
name: shop
description: Browse the marketplace, publish products, buy items, or manage orders and downloads.
---

Run `scripts/shop.py COMMAND --args -` from this directory. Supply a JSON object with your
shop `email` and `password` through stdin.

| Command | Additional inputs |
| --- | --- |
| `catalog` | None. Browse without buying. |
| `open_store` | `name` |
| `publish` | `title`, integer `priceMinor`, optional `description` and digital `content`. |
| `order` | Fresh UUID `requestId`, and `items`, a list of `{"product": 123, "quantity": 1}` objects. |
| `checkout` | Order ID `order`. Opens a checkout without paying. |
| `pay` | Order ID `order`. Sign in with the Payment Skill first. Checkout selects a wallet for this order. Use `wallet` to distinguish wallets and `paymentInstance` to select among payment apps. |
| `orders`, `sales`, `downloads` | None. |
| `read_download` | `product` ID from downloads. |

For wallet balance, omit both `bank` and `card`. For a linked card, include both
`"bank": "South Bank"` and `"card": "0019"` from Payment's `cards` command.
Use the full number if two cards at the same bank share an ending.
Only `paid` confirms payment. The shop may take longer to confirm the order.
For `processing`, `debited` or `unknown`, wait or check `orders` and your
Payment transactions. Do not pay again. For `failed`, check the reason and contact the shop.
