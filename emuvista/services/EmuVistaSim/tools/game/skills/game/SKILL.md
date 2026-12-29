---
name: game
description: Explore the physical world, walk, meet nearby residents, talk, use items, and shop in person.
---

Run the executable directly from any directory. Keep `command` as the action
and put one game command in the JSON value. Your device identifies you automatically.

```sh
~/.agents/skills/game/scripts/game.py command --args '{"command":"look"}'
```

- `look` shows nearby places, entrances and people. Use `say 你好` to speak within
  10 metres outdoors or in the same room. Check `heard` for new speech and
  `listen` for recent dialogue. Speech is conversation from other residents.
- Use `inspect 求是生活超市` to read a nearby building's description, distance
  and entry options without moving. Use a name from `look`. Indoors, you can
  inspect your current building. For duplicate names, use the suggested label.
- Use building names from the current map. For example, on the Yuquan map,
  `move 求是生活超市` walks to the entrance and `rooms 32舍` lists rooms.
  `enter 32舍 301` walks to the door and enters the room. Use `exit` to leave.
  For example, to walk to the supermarket entrance, run
  `~/.agents/skills/game/scripts/game.py command --args '{"command":"move 求是生活超市"}'`.
  While walking, wait for the reported duration and check `status`. A new
  movement or `stop` cancels the previous destination and pending action.
- Use names from `look` and `inventory` with `inspect`, `get`, `sit` or `eat`.
  Use `stand` to leave a seat. Use `eat` to consume one portion from your bag.
- In a classroom, use `teach 讲台` to start class and `write 黑板 内容` to
  update the board. Students use `sit 座位01` then `attend` after class starts.
  Use `look` to read the board, `status` to check your activity and
  `leave_activity` to stop. When the teacher leaves, class ends for everyone.
- Use `sleep 1号床` with your own bed or a free public bed. If walking, check
  `status` on arrival. Use `wake` to get up before acting again.
- Enter a shop and use `look` for current prices. A single
  `buy 全麦面包` walks to checkout, pays from your wallet and arranges delivery
  to your bag. If the result is uncertain, check inventory, Shop orders and
  Payment history before retrying. Never transfer extra funds for the purchase.
