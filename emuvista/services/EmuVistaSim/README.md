# EmuVistaSim

EmuVistaSim runs a multiplayer Python world, with optional SEED deployment and Unreal Engine integration.

- [`world/`](world/) contains the map, players, interactions, chat and HTTP server. Run `python3 world/server.py --map MAP.json --agents ROSTER.json` from this directory with Python 3.10 or later. The base world uses only the standard library. A minimal local roster is `[{"id":"alice","name":"Alice","address":"127.0.0.1"}]`.
- [`plugins/play/`](plugins/play/) serves the shared browser client used by [H40](../../../examples/H40_build_map_from_realworld/), [E40](../../../experiments/E40_emuvistasim/) and [E41](../../../experiments/E41_yuquan/). Omit `--agents` when starting a world with only browser players.
- [`tools/game/handlers.py`](tools/game/handlers.py) uses the resident’s Shop or Payment tools to buy merchandise.
- [`EmuVistaSimService.py`](EmuVistaSimService.py) declares the SEED layer dependencies and creates an `EmuVistaSimServer` for each virtual node.
- [`EmuVistaSimServer.py`](EmuVistaSimServer.py) configures the node, installs the Python world, and sets the startup command for [`world/server.py`](world/server.py). [`tools/game/`](tools/game/) exposes the resident command API to agents.

## Running an experiment

H40, E40 and E41 share the [Play launcher](plugins/play/launcher.py) and [deployment helpers](plugins/play/deployment.py). From the experiment directory, run `python3 experiment.py` to compile the deployment, `docker compose -f output/docker-compose.yml build` to prepare its images, then `python3 start.py` to start the network. Stop it with `python3 start.py --stop`. For a custom `--output`, point Compose at the generated `docker-compose.yml` in that directory. Use BuildKit and Compose with support for `additional_contexts`. Prepare the application images listed in the [E40](../../../experiments/E40_emuvistasim/README.md) or [E41](../../../experiments/E41_yuquan/README.md) instructions before building the nodes. After recompiling, rebuild the images. For a restart, run only `python3 start.py`. Use `python3 start.py play` for a local preview and `python3 start.py play --stop` to stop that preview. Previews are identified by `--port`. Either mode accepts `--foreground` for interactive use with Ctrl+C.

The launcher reserves the requested loopback port before starting containers with `--no-build --pull never`. E40 and E41 start their residents after the required services are ready. Running either experiment online can incur model charges. The local preview uses only the Python standard library.

## Play and Unreal Engine

