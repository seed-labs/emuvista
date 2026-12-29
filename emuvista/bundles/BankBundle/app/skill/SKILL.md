---
name: ${instance}
description: >-
  Manage your ${display_name} accounts and debit cards. Check balances and search transactions.
---

This app connects only to ${display_name}. Run commands from this Skill directory.
To use a different bank, open its Skill.

### Sign in

Try the operation you want first. This app remembers your login. If asked to
sign in, use your `${instance}` email and bank password. The examples below use
placeholders. Supply the password and code as plain text on standard input.

```sh
scripts/bank.py login --email alice@mail.com <<'END'
<your bank password>
END
```

After `verification_sent`, open the newest `[${display_name}] Your verification code`
message using the Email Skill's `inbox` and `read NUMBER`. Return to this app.

```sh
scripts/bank.py verify-email <<'END'
<code from the email>
END
```

Keep leading zeros. Never forward the code. After `authenticated`, resume
your original operation. If the code expires, start a new login.

### Accounts and cards

| Command | What it does |
| --- | --- |
| `scripts/bank.py accounts` | List deposit accounts, balances, available amounts and linked card endings. |
| `scripts/bank.py cards` | List full card numbers, card types, linked deposit accounts, currencies, statuses and expiry dates. |
| `scripts/bank.py balance --card 0042` | Check the card status and the linked account's balance and available funds. |
| `scripts/bank.py transactions` | Show the latest 10 transactions across all your deposit accounts at this bank. |
| `scripts/bank.py savings-products` | Compare the deposit accounts this bank offers by name, currency and annual interest rate. |
| `scripts/bank.py open-account --currency USD` | Open an empty deposit account. If several products match, the bank lists them and waits for your choice. |
| `scripts/bank.py issue-card --account 0000017` | Request a debit card using the full deposit account number from `accounts`. Keep leading zeros. |

Your login gives you access to all your accounts at this bank. Each row in
`accounts` represents one deposit account. `balance` is the amount on the books
and `available` is the amount currently available. All cards in the same
`cardEndings` list draw on that one balance. Count each account once per currency.

To choose a product, use its exact name. For example, if the bank lists
`USD Savings`, run `scripts/bank.py open-account --currency USD --product "USD Savings"`.
When the bank offers only one product in that currency, the currency alone is enough.

New accounts start at zero and can receive deposits and transfers without a card.
The card uses the account's currency and balance. If `issue-card` returns
`confirmation_required`, `existingCards` lists the last four digits of active
cards on that account. No card was issued. Only if you want another card sharing
the same balance, run `scripts/bank.py issue-card --account 0000017 --additional`.

Use `cards` to find an active debit card. In a `balance` result, `status` describes
the card. Both `balance` and `available` belong to the linked deposit account.
A `blocked` or `expired` card cannot pay even when the account has funds.
Use a full card number or exactly four trailing digits to select a card.
If several cards match, run `cards` and use the full number.
If an application is unconfirmed, repeat the same command with the same details.
After success, repeating `open-account` or `issue-card --additional` starts a new application.

### Find transactions

| Command | What it shows |
| --- | --- |
| `scripts/bank.py transactions --account 0000017` | All activity on this account, including transfers and payments from every linked card. Works without a card. |
| `scripts/bank.py transactions --card 0042` | Only activity on this card. Use its full number if the last four digits match several cards. |
| `scripts/bank.py transactions --direction in --from 2026-12-01 --to 2026-12-15` | Money received between these dates, including both days. |
| `scripts/bank.py transactions --direction out --payee "Carol"` | Posted debits matching part of the payee's name. |
| `scripts/bank.py transactions --keyword "books"` | Matches in the type, description, platform or payee when recorded. |
| `scripts/bank.py transactions --status pending` | Card payments still awaiting confirmation. |

Choose one of `--account` or `--card`, or omit both. Combine other filters as needed.
Use `accounts` to find the account number when checking for a deposit or incoming transfer.
Results show the newest matches first. `total` counts all matches. For older entries,
repeat the same filters with `--before` and the returned `nextBefore` until it is null.
Use `--limit` to request 1 to 100 entries per page.

`--direction in` and `--direction out` only include posted money movements.
`completed` confirms the bank entry. Check the merchant's order separately if needed.
For `pending` or `needs_review`, check again before making another payment.
`declined` means the bank rejected the payment. `reversed` means the entry was undone.
