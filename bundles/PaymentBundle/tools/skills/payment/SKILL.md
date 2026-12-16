---
name: payment
description: Check a wallet, transfer funds, see linked cards, or pay from a linked card.
---

Run `scripts/payment.py COMMAND --args -` from this Skill directory.
Pass a JSON object with your payment `email`, `password`, and `group` to stdin.
Supply `instance` if you need to select a different payment service.
The recipient must resolve to a different wallet account, even if you own both.

| Command | Additional inputs |
| --- | --- |
| `balance` | None. The amount is in minor units. |
| `transfer` | `recipient` email, integer `amountMinor`, `description`, and fresh UUID `id`. |
| `banks` | None. Lists banks that can be linked. |
| `cards` | None. Lists linked cards. `available` indicates whether the card is accessible. `availableBalanceMinor` gives the available funds in minor units, or `null` if unknown. |
| `card_payment` | Same inputs as `transfer`, plus the linked `source` ID from `cards`. |
| `card_payments` | Optional payment UUID `id`. |
| `receipt` | Payment or transfer UUID `id`. |
| `history` | None. |

If a payment times out, check `receipt` or `card_payments` before attempting it again. Use
the same transaction ID when retrying.
