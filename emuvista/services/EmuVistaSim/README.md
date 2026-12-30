# EmuVistaSim

EmuVistaSim runs a multiplayer Python world, with optional SEED deployment and Unreal Engine integration.

- [`world/`](world/) contains the map, players, interactions, chat and HTTP server. Run `python3 world/server.py --map MAP.json --agents ROSTER.json` from this directory with Python 3.10 or later. The base world uses only the standard library. A minimal local roster is `[{"id":"alice","name":"Alice","address":"127.0.0.1"}]`.
- [`plugins/play/`](plugins/play/) serves the shared browser client used by [H40](../../../examples/H40_build_map_from_realworld/) and [E99](../../../experiments/E99_virtual_world_with_agents/). Omit `--agents` when starting a world with only browser players.
- DSH uses the [game Skill](tools/game/skills/game/SKILL.md) and [game.py](tools/game/skills/game/scripts/game.py). LangChain exposes [`game.command`](tools/game/tools.json) through [handlers.py](tools/game/handlers.py). Both use the [shared client](tools/game/skills/game/scripts/client.py) to send commands to Sim.
- [`EmuVistaSimService.py`](EmuVistaSimService.py) declares the SEED layer dependencies and creates an `EmuVistaSimServer` for each virtual node.
- [`EmuVistaSimServer.py`](EmuVistaSimServer.py) configures the node, installs the Python world, and sets the startup command for [`world/server.py`](world/server.py). [`tools/game/`](tools/game/) exposes the resident command API to agents.

## World code guide

[server.py](world/server.py) handles HTTP, the Play socket and startup.
[game.py](world/game.py) loads the world, identifies players and serializes multiplayer
commands and purchases. [views.py](world/views.py) builds the scene and SVG map.
[world_map.py](world/world_map.py) owns map data, shared occupancy and spatial queries.
[navigation.py](world/navigation.py) computes routes.

A command goes from `Player.execute_local()` to [commands.py](world/map_objects/players/commands.py).
[targets.py](world/map_objects/players/targets.py) resolves names. If the player needs to
approach a target, [Walk](world/map_objects/players/walk.py) keeps the pending command until
arrival. The dispatcher then rechecks the interaction. Edit [look.py](world/map_objects/players/look.py)
for text observations and [actions.py](world/map_objects/actions.py) for item action bindings.

### Player state

Read [player.state](world/map_objects/players/state.py) for the three dimensions of a player's
current state. These values are derived from the walk, seat, bed and shared session.

| Situation | `movement` | `posture` | `activity` |
| --- | --- | --- | --- |
| Walking outside | `walking` | `standing` | `idle` |
| Waiting in a seat | `idle` | `sitting` | `idle` |
| Attending class | `idle` | `sitting` | `attending` |
| Teaching | `idle` | `standing` | `teaching` |
| Working at a desk | `idle` | `sitting` | `working` |
| Sleeping | `idle` | `lying` | `sleeping` |

Use commands to change state so the world can enforce capacity and activity membership.
`player.state.snapshot()` supplies the existing `walk`, `seated_on`, `sleeping_on` and
`activity` fields to Play and multiplayer clients. Runtime state stays out of saved maps.

### Resident state API

`GET /api/me/state` returns the caller's current physical state. Sim uses the same
roster IP or bearer key as `/command`. Through online Play, send the same
`Authorization: Bearer <uuid>` header used for `/join`. Unknown identities receive
HTTP 403. A rostered resident who has not entered the world receives HTTP 409
and can call `POST /join` with `{}` first. Reading state never creates a player.

```json
{
  "session": "d6e8cb09-46b1-4253-b73a-621917d63fc6",
  "location": {"name": "Library / Hall", "building": "Library", "room": "Hall", "position": [0, 0, 0]},
  "movement": {"status": "idle", "destination": null, "target": null, "remaining_distance": 0, "remaining_seconds": 0},
  "posture": {"status": "sitting", "object": "Chair"},
  "activity": {"status": "idle"},
  "inventory": [{"name": "Book", "count": 1}],
  "surroundings": {"people": [], "objects": ["Chair"]}
}
```

Positions and walking targets use Sim coordinates. A walk can have a target without
a named destination. Activities can include `kind`, `role`, `leader` and `participants`.
The surroundings list visible items and residents in the same room or, outdoors,
within hearing range. Sampling advances timed walks and activities as in the viewer.
An action scheduled for arrival can complete during a read. Its result remains
available through `status`. Reading state leaves unread speech untouched.

### Paid office work

Set an existing building's interior to `{"prefab": "office", "desks": 6}` or use
`BuildingAsset.load("office")`. The [office template](world/map_objects/prefabs/office/template.json)
adds an office and a meeting room. Each desk supports one independent shift.
Use `work 工位01` at a free desk, then `status` to check the remaining time.
Standing up, changing seats, leaving the room or using `leave_activity` cancels unfinished work.

