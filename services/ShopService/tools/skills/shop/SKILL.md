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
| `pay` | Order ID `order`, plus `wallet` with payment `email`, `password`, and `group`. Omit `source` to pay from balance, or use a linked card ID returned by the Payment Skill. |
| `orders`, `sales`, `downloads` | None. |
| `read_download` | `product` ID from downloads. |

If payment is pending or unknown, check `orders` before trying to pay again. You can resume an
existing order at any time.
