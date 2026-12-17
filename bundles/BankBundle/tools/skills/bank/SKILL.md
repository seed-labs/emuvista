---
name: bank
description: View bank accounts and cards, open an account, request a card, or review card payments.
---

Run `scripts/bank.py COMMAND --args -` from this directory. Provide the bank ID
`bank`, your bank login `email` and `password`, and a `mailbox` object containing its
`email` and `password`. The script reads your mailbox to complete the bank's
first-party login. It handles the verification code inside the script.

- `accounts` lists your accounts and balances. `products` lists account products.
- `cards` lists your cards. `card_payments` lists card payments.
- `open_account` also takes `productId` and a fresh request UUID `id`.
- `issue_card` also takes `accountId` and a fresh request UUID `id`.
