---
name: shopping
description: Browse the marketplace, buy an item using a wallet balance or linked card, and verify the order status.
---

Use the on-demand service tools. Their catalog lists the operations and the loaded tools provide the argument schemas.

1. Browse with `shop.catalog`. Use the product ID and price returned by the marketplace.
2. If you decide to buy, call `shop.order` with the product ID and quantity. Keep the request ID for any retry of the same order.
3. Call `shop.pay` with the order ID. Omit `source` to use the wallet balance. For card payment, first list your linked cards with `payment.cards` and use the returned source ID.
4. If payment is pending or the outcome is unknown, call `shop.orders` before attempting another payment. Use the status to confirm the purchase.
