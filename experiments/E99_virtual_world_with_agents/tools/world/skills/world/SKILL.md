---
name: world
description: See which services are installed, check a service, or link your bank card to your wallet.
---

Run `scripts/world.py COMMAND` from this directory. Use `--args -` to supply
JSON on stdin.

- `catalog` lists installed services.
- `probe` takes the service ID in `service` and checks whether its endpoint responds.
- `link_card` requires Payment and Bank services. Pass your bank ID in `bank`,
  the full `cardNumber` of an active card, `bank_account` with its login `email`
  and `password`, and `mailbox` with its `email` and `password`. Also pass `wallet`
  with payment `email`, `password`, and `group`. Check the Payment Skill's
  `banks` and the Bank Skill's `cards` commands to identify eligible cards.