Play serves the browser, the E40 resident dashboard and the UE viewer on `127.0.0.1:8088`. E41 and [E99](../../../experiments/E99_virtual_world_with_agents/README.md#physical-world-and-play) use an independent Monitor on `127.0.0.1:8090`. The editor and packaged game fetch `/api/map` on scene entry and retry until the server responds with a valid map. They never read a local map. Restart the scene to load a different map. For a custom Play port, pass the same port to UE with `-PlayPort` (for example, `-PlayPort=18088`).

| Play route | Data |
| --- | --- |
| `/api/map` | Static geometry captured when Sim or the local preview loaded the map. |
| `/api/agents` | Live avatar positions, appearance, walking paths and active speech bubbles for local previews and E40/E41/E99. |
| `/api/world` | World name, positions in simulation coordinates, inventories and the SVG map. |
| `/api/state` | E40 dashboard data for the page and UE Tab panel. H40, E41 and E99 supply player names with empty call lists. |

These GET requests do not join a player. Opening the online browser page joins one through `/live`. The browser, UE and Sim HTTP calls share one host port. Host Play uses the private `sim/api.sock` Unix socket in the deployment directory to reach the same request handler as the container's TCP port 8088. No Sim TCP ports are published by Docker in H40, E40, E41 or E99. Keep the deployment on a Linux filesystem that supports Unix sockets.

External players can POST JSON to `/join` and `/command` through online Play. Generate a private UUIDv4 and send it as `Authorization: Bearer <uuid>` on both requests. Join with `{"name":"Visitor"}`, then send commands such as `{"command":"look"}`. Each key identifies a separate player. The browser form uses its own identity. Shop callbacks remain internal.

H40 stores east, north and up in metres in `map.json`. Browser coordinates, `/live` and `move` use those same axes. For Unreal's left-handed world, Play in H40, E41 and E99 converts both `/api/map` and `/api/agents` to east, south and up in metres. For a north-up overhead view, use pitch −90° and yaw −90°. E40 keeps its native UE axes.

After the map loads, the UE map generator requests `/api/agents` directly, with one request in flight and a 0.2 s delay after each successful response. The editor and packaged game display named avatars for outdoor players and spatial rooms. Virtual rooms hide their occupants. Changing the session replaces the previous avatars. Failed requests retry after one second and stale avatars are cleared after five seconds without a valid snapshot. The fixed `-E20WalkPreview` demonstration skips live synchronization.

The default camera frames the initial group once if the viewer has not moved. Press **F** to move the camera to the next visible resident. **Tab** opens the monitor. Changing the map requires re-entering the scene.

During a walk, `/api/agents` includes `walk.id` and `walk.path`. The path starts at the current foot position and lists the remaining turns and destination in metres. The simulation controls the route, speed and arrival.

With Play on the default port, double-click the packaged UE executable to see speech bubbles. E40, E41 and E99 enable speech during deployment. Host Play automatically reads `speech.key` from the selected output directory and uses it over the private Sim socket. Local clients of Play can read active speech without a key. Direct requests to Sim inside the emulated network still need the read-only bearer key for speech.

In a local preview, type `say Hello` in Play to test a bubble without running agents. UE shows the latest utterance for up to six seconds when the camera is within ten metres and has a clear line of sight to the speaker.

## SEED deployment

- Import `EmuVistaSim` from `emuvista.services.EmuVistaSim`. Call `install(vnode)` and bind the vnode to an emulator host.
- On the returned server, `setMap(path)` copies the map into the image by default. E40, E41 and E99 use `setMap(path, mount=True)` to bind-mount the host file read-only at `/opt/world/map.json`. Keep the source file outside the compilation output. The game loads it at startup, so restart the game container after editing the file. Use `setWorldDirectory(path)` to mount a custom implementation read-only.
- `setResidents(roster)` registers resident IDs, names and network addresses. `setHostname(address)` configures the game URL exported by `agents.addToolsFrom(server)`.
- Resident nodes use port 8088 for state and commands. Use `enablePlay()` for host Play and create a private `sim/` directory (mode 0700) under the compiled output. For a standalone deployment without Play, `enableHostAccess(port)` publishes the Sim API directly on loopback (default 8088).
- Call `connectPayment(payment, wallets)` before `agents.addToolsFrom(game)`. Map resident IDs to public Payment account IDs in `wallets`. Install the Payment tools with `agents.addToolsFrom(payment)` and allow `payment.balance`, `payment.transfer` and `payment.receipt`.
- Set the cash register owner to the merchant’s name. Add products to its catalog with `register.add_product("bread", "面包", price=3, type="food")`. Direct wallet transfers support up to USD 100 per unit. In spatial rooms, `buy <code>` moves the buyer within 1.5 m of the register in Python. Virtual rooms only require the buyer to be in the room.
- With Payment alone, the register supplies the seller, price and transfer UUID. The agent tool checks the committed receipt against the UUID, payer, payee, amount and currency before calling `/purchase/confirm`. The game trusts the deployed tool with a shared confirmation token and delivers once per pending transfer. This flow is for trusted simulation nodes. The game has no independent access to the wallet ledger.
- For one supermarket with online and in-store checkout, call `game.connectShop(shop, building_id, delivery_key)` after `connectPayment`. [E40](../../../experiments/E40_emuvistasim/experiment.py) installs the corresponding [Shop loader](plugins/shop.php) and exports listings with `Supermarket.shop_store(building)`. Allow `shop.catalog`, `shop.order`, `shop.pay`, `shop.orders`, `payment.balance` and `payment.banks`. Use `game.command` with `buy <code>` at the register. For online purchases, agents use `shop.catalog`, pass numeric product IDs and a unique request ID to `shop.order`, then call `shop.pay` with the order ID. Shop verifies payment and sends a keyed request to `/shop/deliver`. Only the game and Shop receive the delivery key.

Use `game.command` with `say <message>` to speak a single line of up to 120 characters. Only listeners within 10 m at that instant can hear it. Both players must be outdoors or in the same room. New speech is delivered in the next ordinary command’s `heard` array. `listen` returns the last ten messages received by this player and `look` lists who can currently hear them.

The [E40_emuvistasim experiment](../../../experiments/E40_emuvistasim/README.md) includes the topology, sample map, generator, browser preview and monitor.

### Walking

`move <building name>` walks to the entrance and stays outside, including at buildings without open rooms. Use `enter` to go inside.

`move x y z` plans a route and returns `walking` when the player sets off. It returns `arrived` if the player is already there. The map's top-level `walk_speed` sets metres per real second and defaults to 1.75. A new `move` redirects the player from their current position. Use `stop` to halt or `status` to check for `arrived`. While walking, command responses and both state APIs include the current `position` and a `walk` object with `target`, `speed`, `remaining_distance` in metres and `remaining_seconds`.

The server samples elapsed time when processing commands and snapshots. Movement continues without a viewer. A blocked destination returns `denied` and leaves an existing walk intact. Observation, chat, inventory and online shopping remain available during a walk. Wait for the current walk to finish or stop it before starting another physical interaction.

`Player.move(target, world)` starts a timed walk. The `move` command and automatic approaches use this method. `Player.teleport(position, world)` immediately places a player at spawn or explicitly relocates them and cancels any active walk. It is only available to Python code.

`look` shows building entrances and lists the available `enter <building name> [room name]` commands for up to six rooms. Larger buildings show a `rooms <building name>` hint. This command also works while walking. Inside a building, `rooms` lists the current building's destinations. Buildings need a unique name on the map and rooms need a unique name within their building for selection by name. IDs remain valid and disambiguate duplicate names. A single room can be selected by building name alone. Buildings without rooms only support an outdoor approach.

`enter`, `exit`, `get`, `sit` and custom item commands return `walking` when an approach is needed. On arrival the game rechecks the interaction and runs it once. Query `status` for the outcome. A successful redirect or `stop` cancels the pending action. Spatial rooms use the indoor entry point and outdoor doorway. Virtual rooms keep the player's position at the doorway while the avatar is hidden.

For in-store purchases the agent tool and Play automatically resume `buy` after the approach. A direct HTTP client receiving `checkout_walk_id` should wait for the indicated duration and repeat the same command with that ID and its budget. The game verifies the walk and register proximity before issuing a quote. Polling game state never initiates payment.

[Navigation](world/navigation.py) builds a shared visibility graph once at startup. A clear segment goes directly to the target. Otherwise A* searches visible corners of axis-aligned boxes. Building footprints have 0.35 m clearance. Spatial buildings use room walls with a gap near each entry point. Benches and supermarket fixtures use approximate bounds. The graph is two-dimensional, with height interpolated along each walk. It ignores moving residents and terrain. Call `world.build_navigation()` after changing static obstacles at runtime.

### Dormitories

[H40](../../../examples/H40_build_map_from_realworld/build_map.py) uses [Dormitory](world/map_objects/prefabs/dormitory/) to furnish all dormitory buildings. The [H40 customization example](../../../examples/H40_build_map_from_realworld/customize.example.py) assigns existing beds and personal items to residents. Customization runs offline using the built-in housing plan or a local JSON file supplied with `--annotations`.

```python
dorm = Dormitory(building)
dorm.generate_rooms(rooms_per_floor=[8, 12, 12, 12, 12, 12], beds_per_room=4)
dorm.add_room("大厅", floor=1)
dorm.assign("301", "Alice", bed=1)
```

Numbered virtual rooms use the floor followed by a two-digit index. The bed, desk, chair and wardrobe share the assigned resident's name in `owner`. A pickable item of type `personal` with a non-public owner checks the player's name on pickup. This is a simulation rule. Room entry remains open.

## OpenStreetMap import

The [OSM plugin](plugins/osm/) converts Overpass JSON with `out geom;` into a `WorldMap`. It uses the Python standard library and runs before deployment. First follow [H40](../../../examples/H40_build_map_from_realworld/) to export the [Zijingang query](../../../examples/H40_build_map_from_realworld/data/zijingang.overpassql) as raw OSM JSON. Then run the following from the repository root.

```python
from emuvista.services.EmuVistaSim.plugins import osm

world = osm.load_map(
    center=(30.306, 120.08075), radius=700, name="浙江大学紫金港校区",
    source="examples/H40_build_map_from_realworld/data/zijingang.json",
)
world.save("/tmp/zijingang-map.json")
```

The importer requires a local `source` file. The center is a WGS84 latitude and longitude pair. The radius is in metres. The importer projects the neighborhood onto a local east/north plane, groups places by building, marks named gates as passable fixed items and selects an outdoor spawn. See [H40](../../../examples/H40_build_map_from_realworld/README.md) for conversion limits and OpenStreetMap attribution.

Researchers supply their own data. The [example Overpass QL query](../../../examples/H40_build_map_from_realworld/data/zijingang.overpassql) shows the feature filters used for H40. Replace every `(around:700,30.306,120.08075)` with your radius in metres, latitude and longitude. Keep `[out:json]` and `out geom;` to include geometry. Save the raw JSON with its `elements` array and pass the file path as `source`. The importer runs offline and does not read the query file.

### Road joins

OSM maps set `round_road_caps` to `true`. Each road covers the points within half its width of its finite centerline. Play uses round SVG caps and Unreal merges these areas before triangulation, keeping the original segments for queries. This option requires roads at Z = 0 and no separate `road_surfaces` array. Omitting it preserves flat ends and the existing static road models.

### Site boundaries

The optional `sites` list stores closed places such as campuses and clinics without a building tag. Each site uses the same world-space `footprint` and `holes` format as a ground polygon. Play draws a dashed outline and outdoor `look` reports the area in square metres excluding holes. Sites leave the terrain, building meshes and navigation unchanged. Point-only locations retain their existing handling.

### Ground surfaces

Maps can set `default_ground` and add an ordered `ground_surfaces` list. Both fields are optional. H40 uses `concrete` for unmarked ground. The OSM importer keeps complete polygons whose bounding box centers are within the query radius. It skips indoor pitches and underground parking. Play draws the surfaces in list order beneath roads and buildings.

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

Each [Surface](world/map_objects/models/surface.py) uses absolute world XY coordinates in metres. The outer ring and each hole close automatically. Use `type` for the feature (e.g. `pitch`), `material` for an optional finish (e.g. `acrylic`) and `asset_path` for an optional UE material reference. The map API preserves all three fields.

In the UE project, `JsonGroundSurfaces.cpp` triangulates the polygons with their holes. On the level's map generator, **Ground → Surface Materials** maps finish and feature names to materials. A valid `/Game/...` material path on a patch takes precedence. Include custom assets in the packaged build. H40 uses Premium Concrete for paving, GrassMat on lawns and WaterMaterials on flat water. **Woodland Tree** selects the instanced tree for `wood` areas. Tree locations are estimated from the woodland outline. Ground meshes and trees leave collision and pathfinding unchanged, including across water. Maps without ground settings retain the original floor.

For an existing H40 Docker deployment, stop it, then run `python3 experiment.py --map map.json`, `docker compose -f output/docker-compose.yml build` and `python3 start.py` from H40 to include the new map model in the image.

## Map objects

Use the [public imports](world/map_objects/__init__.py) to define buildings directly in Python, load a prefab or select items by catalog ID. Each placement produces a `Building` or `Item` with its own state.

```python
from emuvista.services.EmuVistaSim.world.map_objects import BuildingAsset, ItemAsset, Room, Supermarket

hall = BuildingAsset(name="社区活动中心", width=8, depth=6, count=1, rooms=(Room("main", "大厅"),))
market = Supermarket.load(min_count=1, max_count=2, layout="random")
benches = ItemAsset.load("bench", count=3)
```

| Directory | Responsibility | Examples |
| --- | --- | --- |
| [`models/`](world/map_objects/models/) | Objects in the running world, their state and interactions | `building.py`, `room.py`, `item.py`, `player.py` |
| [`models/items/`](world/map_objects/models/items/) | Subclasses of `Item` | [`CashRegister`](world/map_objects/models/items/cash_register.py), [`Food`](world/map_objects/models/items/food.py) |
| [`assets/`](world/map_objects/assets/) | Reusable asset definitions and catalog loading | `building_asset.py`, `item_asset.py` |
| [`assets/catalog/`](world/map_objects/assets/catalog/) | Item templates grouped by category | `items/furniture.json`, `items/groceries.json` |
| [`prefabs/`](world/map_objects/prefabs/) | Complete presets with fixtures, layouts and configuration methods | [`supermarket/`](world/map_objects/prefabs/supermarket/) |
| [`generation/`](world/map_objects/generation/) | Seeded road layout and placement algorithms | `roads.py`, `buildings.py`, `items.py` |

The [room module](world/map_objects/models/room.py) defines both `Room` and its subclass `SpatialRoom`. The map loader recognizes a spatial room by `kind="spatial"` and a cash register by `type="checkout"` or a local ID such as `checkout` or `checkout_2`. The explicit type takes precedence. In Python, use `CashRegister("counter", "收银台", Transform((3, 2, 0)))` to create a register with a custom ID. The object supports inspection and custom actions even when Payment is disabled.

### Object IDs and movement

Use `Room(name="阅览室", items=[Item(name="书"), Item(name="书")])` to let the map assign IDs. Room IDs are unique within their building, and item IDs are unique across the map, including the initial inventory. With no other books, the two IDs are `书` and `书_2`. Allocation is deterministic for a given input and ordering. Explicit IDs take priority. Duplicate ordinary item IDs receive suffixes. Repeated explicit room IDs and duplicate preset fixture IDs in a spatial room raise an error.

After placement, use `destination.add_item(source.remove_item(item.id))` to transfer the same instance. Its ID stays reserved while it is carried or detached. Saving a map stores the assigned IDs. Generating a new map with a different order can change the numbering.

A preset fixture's `code` selects the UE component within its room. The register resolves product names to store-local codes. Legacy commands using codes still work. Both are independent of the map-wide item ID. Two stores can each offer `buy apple`. Each purchased unit receives a fresh ID based on its Shop order or payment transfer.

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

`WorldMap.load(path)` reads JSON and passes the result to `WorldMap.from_dict(data)`. Each [map model](world/map_objects/models/) parses its own fields with `from_dict()`. Both building templates and saved buildings use `Room.from_dict()` for interiors. `Item.from_dict()` and `ItemAsset.create()` share `Item.create()` to select the item subclass.

[`WorldMap.generate()`](world/world_map.py) coordinates the three generation steps. The individual entry points remain `Road.generate_roads()`, `Building.generate_buildings()` and `Item.generate_items()`. Experiment-specific owners, prices and product lists stay in the experiment.

### Stocking a supermarket

Load the preset, generate the map, then use [Supermarket](world/map_objects/prefabs/supermarket/supermarket.py) to stock a particular store. The [template](world/map_objects/prefabs/supermarket/template.json) supplies the UE blueprint, room bounds, register and display positions.

`Supermarket.load()` returns a fresh `BuildingAsset`. The [layout](world/map_objects/prefabs/supermarket/layout.py) defaults to `random`. Use `layout="standard"` to keep the template coordinates or `layout="compact"` for one fridge and one stocked shelf. Existing calls to `BuildingAsset.load("supermarket", ...)` use the same preset.

```python
from emuvista.services.EmuVistaSim.world.map_objects import Supermarket
from emuvista.services.EmuVistaSim.world.world_map import WorldMap

template = Supermarket.load(count=1, layout="random")
world = WorldMap.generate("街区", [template], seed=42)
market = Supermarket(world.building("pepperlane_market"), owner="Alice")
market.add_product("pear", "梨", type="food", price=1.50, stock=20)
market.add_product("milk", "鲜牛奶", display="fridge_1", price=2.50)
```

The register holds a catalog keyed by store-local codes. Omit the code to derive it from the name. Each entry contains the name, price in cents, optional stock and delivery details. A display is optional and supplies descriptive text. Catalog entries have no map position or item ID. Use `look` or `inspect 收银台` to see prices and stock.

Only confirmed delivery creates a separate inventory item for each unit. Use `type="food"` to deliver a `Food` instance. After `buy 梨`, run `inventory` and then `eat 梨` to consume one. Use `eat 梨2` to select a specific unit when that label appears. Eating leaves the store inventory unchanged and has no satiety effect.

### Customizing instances in Python

Each call to `load()` returns a separate, editable template. Use `count=1` and distinct ID prefixes when an experiment needs two specific shops. Generated IDs still receive unique suffixes when prefixes coincide.

```python
from emuvista.services.EmuVistaSim.world.map_objects import Item, ItemAsset, Room, Supermarket, Transform
from emuvista.services.EmuVistaSim.world.world_map import WorldMap

alice = Supermarket.load(count=1, id_prefix="alice_market")
alice.name = "Alice 的社区超市"
alice.owner = "Alice"
alice.description = "开了十年的老店。"
alice.add_room(Room("warehouse", "仓库"))
floor = alice.get_room("sales_floor")
floor.add_item(Item("safe", "保险柜", Transform((3, 2, 0))))
shelf = floor.get_item("produce")
shelf.add_item(ItemAsset.load("apple"), count=20, price=1.25)
shelf.add_item(ItemAsset.load("banana"), count=10, price=2.50)

bob = Supermarket.load(count=1, id_prefix="bob_market", owner="Bob")
bob.description = "今天刚开业的生鲜店。"
world = WorldMap.generate("街区", [alice, bob], seed=42)
```

Both templates and placed buildings support `get_room`, `add_room`, and `remove_room`. Rooms accept local item IDs in `get_item` and `remove_item`. Use `floor.get_items(type="shelf", owner="Alice")` to filter by type and owner. An explicit item `type` takes precedence over the local ID stem, such as `shelf` for `shelf_1`. A building owner supplies the default for its rooms and furnishings during generation. Use `shop.set_owner("Alice")` to transfer everything inside an existing shop.

For per-instance randomization pass a callable as `layout`. The function receives independent rooms in local coordinates and the seeded interior RNG. Return the rooms to place. For example, the following function can be passed as `Supermarket.load(owner="Alice", count=2, layout=stock_shelves)`.

```python
def stock_shelves(rooms, rng):
    floor = next(room for room in rooms if room.id == "sales_floor")
    for shelf in floor.get_items(type="shelf"):
        for code in rng.sample(["apple", "banana", "milk", "loaf", "water"], k=3):
            shelf.add_item(ItemAsset.load(code), count=rng.randint(5, 30), price=rng.randint(100, 500) / 100)
    return rooms
```

This callable replaces the preset layout. The display helper adds entries to the room’s register. Each placement has its own catalog. Prices use USD with up to two decimal places. Set `count` to limit the units for sale, or omit it for unlimited supply. With Payment alone, a pending purchase reserves a unit. Retrying it checks the existing transfer UUID first. With direct transfers, stock and reservations live in the game session. Shop manages its own stock and reservations when connected.

### Item commands

Use the names shown by `look` and `inventory`, for example `inspect 篮球`, `get 篮球` and `sit 1号椅子`. Names can contain spaces. Duplicate names in the current view and bag get numbered labels such as `书1` and `书2`. Use the current labels after a change. Automatic approaches remember the chosen instance and recheck it on arrival. Item IDs remain available to scripts and legacy clients.

A [`Chair`](world/map_objects/models/items/chair.py) supplies the `sit` action. Use `Chair(name="椅子")` for a single seat or `Chair(name="长椅", type="bench", seats=4)` for a bench. The loader also recognizes older furniture with a positive `seats` count. The action checks capacity before walking and again on arrival. The world tracks occupants for the current session. The player can use `stand` without naming the chair.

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