After connecting Payment, call `enableActivityIncome(payment, rules, employer, state=directory)`
on the Sim server. For example, `{"working": {"seconds": 600, "amount_minor": 600}}`
pays USD 6 for a ten-minute shift. Supply a new SEED wallet record with a name, email,
password and opening balance for the employer. Keep its credentials stable with saved state.
Only rostered agents with wallets can work. Classrooms do not generate wages.
The [payment worker](world/activity_income.py) records completed shifts in SQLite
and checks uncertain transfers by ID before retrying. Active shifts end on server restart.

## Running an experiment

For a single-player preview, run `python3 start.py play` in [H40](../../../examples/H40_build_map_from_realworld/). Stop it with `python3 start.py play --stop`. Use `--map` to select a map and `--port` to select the preview port. The local preview needs only the Python standard library.

For a world with residents, follow the [E99 deployment instructions](../../../experiments/E99_virtual_world_with_agents/README.md#physical-world-and-play). E41 uses the same commands from its own directory. Compile with `python3 virtual_world_with_agents.py`, build the generated images, then use `python3 start.py`. Running residents can incur model charges.

## Play and Unreal Engine

Play serves the browser and the UE viewer on `127.0.0.1:8088`. E41 and [E99](../../../experiments/E99_virtual_world_with_agents/README.md#physical-world-and-play) use an independent Monitor on `127.0.0.1:8090`. The editor and packaged game fetch `/api/map` on scene entry and retry until the server responds with a valid map. They never read a local map. Restart the scene to load a different map. For a custom Play port, pass the same port to UE with `-PlayPort` (for example, `-PlayPort=18088`).

| Play route | Data |
| --- | --- |
| `/api/map` | Static geometry captured when Sim or the local preview loaded the map. |
| `/api/agents` | Live avatar positions, appearance, walking paths and active speech bubbles for local previews and E41/E99. |
| `/api/world` | World name, positions in simulation coordinates, inventories and the SVG map. |
| `/api/state` | Player identities and empty call lists in H40, E41 and E99. For tool calls, use the separate Monitor’s `/api/state` on port 8090 by default. |

These GET requests do not join a player. Opening the online browser page joins one through `/live`. The browser, UE and Sim HTTP calls share one host port. Host Play uses the private `sim/api.sock` Unix socket in the deployment directory to reach the same request handler as the container's TCP port 8088. No Sim TCP ports are published by Docker in H40, E41 or E99. Keep the deployment on a Linux filesystem that supports Unix sockets.

External players can POST JSON to `/join` and `/command` through online Play. Generate a private UUIDv4 and send it as `Authorization: Bearer <uuid>` on both requests. Join with `{"name":"Visitor"}`, then send commands such as `{"command":"look"}`. Each key identifies a separate player. The browser form uses its own identity. Shop callbacks remain internal.

H40 stores east, north and up in metres in `map.json`. Browser coordinates, `/live` and `move` use those same axes. For Unreal's left-handed world, Play in H40, E41 and E99 converts both `/api/map` and `/api/agents` to east, south and up in metres. For a north-up overhead view, use pitch −90° and yaw −90°.

After the map loads, the UE map generator requests `/api/agents` directly, with one request in flight and a 0.2 s delay after each successful response. The editor and packaged game display named avatars for outdoor players and spatial rooms. Virtual rooms hide their occupants. Changing the session replaces the previous avatars. Failed requests retry after one second and stale avatars are cleared after five seconds without a valid snapshot. The fixed `-E20WalkPreview` demonstration skips live synchronization.

The default camera frames the initial group once if the viewer has not moved. Press **F** to move the camera to the next visible resident. **Tab** opens the player list. Changing the map requires re-entering the scene.

During a walk, `/api/agents` includes `walk.id` and `walk.path`. The path starts at the current foot position and lists the remaining turns and destination in metres. The simulation controls the route, speed and arrival.

With Play on the default port, double-click the packaged UE executable to see speech bubbles. E41 and E99 enable speech during deployment. Host Play automatically reads `speech.key` from the selected output directory and uses it over the private Sim socket. Local clients of Play can read active speech without a key. Direct requests to Sim inside the emulated network still need the read-only bearer key for speech.

In a local preview, type `say Hello` in Play to test a bubble without running agents. UE shows the latest utterance for up to six seconds when the camera is within ten metres and has a clear line of sight to the speaker.

## SEED deployment

- Import `EmuVistaSim` from `emuvista.services.EmuVistaSim`. Call `install(vnode)` and bind the vnode to an emulator host.
- On the returned server, `setMap(path)` copies the map into the image by default. H40, E41 and E99 use `setMap(path, mount=True)` to bind-mount the host file read-only at `/opt/world/map.json`. Keep the source file outside the compilation output. The game loads it at startup, so restart the game container after editing the file. Use `setWorldDirectory(path)` to mount a custom implementation read-only.
- `setResidents(roster)` registers resident IDs, names and network addresses. `setHostname(address)` configures the game URL exported by `agents.addToolsFrom(server)`.
- Resident nodes use port 8088 for state and commands. Use `enablePlay()` for host Play and create a private `sim/` directory (mode 0700) under the compiled output. For a standalone deployment without Play, `enableHostAccess(port)` publishes the Sim API directly on loopback (default 8088).
- Call `connectPayment(payment, wallets)` before `agents.addToolsFrom(game)`. Map resident IDs to public Payment account IDs in `wallets`. Install the Payment tools with `agents.addToolsFrom(payment)`.
- Set the cash register owner to the merchant’s name. Add products to its catalog with `register.add_product("bread", "面包", price=3, type="food")`. Direct wallet transfers support up to USD 100 per unit. In spatial rooms, `buy <product name>` moves the buyer within 1.5 m of the register in Python. Virtual rooms only require the buyer to be in the room.
- For Payment-only purchases, the LangChain handler requires `payment.balance`, `payment.transfer` and `payment.receipt`. The register supplies the seller, price and transfer UUID. The handler checks the committed receipt against the UUID, payer, payee, amount and currency before calling `/purchase/confirm`. The game trusts the deployed tool with a shared confirmation token and delivers once per pending transfer. This flow is for trusted simulation nodes. The game has no independent access to the wallet ledger.
- For in-store and online purchases, call `game.connectShop(shop, delivery_key, registers=register_ids)` after `connectPayment`. The [physical world plugin](plugins/physical_world.py) installs the [Shop loader](plugins/shop.php) and creates one Shop storefront and Payment wallet per sales room. All registers in the room must share the same merchant name. Use distinct merchant names for different sales rooms. Give each register a stable ID. It prefixes that register’s product keys, so local codes can repeat across counters. DSH requires both Shop and Payment for in-store purchases. For LangChain, allow `game.command`, `payment.balance`, `shop.order`, `shop.checkout`, `shop.pay` and `shop.orders`.
- In the store, read product names in the room description and send `buy 全麦面包` once. For online purchases with [LangChain’s Shop tools](../ShopService/app/tools/tools.json), find numeric product IDs with `shop.catalog`, pass an `items` list to `shop.order`, review the order with `shop.checkout` and confirm with `shop.pay`. Shop verifies payment and sends a keyed request to `/shop/deliver`.

Use `game.command` with `say <message>` to speak a single line of up to 120 characters. Only listeners within 10 m at that instant can hear it. Both players must be outdoors or in the same room. New speech is delivered in the next ordinary command’s `heard` array. `listen` returns the last ten messages received by this player and `look` lists who can currently hear them.

See [H40](../../../examples/H40_build_map_from_realworld/) for map generation and single-player preview, and [E99](../../../experiments/E99_virtual_world_with_agents/README.md#physical-world-and-play) for agents and Monitor.

### Walking

`game.command` includes the current surroundings when a walk starts, on the first
ordinary command reply after arrival, and on every `status`. Walking is asynchronous.
Viewer polls can advance a walk, but only a player command returns the observation.
`status` renders a fresh scene while retaining the original arrival outcome.
It does not repeat the action. `stop`, `enter`, `exit`, `wake`, `get`, `sit`, `stand`,
`teach`, `attend`, `leave_activity` and `listen` also include the current scene.
Multiplayer observations include other residents in the room and everyone within
earshot. The standalone `look` command remains available.

`move <building name>` walks to the entrance and stays outside, including at buildings without open rooms. Use `enter` to go inside.

`move <surface name or type>` walks onto an outdoor area. For example, `move 灯光球场` selects a named court and `move 篮球场` tries basketball courts in order of distance to their boundaries. The route avoids blocked destinations and holes in the target. If already on the surface, the command returns `arrived`. Use `exit` first in a virtual room.

`move x y z` plans a route and returns `walking` when the player sets off. It returns `arrived` if the player is already there. The map's top-level `walk_speed` sets metres per real second and defaults to 1.75. A new `move` redirects the player from their current position. Use `stop` to halt or `status` to check for `arrived`. While walking, command responses and both state APIs include the current `position` and a `walk` object with `target`, `speed`, `remaining_distance` in metres and `remaining_seconds`.

The server samples elapsed time when processing commands and snapshots. Movement continues without a viewer. A blocked destination returns `denied` and leaves an existing walk intact. Observation, chat, inventory and online shopping remain available during a walk. Wait for the current walk to finish or stop it before starting another physical interaction.

`Player.move(target, world)` starts a timed walk. The `move` command and automatic approaches use this method. `Player.teleport(position, world)` immediately places a player at spawn or explicitly relocates them and cancels any active walk. It is only available to Python code.

`look` shows building entrances and lists the available `enter <building name> [room name]` commands for up to six rooms. Larger buildings show a `rooms <building name>` hint. This command also works while walking. Inside a building, `rooms` lists the current building's destinations. Choose the displayed name. Duplicate building and room names have numbered labels. Use the full room name, for example 301寝室. A single room can be selected by building name alone. Buildings without rooms only support an outdoor approach.

`enter`, `exit`, `get`, `sit`, `sleep` and custom item commands return `walking` when an approach is needed. On arrival the game rechecks the interaction and runs it once. Query `status` for the outcome. A successful redirect or `stop` cancels the pending action. Spatial rooms use the indoor entry point and outdoor doorway. Virtual rooms keep the player's position at the doorway while the avatar is hidden.

For in-store purchases the agent tool and Play automatically resume `buy` after the approach. A direct HTTP client receiving `checkout_walk_id` should wait for the indicated duration and repeat the same command with that ID and its budget. The game verifies the walk and register proximity before issuing a quote. Polling game state never initiates payment.

[Navigation](world/navigation.py) builds a shared visibility graph once at startup. A clear segment goes directly to the target. Otherwise A* searches visible corners of axis-aligned boxes. Building footprints have 0.35 m clearance. Spatial buildings use room walls with a gap near each entry point. Benches and supermarket fixtures use approximate bounds. The graph is two-dimensional, with height interpolated along each walk. It ignores moving residents and terrain. Call `world.build_navigation()` after changing static obstacles at runtime.

### Dormitories

[H40](../../../examples/H40_build_map_from_realworld/experiment.py) uses [Dormitory](world/map_objects/prefabs/dormitory/) to furnish all dormitory buildings. The [E99 customization script](../../../experiments/E99_virtual_world_with_agents/customize.py) assigns existing beds and personal items to residents. Edit `HOUSING` in the experiment’s `customize.py` to change assignments before offline generation.

```python
dorm = Dormitory(building)
dorm.generate_rooms(rooms_per_floor=[8, 12, 12, 12, 12, 12], beds_per_room=4)
dorm.add_room("大厅", floor=1)
dorm.assign("301", "Alice", bed=1)
```

Numbered virtual rooms use the floor followed by a two-digit index. The bed, desk, chair and wardrobe share the assigned resident's name in `owner`. A pickable item of type `personal` with a non-public owner checks the player's name on pickup. This is a simulation rule. Room entry remains open.

### Classrooms and activities

Use the [teaching building template](world/map_objects/prefabs/classroom/template.json)
to furnish an existing building before saving the map. The default is two virtual
classrooms per floor, six seats per room and a public podium. The floor count comes
from `building_profile.levels` and defaults to one.

```python
from emuvista.services.EmuVistaSim.world.map_objects import Classroom

Classroom(building).generate_rooms()
```

For a single room, use `Classroom(building).add_room("101", seats=6)` on an empty
building. For a custom layout, `generate_rooms(rooms_per_floor=[2, 1], seats=24)`
creates rooms 101, 102 and 201. [H40](../../../examples/H40_build_map_from_realworld/README.md#教学楼)
selects teaching buildings by name. Edit `CLASSROOMS` in the experiment's
`customize.py` to change the layout or teachers. The first standing player to use the public podium starts
the class. Pass `teacher="张老师"` to restrict it by player name, following the bed ownership
convention. This is a simulation rule. Classes start and end manually.

Use two players in the same multiplayer world. Each sends `enter 第五教学大楼 计算机网络教室`
and waits for arrival. A single-player preview can try the teacher commands.

| Player | Commands in order |
| --- | --- |
| Teacher | `teach 讲台` then `write 黑板 第一讲 TCP` |
| Student | `sit 座位01` then `attend` |
| Either | `status` shows the room, activity, board and attendee list. |
| Student | `leave_activity` stops attending and keeps the seat. Standing or changing seats also stops attendance. |
| Teacher | `leave_activity` ends class for everyone and clears the board. |

While participating, the internal command protocol, `/api/world` and `/api/agents` include an
`activity` object with a shared `id`, `kind` (`class`), `role` (`授课` or `听课`),
`leader` and a `participants` count including the teacher. The field is absent when idle.
Agent-facing game tools show names and activity details only. They omit identifiers
for places, objects, activities, speakers, orders and events. DSH hands physical
receipts to AgentSoul through the resident's private game-events directory and
removes them after saving the checkpoint. LangChain passes the receipt in memory.

[Activity](world/map_objects/session.py) models a stationary group with a leader.
For example, a custom action can call
`world.activities.start(Activity(room, player, "meeting", "主持", "参会"))`.
Use `in_room(room)` to find the activity, `join(player, activity)` to participate,
`current(player)` to check membership and `leave(player)` to stop. Each room and player
can have one active session. Moving, switching rooms, changing seats or sleeping ends
participation. The leader's departure ends the session for everyone. Sessions and board
text stay in memory and are excluded from saved maps.

## OpenStreetMap import

The [OSM importer](../../../map/osm/) reads local Overpass JSON with `out geom;`. The shared builder uses model enrichment by default, reading settings from `map/.env`. Pass `--offline` to skip enrichment and use only the Python standard library. Follow the [download guide](../../../map/regions/README.md) to export the [Zijingang query](../../../map/regions/zijingang/query.overpassql) to `map/regions/zijingang/raw.json`. From the repository root, run the [shared builder](../../../map/build_base_map.py) and load the resulting projected base.

```sh
python3 map/build_base_map.py --input map/regions/zijingang/raw.json --name 浙江大学紫金港校区
```

```python
from map.osm import MapBase

base = MapBase.load("map/regions/zijingang/base_map.json")
world = base.instantiate(output="/tmp/zijingang-map.json")
```

The first valid coordinate in the export sets the origin. The query controls the geographic extent. The importer keeps the full geometry of supported features, including those that extend beyond the query boundary. For a different area, adjust the query before exporting the original JSON with its `elements` array. See the [shared map guide](../../../map/README.md) for reusing one base across experiments.

### Road joins

OSM maps set `round_road_caps` to `true`. Each road covers the points within half its width of its finite centerline. Play uses round SVG caps and Unreal merges these areas before triangulation, keeping the original segments for queries. This option requires roads at Z = 0 and no separate `road_surfaces` array. Omitting it preserves flat ends and the existing static road models.

### Site boundaries

The optional `sites` list stores closed places such as campuses and clinics without a building tag. Each site uses the same world-space `footprint` and `holes` format as a ground polygon. Play draws a dashed outline and outdoor `look` reports the area in square metres excluding holes. Sites leave the terrain, building meshes and navigation unchanged. Point-only locations retain their existing handling.

### Ground surfaces

Maps can set `default_ground` and add an ordered `ground_surfaces` list. Both fields are optional. H40 uses `concrete` for unmarked ground. The OSM importer keeps complete polygons and skips indoor pitches and underground parking. Play draws the surfaces in list order beneath roads and buildings.

Outdoor `look` includes nearby ground polygons and their optional `description`. The default sight radius is 50 m. An explicit `player.look_radius` overrides it. Distances use the nearest point on each polygon at Z = 0, including the edges of holes. Overlapping surfaces are listed separately. For roads sharing a name, the text shows the segment count and the closest segment. Hearing remains at 10 m and physical interaction at 1.5 m.

```python
from emuvista.services.EmuVistaSim.world.map_objects import Surface

pond = Surface(
    id="pond", type="water", name="Campus pond",
    footprint=[[0, 0], [20, 0], [20, 12], [0, 12]],
    holes=[[[4, 4], [7, 4], [7, 7], [4, 7]]],
)
assert pond.contains((2, 2)) and not pond.contains((5, 5))
```

Each [Surface](world/map_objects/places/surface.py) uses absolute world XY coordinates in metres. The outer ring and each hole close automatically. Use `type` for the feature (e.g. `pitch`), `material` for an optional finish (e.g. `acrylic`) and `asset_path` for an optional UE material reference. For a pitch, set `sport` to an OSM value such as `basketball` to support sport-specific movement commands.

In the UE project, `JsonGroundSurfaces.cpp` triangulates the polygons with their holes. On the level's map generator, **Ground → Surface Materials** maps finish and feature names to materials. A valid `/Game/...` material path on a patch takes precedence. Include custom assets in the packaged build. H40 uses Premium Concrete for paving, GrassMat on lawns and WaterMaterials on flat water. **Woodland Tree** selects the instanced tree for `wood` areas. Tree locations are estimated from the woodland outline. Ground meshes and trees leave collision and pathfinding unchanged, including across water. Maps without ground settings retain the original floor.

For an existing H40 Docker deployment, stop it, then run `python3 experiment.py --base ../../map/regions/yuquan/base_map.json`, `docker compose -f output/docker-compose.yml build` and `python3 start.py` from H40 to include the new map model in the image.

## Map objects

Use the [public imports](world/map_objects/__init__.py) to define building and item templates directly in Python or load a prefab. Each placement produces a `Building` or `Item` with its own state.

```python
from emuvista.services.EmuVistaSim.world.map_objects import BuildingAsset, ItemAsset, Room, Supermarket

hall = BuildingAsset(name="社区活动中心", width=8, depth=6, count=1, rooms=(Room("main", "大厅"),))
market = Supermarket.load(min_count=1, max_count=2, layout="random")
benches = ItemAsset(id="bench", name="街边长椅", count=3, radius=1.2, seats=2)
```

| Module or directory | Responsibility | Examples |
| --- | --- | --- |
| [`places/`](world/map_objects/places/) | Indoor and outdoor spaces | `building.py`, `room.py`, `road.py`, `surface.py` |
| [`item.py`](world/map_objects/item.py) | Shared item model, loading and interaction hooks | `Item` |
| [`prefabs/items/`](world/map_objects/prefabs/items/) | Reusable items for different locations | `chair.py`, `bed.py`, `food.py`, `cash_register.py` |
| [`players/`](world/map_objects/players/) | Player state, movement, commands and observations | `player.py`, `state.py`, `commands.py`, `look.py` |
| [`session.py`](world/map_objects/session.py) | Shared session membership and lifecycle | `Activity`, `ActivityManager` |
| [`assets.py`](world/map_objects/assets.py) | Placement templates and JSON input validation | `BuildingAsset`, `ItemAsset`, `read_object` |
| [`prefabs/`](world/map_objects/prefabs/) | Presets with layouts, fixtures and place-specific rules | [`classroom/`](world/map_objects/prefabs/classroom/), [`supermarket/`](world/map_objects/prefabs/supermarket/) |
| [`generation/`](world/map_objects/generation/) | Seeded road layout and placement algorithms | `roads.py`, `buildings.py`, `items.py` |

For example, [the classroom prefab](world/map_objects/prefabs/classroom/classroom.py) places furniture,
[the podium](world/map_objects/prefabs/classroom/podium.py) binds `teach`, and
[ClassSession](world/map_objects/prefabs/classroom/session.py) handles participation and board text.
Common [identifiers](world/map_objects/identifiers.py) and [transforms](world/map_objects/transform.py)
live at the package root. External scripts should import from `world.map_objects` directly.

The [room module](world/map_objects/places/room.py) defines both `Room` and its subclass `SpatialRoom`. The map loader recognizes a spatial room by `kind="spatial"` and a cash register by `type="checkout"` or a local ID such as `checkout` or `checkout_2`. The explicit type takes precedence. In Python, use `CashRegister("counter", "收银台", Transform((3, 2, 0)))` to create a register with a custom ID. The object supports inspection and custom actions even when Payment is disabled.

### Object IDs and movement

Use `Room(name="阅览室", items=[Item(name="书"), Item(name="书")])` to let the map assign IDs. Room IDs are unique within their building, and item IDs are unique across the map, including the initial inventory. With no other books, the two IDs are `书` and `书_2`. Allocation is deterministic for a given input and ordering. Explicit IDs take priority. Duplicate ordinary item IDs receive suffixes. Repeated explicit room IDs and duplicate preset fixture IDs in a spatial room raise an error.

After placement, use `destination.add_item(source.remove_item(item.id))` to transfer the same instance. Its ID stays reserved while it is carried or detached. Saving a map stores the assigned IDs. Generating a new map with a different order can change the numbering.

A preset fixture's `code` selects the UE component within its room. The register resolves product names to store-local codes. The game accepts displayed names only. Use `buy 全麦面包` in a store. If several registers in the room sell products with the same name, use the numbered names shown in `status`. Residents can also order online using Shop. Each purchased unit receives a fresh ID based on its Shop order or payment transfer.

### Adding a building

For an ordinary building, define the rooms and furnishings in the experiment.

```python
from emuvista.services.EmuVistaSim.world.map_objects import BuildingAsset, Item, Room

clinic = BuildingAsset(
    name="社区诊所", width=8, depth=6, count=1,
    rooms=(Room(name="候诊室", items=[Item(name="候诊椅")]),),
)
```

Each placement has independent rooms and items. Coordinates in a template are local to the building. The room's `placed()` method transforms spatial coordinates into world coordinates. The map assigns unique item IDs when it collects the placed rooms.

`WorldMap.save(path)` writes a self-contained, indented JSON file. The
[storage codec](world/map_format.py) omits default fields, groups contiguous OSM road
segments into polylines, and stores repeated room fixtures and descriptions once.
`WorldMap.load(path)` and `WorldMap.from_dict(data)` restore individual segments
and independently owned fixtures before binding IDs. Saved layouts are independent
of subsequent prefab edits. Play and UE continue to receive expanded scene objects.

The loader accepts existing expanded files. Use `world.save(path, expanded=True)`
when exporting to an older reader. Recompile and rebuild old Sim images before
mounting a new-format map. See [map formats](../../../map/README.md#文件格式和兼容性).

Each [map object](world/map_objects/) parses its own fields with `from_dict()`. Both building templates and saved buildings use `Room.from_dict()` for interiors. `Item.from_dict()` and `ItemAsset.create()` share `Item.create()` to select the item subclass.

[`WorldMap.generate()`](world/world_map.py) coordinates the three generation steps. The individual entry points remain `Road.generate_roads()`, `Building.generate_buildings()` and `Item.generate_items()`. Experiment-specific owners, prices and product lists stay in the experiment.

### Hospitals, restaurants and canteens

[Hospital](world/map_objects/prefabs/hospital/), [Restaurant](world/map_objects/prefabs/restaurant/)
and [Canteen](world/map_objects/prefabs/canteen/) each read their own `template.json`.
Use `generate_rooms()` to furnish a placed building. This keeps its footprint, entrance and existing
rooms. Conflicting room IDs raise an error.

```python
from emuvista.services.EmuVistaSim.world.map_objects import Building, BuildingAsset, Canteen, Hospital, Restaurant

hall = Building(id="hall", name="一食堂")
Canteen(hall).generate_rooms(tables=8, seats=6)
ward = Building(id="ward", name="留观楼")
Hospital(ward).generate_rooms(wing="observation")

# For a generated street, load a fresh BuildingAsset before placement.
restaurant = Restaurant.load(tables=4, seats=4, count=1)
clinic = BuildingAsset.load("hospital", wing="outpatient", count=1)
```

`BuildingAsset.load()` accepts `hospital`, `restaurant` and `canteen`. The hospital asset represents
one wing, selected by `outpatient` (default), `diagnostics` or `observation`. Use the
[shared map scenario](../../../map/README.md#加载和定制) to place all three inside a mapped site.
Dining settings affect the main hall. The private room has its own seating in the restaurant template.
Chairs and beds support their normal actions. Medical services and restaurant purchases are outside these templates.

The [canteen template](world/map_objects/prefabs/canteen/template.json) stocks the serving area's checkout
with food only. `Canteen(building).generate_rooms(products=menu, owner="一食堂店主")` optionally replaces the
default menu. Use the same price, stock and satiety fields as supermarket foods. Each Yuquan canteen
receives a Shop account and a Payment wallet at compilation. Start with fresh state when upgrading
older deployments. Use `enter 一食堂 取餐区`, check `status` on arrival, then `buy 番茄鸡蛋面`.
The buyer can carry the meal into the dining area and use `eat 番茄鸡蛋面` to consume it.
See the [canteen guide](../../../map/README.md#食堂供餐) for prices and per-building overrides.

### Stocking a supermarket

Load the preset, generate the map, then use [Supermarket](world/map_objects/prefabs/supermarket/supermarket.py) to stock a particular store. The [template](world/map_objects/prefabs/supermarket/template.json) supplies the UE blueprint, room bounds, register and display positions.

`Supermarket.load()` returns a fresh `BuildingAsset`. The [layout](world/map_objects/prefabs/supermarket/layout.py) defaults to `random`. Use `layout="standard"` to keep the template coordinates or `layout="compact"` for one fridge and one stocked shelf. Existing calls to `BuildingAsset.load("supermarket", ...)` use the same preset.

```python
from emuvista.services.EmuVistaSim.world.map_objects import Supermarket
from emuvista.services.EmuVistaSim.world.world_map import WorldMap

template = Supermarket.load(count=1, layout="random")
world = WorldMap.generate("街区", [template], seed=42)
market = Supermarket(world.building("pepperlane_market"), owner="Alice")
market.add_product("pear", "梨", type="food", price=1.50, stock=20, satiety_hours=1)
market.add_product("milk", "鲜牛奶", display="fridge_1", price=2.50, type="food", satiety_hours=1)
```

The register holds a catalog keyed by store-local codes. Omit the code to derive it from the name. Each entry contains the name, price in cents, optional stock and delivery details. A display is optional and supplies descriptive text. Catalog entries have no map position or item ID. Use `look` or `inspect 收银台` to see prices and stock.

Only confirmed delivery creates a separate inventory item for each unit. Use `type="food"` to deliver a `Food` instance. After `buy 梨`, run `inventory` and then `eat 梨` to consume one. Use `eat 梨2` to select a specific unit when that label appears. Eating consumes one carried item and leaves store inventory unchanged. Each delivered portion keeps its own positive `satiety_hours` (default 2 for older maps). A successful `eat` returns a `physical_event` with a unique `event_id`, `type="eat"` and `satiety_hours`. [AgentSoul](../../agentsoul/README.md) subtracts that many simulated hours from the hunger curve, down to zero.

### Customizing instances in Python

Each call to `load()` returns a separate, editable template. Use `count=1` and distinct ID prefixes when an experiment needs two specific shops. Generated IDs still receive unique suffixes when prefixes coincide.

```python
from emuvista.services.EmuVistaSim.world.map_objects import Item, Room, Supermarket, Transform
from emuvista.services.EmuVistaSim.world.world_map import WorldMap

alice = Supermarket.load(count=1, id_prefix="alice_market")
alice.name = "Alice 的社区超市"
alice.owner = "Alice"
alice.description = "开了十年的老店。"
alice.add_room(Room("warehouse", "仓库"))
floor = alice.get_room("sales_floor")
floor.add_item(Item("safe", "保险柜", Transform((3, 2, 0))))
shelf = floor.get_item("produce")
shelf.add_item(id="apple", name="红苹果", count=20, price=1.25)
shelf.add_item(id="banana", name="香蕉", count=10, price=2.50)

bob = Supermarket.load(count=1, id_prefix="bob_market", owner="Bob")
bob.description = "今天刚开业的生鲜店。"
world = WorldMap.generate("街区", [alice, bob], seed=42)
```

Both templates and placed buildings support `get_room`, `add_room`, and `remove_room`. Rooms accept local item IDs in `get_item` and `remove_item`. Use `floor.get_items(type="shelf", owner="Alice")` to filter by type and owner. An explicit item `type` takes precedence over the local ID stem, such as `shelf` for `shelf_1`. A building owner supplies the default for its rooms and furnishings during generation. Use `shop.set_owner("Alice")` to transfer everything inside an existing shop.

For per-instance randomization pass a callable as `layout`. The function receives independent rooms in local coordinates and the seeded interior RNG. Return the rooms to place. For example, the following function can be passed as `Supermarket.load(owner="Alice", count=2, layout=stock_shelves)`.

```python
def stock_shelves(rooms, rng):
    floor = next(room for room in rooms if room.id == "sales_floor")
    register = floor.get_item("checkout")
    products = [("apple", "红苹果"), ("banana", "香蕉"), ("milk", "鲜牛奶"), ("loaf", "全麦面包"), ("water", "瓶装水")]
    for code, name in rng.sample(products, k=3):
        register.add_product(code, name, stock=rng.randint(5, 30), price=rng.randint(100, 500) / 100)
    return rooms
```

This callable replaces the preset layout. Each placement has its own register and product catalog. Prices use USD with up to two decimal places. Set `stock` on `add_product` to limit the units for sale, or omit it for unlimited supply. With Payment alone, a pending purchase reserves a unit. Retrying it checks the existing transfer UUID first. With direct transfers, stock and reservations live in the game session. Shop manages its own stock and reservations when connected.

### Building inspection

Use `inspect 建筑名` to read the building description, owner when applicable, entrance, distance and entry options. Outdoors, choose a building shown by `look`, including buildings with no open rooms. Indoors, you can inspect the building you are in. Inspection leaves any current walk in progress. Visible and carried items take precedence over buildings with the same name. For duplicate buildings, choose one of the numbered commands shown with its distance.

### Item commands

Use the names shown by `look` and `inventory`, for example `inspect 篮球`, `get 篮球` and `sit 1号椅子`. Names can contain spaces. Duplicate names in the current view and bag get numbered labels such as `书1` and `书2`. Use the current labels after a change. Automatic approaches remember the chosen instance and recheck it on arrival. Commands resolve displayed names only. The server keeps object identifiers for queued actions and storage.

A [`Chair`](world/map_objects/prefabs/items/chair.py) supplies the `sit` action. Use `Chair(name="椅子")` for a single seat or `Chair(name="长椅", type="bench", seats=4)` for a bench. The loader also recognizes older furniture with a positive `seats` count. The action checks capacity before walking and again on arrival. The world tracks occupants for the current session. The player can use `stand` without naming the chair.

For residents registered with `agentsoul: true`, the game client includes
`sleep_check` in a `sleep` request. It carries AgentSoul's `allowed` decision and
the most recent `wake_id`. The game rejects a missing or stale decision before
the resident can occupy a bed. Human Play clients need no AgentSoul state.

A [Bed](world/map_objects/prefabs/items/bed.py) supplies `sleep`. Use `Bed(name="1号床", owner="Alice")` or set `type="bed"` in map data. Each bed sleeps one person. An assigned bed checks its owner, and anyone can use an unoccupied public bed. Use `sleep 1号床`, check `status` if approaching, and use `wake` to release the bed. The server reports `sleeping_on` while asleep and blocks most actions until the player wakes. In virtual rooms residents use beds immediately. Successful `sleep` and `wake` commands return a `physical_event` that switches [AgentSoul](../../agentsoul/cognition/cognition.py) between sleep recovery and waking fatigue. An arrival result returned by `status` keeps its original event ID. DSH also applies completed game receipts delivered through background job notices, even while the resident is idle.

Use `@item.action("open")` to register a command on a particular object. A callback receives the player, the actual target instance and the world. It returns an `ActionResult` or a string. Commands appear in `look` and `inspect` and use the same approach and proximity checks as other physical interactions.

Handlers are Python code and stay out of map JSON. To bind them after loading a map, put `setup(world)` in a trusted Python file. The loader provides `ActionResult` in that file's globals. This example adds a session-only open state to Alice’s safe.

```python
def setup(world):
    safe = world.building("alice_market").get_room("sales_floor").get_item("safe")

    @safe.action("open")
    def open_safe(player, item, world):
        if player.name != item.owner:
            return ActionResult("denied", "这只保险柜只对店主开放。")
        item.is_open = True
        return ActionResult("completed", "保险柜已打开。")
```

Install the file with `server.setActions(path)` or pass `--actions PATH` to the built-in server. Keep callbacks short because they run under the world lock.
