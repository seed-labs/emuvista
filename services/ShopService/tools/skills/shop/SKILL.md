---
name: shop
description: Use the marketplace to browse products, manage orders or downloads, or run a store.
---

Choose the command that fits what you want to do. You can browse without creating an order, or come back later to an existing order.

```sh
scripts/shop.py catalog
scripts/shop.py orders
scripts/shop.py pay --args '{"order": 123}'
```

The payment example uses wallet balance. Use a linked card ID from the Payment Skill's `cards` command to pay by card. If a payment's status is pending or unknown, check `orders` before attempting another payment.
