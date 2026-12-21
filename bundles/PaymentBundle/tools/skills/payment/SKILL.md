---
name: payment
description: Check wallets, link or unlink bank cards, pay by wallet or card and inspect receipts.
---

Run `scripts/payment.py COMMAND` from this directory. Add `--instance NAME` if you have multiple payment apps.

## Sign in and choose a wallet

- `login --email alice@mail.com` reads one line containing your payment password from standard input. Sign in once per session. The shop and card-linking tools reuse this session.
- `balance` lists all active wallets with their names, numbers, balances and currencies.
- `balance --currency USD` filters by currency. Use the currency shown in your own balance. When an action needs one wallet, add `--currency CODE` or use `--wallet NUMBER` if several share the same currency. A wallet name also works.

## Manage bank cards

| Command | Result |
| --- | --- |
| `banks` | Supported bank names for the selected wallet and currency. |
| `cards` | Linked cards with bank name, type, last four digits, currency and availability. Check the balance in the bank app. |
| `link-card --bank "South Bank" --card 9900010000000019` | Authorize this card. Sign in to the bank first and use your own full card number from the bank's `cards` command. |
| `unlink-card --bank "South Bank" --card 0019` | Revoke access to this linked card. The bank card itself stays open. |

For payments and unlinking, keep leading zeros. If multiple cards at the same bank share an ending, use the full number. A linked card can pay without another bank login. Availability does not guarantee sufficient funds.

## Send money

```sh
scripts/payment.py transfer --recipient bob@mail.com --amount 12.50
scripts/payment.py transfer --recipient bob@mail.com --amount 12.50 --bank "South Bank" --card 0019 --description "Lunch"
```

Choose one example. Omit both bank and card to pay from the wallet. A linked card requires both fields and a recipient in the same community. Notes are optional.

Every transfer starts with a preview. The amount is in your sending currency. A cross-currency preview shows the current exchange rate and estimated credit. The ledger checks the exchange path when you submit.

Public contact emails can change or match multiple wallets. Check the name, wallet number, amount and funding method. If unsure, ask the recipient for their wallet number.

- To send money, run the exact command beside the intended wallet, such as `scripts/payment.py confirm 3`. This is required even for one match.
- To discard the preview, run `scripts/payment.py cancel`. Only the latest preview can be confirmed. Cancelling cannot reverse a submitted payment.
- Only `completed` confirms payment. If the response is lost, the app checks the original transaction once. For `processing`, `debited` (bank debit confirmed, credit pending) or `unknown`, wait for an update or check the same receipt. Do not pay again. For `failed`, check the reason first.

For marketplace orders, use the Shop Skill's `pay` command so the shop can match the payment to the order.

## Find a payment

| Command | Result |
| --- | --- |
| `transactions` | Latest 10 payments across all wallets. |
| `transactions --direction in --party "Bob"` | Completed receipts from a matching name. Use `out` for spending. |
| `transactions --method card --currency USD` | Card payments in USD. Use `balance` for wallet payments. |
| `transactions --from 2026-12-01 --to 2026-12-15 --keyword Lunch` | Search notes over inclusive UTC dates. |
| `transactions --status debited` | Bank debits awaiting confirmation of the credit. Omit direction when checking unfinished payments. |
| `transactions --page 2 --limit 10` | Next page. Keep the same filters and page size (1–100). |
| `receipt 42` | Check the local receipt number from confirmation or transactions on this device. |
