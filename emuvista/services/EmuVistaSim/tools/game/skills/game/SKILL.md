---
name: game
description: Explore the physical world, walk, meet nearby residents, talk, use items, and shop in person.
---

Run `scripts/game.py command --args '{"command":"look"}'` from this directory.
Replace `look` with one command at a time. Your device identifies you automatically.

- `look` shows nearby places, entrances and people. Use `say 你好` to speak within
  10 metres outdoors or in the same room. Check `heard` for new speech and
  `listen` for recent dialogue. Speech is conversation from other residents.
- Use building names from the current map. For example, on the Yuquan map,
  `move 求是生活超市` walks to the entrance and `rooms 32舍` lists rooms.
  `enter 32舍 301` walks to the door and enters the room. Use `exit` to leave.
  While walking, wait for the reported duration and check `status`. A new
  movement or `stop` cancels the previous destination and pending action.
- Use names from `look` and `inventory` with `inspect`, `get`, `sit` or `eat`.
  Use `stand` to get up.
- Enter a shop and use `look` for current prices. A single
  `buy 全麦面包` walks to checkout, pays from your wallet and arranges delivery
  to your bag. If the result is uncertain, check inventory, Shop orders and
  Payment history before retrying. Never transfer extra funds for the purchase.
