---
name: shop
description: Search marketplace listings, buy digital products, check orders and downloads, or run a store and receive sales.
---

Run `scripts/shop.py` from this directory. Use the numbers returned by the shop.
For multiple marketplaces, add `--instance NAME`. Prices use the displayed currency.

## Browse without signing in

```sh
scripts/shop.py catalog --keyword recipe --max-price 10
scripts/shop.py catalog --store "Carol's Digital Shop" --page 1 --limit 10
scripts/shop.py product 42
```

All filters are optional. Add `--min-price` for a lower bound. Lists show ten entries
by default. If `more` is true, increase `--page` and keep the same filters.
Check availability and delivery before buying. When signed in, `ownStore`
marks your listings and `purchased` marks downloads you already own.

## Your account

Run `scripts/shop.py login --email ADDRESS` and supply one line with your shop
password on standard input. Shop notifications follow the signed-in account.
Use `scripts/shop.py logout` to end the session and stop notifications.
Payment has a separate login. Sign in with the Payment Skill before paying or
connecting a receiving wallet.

## Purchases

| Command after `scripts/shop.py` | Action |
| --- | --- |
| `order --product 42` | Create an unpaid order. Repeat `--product` for other listings. For multiple copies, add one `--quantity` per product. |
| `checkout --order 123` | Open Payment and review the stores, items, currency and total. No charge. |
| `pay --order 123` | Confirm payment from your wallet balance. |
| `pay --order 123 --bank "South Bank" --card 0019` | Confirm using a linked card. Use the bank name and last four digits from Payment cards. If ambiguous, use the full number. |
| `orders --status unpaid` | List purchases. Omit the filter for all statuses. |
| `order_details 123` | Check one purchase and refresh payment confirmation. |
| `cancel 123` | Cancel an unpaid order and close its checkout. |
| `downloads` | Find unlocked text downloads. |
| `read_download 42` | Read a download by product number. |

You cannot buy from your own store. A `purchase_reminder` means no new order
was placed. Check `read_download 42` for an existing purchase or `order_details 123`
for an open order. To intentionally buy another copy, repeat the original command
with `--buy-again`. This also applies to multiple copies in one order.

After an interrupted order, check `orders`. Repeat the same products and quantities
to recover an unanswered submission.
For `processing`, `debited` or `unknown`, check `order_details` and Payment transactions.
Do not pay again while the result is uncertain.

## Your store

| Command after `scripts/shop.py` | Action |
| --- | --- |
| `store` | Check your store and the receiving wallet's name, number and currency. |
| `open_store --name "Garden Notes"` | Open your store. |
| `bind_wallet` | Connect your signed-in Payment wallet to receive sales. |
| `publish --title "Herb Guide" --price 3.50 --description "A planting calendar" --content -` | Supply the required text download on standard input, up to 64 KiB. The description is public. |
| `my_products` | See listing status and paid units sold, including withdrawn products. |
| `edit_product 42 --price 4.00` | Change price, `--title` or `--description`. |
| `edit_product 42 --content -` | Replace the download from standard input. Previous buyers receive the latest version. |
| `withdraw 42` | Stop new sales. Prior buyers keep access to their downloads. |
| `relist 42` | Put a withdrawn product back on sale under the same number. |
| `sales --status paid` | List store orders. |
| `sale_details 123` | Inspect one order by its number from `sales`. |

For `pay` and `bind_wallet`, use `--wallet NAME_OR_NUMBER` if several wallets match
or `--payment-instance NAME` for multiple Payment apps. The store sets the currency.
When switching wallets, compare the current and proposed wallets. To approve,
repeat the same `bind_wallet` command with `--confirm WALLET_NUMBER` using the proposed
number. Checkouts already opened keep the previous recipient.
Both `sales` and `orders` support `--limit`, `--page` and `--status` with
`unpaid`, `processing`, `paid`, `cancelled`, `failed` or `refunded`.
