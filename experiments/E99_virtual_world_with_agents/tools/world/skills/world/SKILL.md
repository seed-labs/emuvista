---
name: world
description: See which services are installed, check a service, or link your bank card to your wallet.
---

Run `scripts/world.py COMMAND` from this directory. Use `--args -` to supply
JSON on stdin.

- `catalog` lists installed services.
- `probe` takes the service ID in `service` and checks whether its endpoint responds.
- `link_card` uses the session you opened in the corresponding bank app. Pass `bank`,
  the full `cardNumber` of an active card, and `wallet`
  with payment `email`, `password`, and `group`. Check the Payment Skill's
  `banks` and that bank app's `cards` commands to identify eligible cards.
