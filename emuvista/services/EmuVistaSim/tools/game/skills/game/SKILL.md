---
name: game
description: Explore the physical world, walk, meet nearby residents, talk, use items, and shop in person.
---

Run the executable directly from any directory. Keep `command` as the action
and put one game command in the JSON value. Your device identifies you automatically.

```sh
~/.agents/skills/game/scripts/game.py command --args '{"command":"status"}'
```

- Movement and room changes include your surroundings. `status` refreshes nearby
  places, entrances and people, even while walking. `look` is also available.
  Use `say 你好` to speak within
  10 metres outdoors or in the same room. Check `heard` for new speech and
  `listen` for recent dialogue. Speech is conversation from other residents.
- Use `inspect 建筑名` to read a nearby building's description, distance
  and entry options without moving. Use a displayed name. Indoors, you can
  inspect your current building. For duplicate names, use the suggested label.
- Use the complete names shown by the map and room directory, including any numbered suffix.
  `move 建筑名` walks to the entrance and `rooms 建筑名` lists rooms.
  `enter 建筑名 房间名` walks to the door and enters the room. Use `exit` to leave.
  While walking, wait for the reported duration and check `status`. A new
  movement or `stop` cancels the previous destination and pending action.
- Outdoors, use `move 灯光球场` to walk onto a named surface, or `move 篮球场`
  to find a reachable court nearby. Use the name or type shown by `look`.
  Leave a virtual room with `exit` first.
- Use names from your surroundings and `inventory` with `inspect`, `get`, `sit` or `eat`.
  Use `stand` to leave a seat. Use `eat` to consume one portion from your bag.
- In a classroom, use `teach 讲台` to start class and `write 黑板 内容` to
  update the board. Students use `sit 座位01` then `attend` after class starts.
  The board and class roster appear in room observations. Use `status` for
  changes and `leave_activity` to stop. When the teacher leaves, class ends for everyone.
- Use `sleep 1号床` with your own bed or a free public bed. If walking, check
  `status` on arrival. If you are too rested to sleep, choose another activity
  or wait. Run `sleep` as the last command in a script. Falling asleep ends
  your turn. You get up automatically when rested or when a notification
  starts a new turn.
- Rooms with a sales counter show products, prices and stock.
  Use the shopping directions in your initial knowledge or look up the
  room with `rooms 建筑名`. Check `status` on arrival.
  A single `buy 商品名` pays from your wallet and puts one unit in your bag.
  Use the displayed product name. If payment is uncertain, check inventory,
  Shop orders and Payment history before retrying. Never transfer extra funds.
- Buying and eating are separate actions. A canteen's 就餐区 has seats.
  Use `eat 食物名` to consume one carried portion wherever you are.
