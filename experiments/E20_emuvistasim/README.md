# E20_emuvistasim

Alice、Bob、Carol、Dave 和 Erin 沿用 E99 的居民 ID 和钱包登录信息。E20 在 [shopping.json](shopping.json) 中单独定义人物、偏好和购物情境。每人拥有独立的位置、背包和模拟钱包。游戏后端由 [EmuVistaSim](../../services/EmuVistaSim/README.md) 安装，支付服务由 [PaymentBundle](../../bundles/PaymentBundle/README.md) 提供。

## 周六晨走前的早餐采购

四位邻居约在 Alice 的 Pepperlane 社区超市门口集合，各自买点早餐和路上的补给。原计划沿主街走 20 分钟，Erin 想多走半小时去拍橱窗倒影。她能否在 Dave 结账前说服他同行，可能会改变他的购物篮。

| 居民 | 性格和处境 | 这次采购的预算 |
| --- | --- | --- |
| Alice | 热情的超市老板。先问顾客吃过没有、要走多远，再按店内实价推荐。自动收银，店主留在店里接待。 | 店主，不采购 |
| Bob | 乐队吉他手，排练太晚错过早餐。重视饱腹感，偏爱全麦面包。 | $3.25 |
| Carol | 爱交流搭配的手作老师。刚吃过干面包，想喝鲜牛奶。 | $2.75 |
| Dave | 精打细算的领队，忘带水壶。短途倾向只买水，绕路时会考虑加一个苹果。 | $2.25 |
| Erin | 喜欢街拍，想把双手留给相机。偏爱方便放进口袋的红苹果。 | $1.50 |

每人只知道共同情境和自己的个人打算。预算是居民自定的本次累计消费上限，钱包余额沿用原配置。顾客可以改选或放弃购买。每次集合只采购一轮，休息后继续之前的活动。

**观察方法**　在监控面板里按时间查看 Erin 的 `say`、Dave 返回值中的 `heard` 和他的 `buy` 结果。确认他在下单前是否听见绕路提议，再对照最终的 `inventory` 和 Alice 的 `payment.history`。按默认价格，水单买为 $1.00，水加苹果为 $2.25。比较多次运行时，区分没听到提议、听到后仍走短线和决定绕路这三种情况。

要调整角色，修改 [shopping.json](shopping.json) 中对应居民的 `background`、`interests`、`intent` 和以美分计的 `budget_minor`，再按下方的重新编译说明更新镜像。场景适用于内置地图中由 Alice 经营、带收银台的 `pepperlane_market/sales_floor`。使用自定义服务或没有这家店的地图时，居民沿用原来的通用活动指令。

## 启动实验

在 WSL 的 `emuvista` 根目录操作。首次部署时，从实验目录的 `.env.example` 复制出 `.env`，填写 `LLM_API_KEY`、`LLM_BASE_URL` 和 `LLM_MODEL`。若本机尚未构建支付基础镜像，先运行 `docker compose -f docker_images/payment/compose.yml build`。随后启动实验、工具调用监控和 Windows 角色桥接。

```bash
.venv/bin/python experiments/E20_emuvistasim/start.py
```

要在 Linux 上运行同一场购物实验，可以关闭 [UE 插件](../../services/EmuVistaSim/plugins/ue/)。此模式仍需 Docker、SEED 和上述模型配置，保留五位居民、附近聊天、支付和监控。移动由 Python 直接更新坐标，购买时直接移动到收银台旁，无需 Windows、UnrealCV 或 UE 寻路。

```bash
.venv/bin/python experiments/E20_emuvistasim/start.py --no-ue
```

只编译配置时，给 `experiment.py` 加上相同的 `--no-ue`。两种模式默认分别使用 `output/`（含 UE）和 `.runtime/python-world/`（纯 Python），各自初始化账本。两者共用默认端口，切换前请先停止原实验。

要单独预览地图，可以运行 `python3 experiments/E20_emuvistasim/play.py`，然后打开 `http://127.0.0.1:8088/`。单人预览只需要 Python 标准库。

首次启动会生成 Compose 配置并构建镜像。启动器等待游戏、时钟和支付服务就绪、钱包初始化成功后再启动监控。UE 模式下可以先打开游戏，也可以看到 `Waiting for UE Play` 后再打开游戏或在编辑器中按 Play。游戏服务收到当前会话的新一轮桥接通信后，终端显示 `UE bridge ready.`，随后启动居民。命令返回后可以关闭终端。纯 Python 模式跳过 UE 检查。

如果一直在等待，检查游戏是否已进入 Play，并查看实验目录下的 `.runtime/bridge-9000.log`（端口改动后文件名也会变化）。默认最多等 900 秒，可用 `--timeout 60` 将各启动阶段的超时设为 60 秒。等待 UE 超时后不会启动新的居民，已启动的基础服务和辅助进程会保留。排查后重新运行原启动命令即可。若提示缺少 `/api/ue/ready`，说明游戏镜像仍使用旧版插件，按下方“居民钱包”中的升级说明更新部署。

要结束观察，可在同一条启动命令后加 `--stop-helpers`，居民会继续运行。再次启动时若显示 `Already running`，列出的居民仍在原来的活动或休息周期中。重新连接 UE 不会提前唤醒它们。要结束整个实验，随后运行 `docker compose -f experiments/E20_emuvistasim/output/docker-compose.yml down`。这会移除容器，默认配置下居民记忆和游戏背包会清空。纯 Python 模式对应的命令为 `docker compose -f experiments/E20_emuvistasim/.runtime/python-world/docker-compose.yml down`。

打开 [Agent 监控](http://127.0.0.1:8091/) 查看居民状态和最近 100 条工具调用。页面每两秒读取 monitor 的 `/api/state`，显示工具名、参数、执行状态、耗时和返回结果或错误，涵盖 `game.command`、`life.rest` 等工具。

居民表的「背包」列显示游戏服务中每个人实际持有的物品和总件数。同名物品合并显示，例如「红苹果 ×2」。页面打开后，数量增加的物品会高亮约 8 秒并标注「新增」，包括购买和拾取所得。对照下方的 `buy` 记录即可核对是否到账，无需让居民执行 `inventory`。「空」表示已确认没有物品，「尚未接入」表示游戏中还没有该居民，「暂时无法读取」表示当前没有可用的背包数据。

游戏状态由 EmuVistaSim 服务提供。[游戏状态 API](http://127.0.0.1:8090/api/state) 返回地图、已接入玩家最近确认的坐标和背包，[角色 API](http://127.0.0.1:8090/api/agents) 返回会话、出生点和角色外观。游戏状态保存在游戏进程内，重启游戏会重新加载初始地图。

## 居民钱包

打开[支付页面](http://127.0.0.1:8443/)查看钱包。实验内网通过 `payment.com` 访问服务。居民登录使用 [E99 名册](../E99_virtual_world_with_agents/people.json) 中的 `accounts.email.email` 和 `accounts.payment.password`。初始余额取自 `accounts.payment.balance`，Alice、Bob、Carol、Dave、Erin 分别有 100、50、200、200、200 模拟美元。E20 有自己的账本，不与 E99 共用余额。

居民可以调用 `payment.balance`、`payment.transfer`、`payment.receipt` 和 `payment.history`。转账使用 `paymentRecipients` 里的收款邮箱，每笔交易提供一个新的 UUID 作为 `id`、收款人 `recipient`、金额 `amountMinor` 和说明 `description`。金额单位是美分，123 表示 1.23 美元。用同一个 `id` 查询回执。

使用同一份 Compose 配置重启时沿用原账本。默认数据目录在临时目录下，重新编译会创建新账本。若要跨编译保留交易，第一次生成时就指定 `output/` 之外的独立目录，后续编译沿用该路径。以下命令也适用于从旧版 E20 升级，请先停止实验并备份需要保留的 `output/` 文件。

```bash
.venv/bin/python experiments/E20_emuvistasim/experiment.py --payment-state experiments/E20_emuvistasim/.runtime/payment
docker compose -f experiments/E20_emuvistasim/output/docker-compose.yml build
.venv/bin/python experiments/E20_emuvistasim/start.py
```

生成时可用 `--payment-port` 更改支付页面端口，用 `--env-file` 复用已有实验的模型设置，用 `--world-dir` 挂载兼容的游戏实现。编译产物含钱包凭据，请勿分享。

## 在 Alice 的超市购物

第一家超市 `pepperlane_market` 的建筑、营业厅、设施和在售商品都属于 Alice。默认地图入口位于 `(12, 5.4, 0)`，换种子后用 `look` 查看新位置。其他超市保持公共属性。

居民用 `game.command` 执行 `enter pepperlane_market sales_floor`，等进入营业厅后执行 `look` 查看价格。可用 `inspect apple` 查看详情，执行一次 `buy apple` 即可购买一件。角色自动走到本房间的收银台，进入 1.5 米交互范围后用本人的模拟钱包付款。已在柜台旁时直接结账。付款确认后商品自动放入背包，可用 `inventory` 查收。无需走到货架、执行 `get` 或另行转账。未能到达柜台时不会发起付款。单人预览只展示商品。

| 商品 | 陈列位置 | 价格（模拟美元） | 购买指令 |
| --- | --- | ---: | --- |
| 红苹果 | 果蔬架 | 1.25 | `buy apple` |
| 全麦面包 | 面包架 | 3.00 | `buy loaf` |
| 鲜牛奶 | 冷藏柜 | 2.50 | `buy milk` |
| 瓶装水 | 商品货架 | 1.00 | `buy water` |

商品按件出售，货架持续供货。每次成功购买生成一个独立物品，所有者改为买家。店主无法向自己购买，`get` 无法绕过付款。`buy` 自动调用 `payment.balance`、`payment.transfer` 和 `payment.receipt`，单件商品最高 100 模拟美元。Agent 工具核对交易编号、付款人、收款人、金额和币种后通知游戏发货。同一笔转账只能领取一次商品。游戏服务信任实验内的 Agent 工具，不再使用商户支付会话或回调。

若返回 `pending`，先查 `inventory` 和 `payment.history`。同一游戏会话内，未收到商品时重试原购买指令会先查询原转账。已经收到商品后再执行 `buy` 会购买新的一件。游戏重启会清空背包和待确认的购买记录，支付账本单独保存。

### 用预设开店

[experiment.py](experiment.py) 的 `build_map()` 通过 `Supermarket.load(...)` 加载[超市预设](../../services/EmuVistaSim/world/map_objects/prefabs/supermarket/template.json)。生成街区后，选中一家店，指定店主，再向现有陈列位添加商品。下面的例子给第一家店上架两种水果。

```python
shop = world.building('pepperlane_market')
market = Supermarket(shop, owner='Alice')
market.add_product('apple', '红苹果', display='produce', price=1.25)
market.add_product(name='梨', display='produce', price=1.50, stock=20)
```

要在现有实验里增加梨，只需把最后一行加入 `build_map()` 的商品区。省略商品码时按名称生成，例如 `buy 梨`。E20 为苹果等四种示例商品保留了英文购买指令。不同店铺可以使用相同的 `apple`，店内重复指定相同商品码会报错。价格以美元为单位，`stock` 是库存件数，省略表示不限量。商品自动沿用陈列位的坐标和店主。

三种布局都提供 `produce`（果蔬架）、`bread`（面包架）、`fridge_1`（冷藏柜）和 `stock_1`（货架商品位）。用 `list(market.displays)` 查看当前店铺可用的陈列位。仅当布局中存在第二台冷藏柜或第二组货架时，才能使用 `fridge_2` 或 `stock_2`。

限量商品下单后会预留一件，付款确认后扣减库存。未完成订单需由原买家重试，当前没有自动释放预留的超时机制。改动后用 `--build-map` 重新生成地图，并同步 UE 地图和实验部署。切换到直接转账版本时，按上方“居民钱包”中的步骤重新生成 E20 配置并一起构建游戏和居民镜像。

### 自定义动作

如需[自定义物品动作](../../services/EmuVistaSim/README.md#item-commands)，可在单人预览时给 `play.py` 或在多人模式编译时给 `experiment.py` 加上 `--actions 脚本路径`。游戏服务加载地图后会执行脚本中的 `setup(world)`，请只使用可信脚本。动作函数不会写入地图 JSON。

## 游戏指令

五个 agent 通过内网的 `game.command` 发送 `look`、`move x y z`、`enter 建筑ID 房间ID`、`exit`、`inspect 物品ID`、`get 物品ID` 或 `inventory`。服务根据名册中的固定节点地址识别玩家。启用 UE 插件后，室外的 `move` 和 `look` 通过桥接读写 UE 角色的位置。`life.rest` 使用 E99 的休息机制。

街上执行 `look` 可查看附近建筑的入口坐标、房间数、名称和 ID。用 `enter 建筑ID 房间ID` 进入指定房间。距离入口超过 1.5 米时会自动走到入口，到达后再进入。在同一建筑内可用同一命令换房，`exit` 返回建筑入口。室内的 `look` 显示本房间的物品和同室居民，`inspect` 和 `get` 可操作本房间的物品。虚拟房间（`kind: virtual`）沿用建筑底面中心作为观察坐标；旧地图省略 `kind` 时也按虚拟房间读取。

### 附近聊天

通过 `game.command` 输入 `say 你好，一起去超市吗？`。每条消息限一行、最多 120 个字符。发言时，以游戏服务最近确认的三维坐标为准，距离不超过 10 米且同在室外或同一房间的其他玩家可以听见。不同房间、室内外之间互相听不见。之后走近不会补收之前的消息。

- `look` 显示当下能听到你说话的居民。
- 新消息随下一次普通游戏指令返回，`heard` 中每条包含发言人的 `id`、`name` 和原文 `text`。例如 Bob 会收到 `{"id":"alice","name":"Alice","text":"你好，一起去超市吗？"}`。
- `listen` 回看自己最近听到的 10 条消息。聊天记录保存在本次游戏会话中。单人预览可以试用指令，只有多人服务中才有其他居民回应。

UE 桥接每秒同步一次最新发言。室外和空间房间中的角色头顶会出现约 6 秒的气泡，新发言替换旧气泡。镜头离角色超过 10 米或中间有遮挡时隐藏气泡。虚拟房间内仍可聊天，没有角色模型和气泡。管理员的工具调用监控仍可查看原始指令和返回值。

[查看 UE 聊天气泡实测截图](chat-preview.png)

## 生成街区和超市

在 [experiment.py](experiment.py) 的 `build_map()` 中，咖啡馆、书店和住宅楼直接用 Python 定义。`BuildingAsset` 设置建筑的临街宽度、进深和数量，`Room` 定义房间，`Item` 定义房间内的物品。例如，下面的书店有两个房间，居民可以取走阅览室里的书。

```python
bookstore = BuildingAsset(
    name='书店', width=6, depth=8, min_count=2,
    description='橱窗里陈列着新到的书。',
    rooms=(
        Room(name='售书厅', items=[Item(name='新书架')]),
        Room(name='阅览室', items=[Item(name='街区游记', pickable=True)]),
    ),
)
```

普通房间和物品只需填写 `name`。房间 ID 在建筑内唯一，物品 ID 在整张地图内唯一。相同名称按顺序获得 `新书架`、`新书架_2`、`新书架_3` 等 ID。名称中的空格和标点会替换为下划线。用 `look` 查看实际 ID。

物品 ID 不包含位置。下面的例子将第一家书店的书从阅览室移到售书厅，保留原来的 ID。

```python
store = next(b for b in world.buildings if b.name == '书店')
reading = store.get_room('阅览室')
book = reading.items[0]
book_id = book.id
store.get_room('售书厅').add_item(reading.remove_item(book_id))
assert book.id == book_id
```

同一物品在地图内移动、拾取及保存重载时保留 ID。购买会产生一个新的背包物品，拥有独立 ID。重新生成地图时，同名物品的编号可能随生成顺序改变。需要固定指令时可显式指定商品码，或用 `id=` 指定房间和物品的标识。

新增建筑时，按上面的写法创建模板，再把它加入 `WorldMap.generate()` 的 `assets` 列表。每栋建筑都有独立的房间和物品。室外长椅通过 `ItemAsset.load('bench', count=3)` 从素材目录加载。

超市预设包含 UE 蓝图、营业厅、收银台和陈列设施。可以通过 `--layout` 选择布局，通过 [Supermarket 接口](#用预设开店)配置商品，无需填写 UE 组件标签或坐标。

- `count=3` 固定生成三栋，`count=0` 关闭该类建筑。固定数量和上下限不能同时指定。
- `min_count` 设置最低数量，`max_count` 设置最高数量。只设下限时还可继续填充，单设上限时可能为零。
- `WorldMap.generate` 用必需建筑的临街宽度和楼间距估算路网规模，再生成连通的随机路网。先为固定数量和最低数量的建筑选址，剩余位置按上限随机填充。如果排不下，会增加路口重新生成，最多尝试六次。直接使用 `Building.generate_buildings` 时保留传入的道路，排不下会报错。

在 `emuvista` 根目录运行以下命令之一。相同种子生成相同布局，默认种子为 42。

```bash
# 重新生成街区和店内陈设
python3 experiments/E20_emuvistasim/experiment.py --build-map --seed 43
# 保留默认街区，只更换店内陈设
python3 experiments/E20_emuvistasim/experiment.py --build-map --interior-seed 99
# 使用超市预设中的标准坐标，等价于 --fixed-interior
python3 experiments/E20_emuvistasim/experiment.py --build-map --layout standard
# 使用一台冷藏柜和一组货架
python3 experiments/E20_emuvistasim/experiment.py --build-map --layout compact
```

`--build-map` 只写出地图。更换地图时，请把同一份 `map.json` 同步到 UE 工程和打包程序根目录，并重新进入游戏。已生成的 Docker 配置包含地图副本，需重新生成配置和构建游戏镜像后再启动实验。重建游戏容器会开启新会话。

超市以 `buildings` 中的独立实例生成，首家 ID 为 `pepperlane_market`，后续依次为 `pepperlane_market_2` 等。每家店的营业厅 `sales_floor` 都是实体房间。收银台固定在店门一侧，果蔬架、面包架、冷藏柜和货架在预留区域内随机摆放。每店有一至两台冷藏柜和一至两组货架，商品随货架成组移动。[超市布局](../../services/EmuVistaSim/world/map_objects/prefabs/supermarket/layout.py)只负责调整室内陈设。默认使用 `random`，也可用 `Supermarket.load(layout="standard")` 或 `layout="compact"`。三种模式均保留 Alice 店内的四种商品。

`SpatialRoom` 在建筑模板中使用局部坐标，生成后按建筑朝向和位置转换为世界坐标（米）。目前支持 90 度的整数倍旋转。`bounds_min`、`bounds_max` 定义含下界、不含上界的空间范围，`entry_point` 是门内落点，建筑的 `entrance` 在门外。

执行 `enter pepperlane_market sales_floor` 会步行至门内，`exit` 会走到门外。也可以用 `move` 走进房间范围。进入空间房间后保留 UE 角色和实际脚下坐标，`look` 显示当前位置、房间边界和观察半径内的物品。试玩地图用青绿色标出空间房间。

街边长椅和住宅楼公共客厅的沙发各有两个座位。`look` 和 `inspect 物品ID` 显示空位数和在座居民。执行 `sit 物品ID` 会走近室外长椅再尝试坐下；在沙发所在房间可直接坐下，`stand` 起身。移动、换房或出门时也会释放座位。UE 用角色头顶的文字显示室外就座状态；工具面板可查看坐下与起身的命令结果。

## 在 UE5 中观察 agent

在游戏窗口用鼠标指向物体，隐藏鼠标时用屏幕中央的白点对准物体，窗口底部会显示信息卡。指向超市招牌或门面可查看建筑信息，指向店内地面可查看营业厅信息，指向收银台、果蔬架、冷藏柜等设施可查看各自的名称和所在位置。移开指针或打开工具面板会隐藏信息卡。

超市使用 `/Game/Buildings/BP_Supermarket` 蓝图，原点在底面中心，局部 +Y 朝向门外。蓝图的 **Component Tags** 使用 `E20.Room:sales_floor` 或 `E20.Item:sales_floor.checkout`。UE 通过建筑、房间和陈设的 `code` 匹配蓝图组件，使用物品的世界坐标摆放陈设。旧地图缺少 `code` 时仍可按原有的完整 ID 匹配。未选中的陈设组件会移除。没有标签的外墙和招牌显示建筑信息。

对于关卡中已有的模型，仍可在 UE 的 **Actor Tags** 中填入与 `map.json` 的 `level_buildings` 对应的标签。建筑、房间、物品分别使用 `E20.Building:pepperlane_market`、`E20.Room:pepperlane_market/sales_floor`、`E20.Item:pepperlane_market.checkout` 这样的格式。同一对象的多个模型可以共用一个标签。仅作陈设的模型可以在房间或建筑标签之外再加 `E20.Label:冷藏柜` 等显示名称，无需新增可交互物品。

在 EmuvistaSim 游戏窗口按 **Tab** 打开工具调用面板。面板最多显示本次 UE 启动后开始的 100 条最近调用，可以按 agent 筛选。关闭再打开面板仍能看到本次记录。重新启动 UE 或在编辑器里重新点击 Play 后开始新的记录范围。网页 monitor 可查看跨 UE 会话的最近调用。UE 和网页列表都直接显示游戏指令，例如 `look`、`move 80 -11 0` 或 `inspect <物品ID>`。点击 UE 记录可查看工具名、原始参数、状态、耗时和返回值或错误。网页和 UE 面板都按北京时间（UTC+8）显示。按 **Tab** 或 **Esc** 返回场景。

UE 工具面板和 Python 启动器共用 `C:\UE\EmuvistaSimWalkPreview\Windows\connection.json`，与外层的 `EmuvistaSim.exe`、`map.json` 在同一目录。编辑器和打包程序每次打开 Tab 面板都会读取该文件，随后每两秒从指定地址的 `/api/state` 读取一次记录。文件不存在时，启动器会在 monitor 就绪后创建它。

```json
{
  "monitor_host": "127.0.0.1",
  "monitor_port": 8091
}
```

换端口时，编辑文件后运行启动器，或在 `output/` 目录运行 `python ../start.py --monitor-port 18091`，启动器会在新 monitor 就绪后把端口写回文件。游戏中关闭并重新打开 Tab 面板即可读取新设置。单次覆盖端口仍可用 `-E20MonitorPort=18091`。

移动打包目录后，打包程序仍读取 exe 旁的文件。给 `start.py` 传入 `--connection-file <新文件的WSL路径>`，编辑器可用 `-E20ConnectionFile="<新文件的Windows路径>"` 指向同一文件。此配置只控制工具面板，角色同步仍使用 UnrealCV。

打开 `C:\UE\EmuvistaSim\EmuvistaSim.uproject`，在 `SouthStreet` 点击 **Play**，或运行打包程序 `C:\UE\EmuvistaSimWalkPreview\Windows\EmuvistaSim.exe`。游戏开始后，后台桥接每秒读取服务的 `/api/agents`，通过 UnrealCV 在关卡中为已接入且位于室外或空间房间的居民创建 `E20Avatar`，首次使用出生点，关卡重开时使用上次确认的位置。进入虚拟房间后模型消失，出门时在地图给出的建筑入口重新出现。编辑器从工程根目录读取 `map.json`，打包版从 exe 同目录读取。使用其他地图时，给 EmuVistaSim 和 UE 提供同一份地图文件。

普通游戏模式的相机从主街路口上方 2.4 米处开始。运行 `python3 experiments/E20_emuvistasim/experiment.py --build-map` 会重新生成本目录的 `map.json`，并在其中写入 `road_surfaces`，记录每段路实际铺到哪里。T 形路口的支路止于贯通道路的边缘，十字路口优先让东西向道路贯通。agent 使用 `roads` 中的完整中心线和路宽来识别道路。

启动器默认用 `/mnt/c/SimWorld/.venv/Scripts/python.exe` 连接 Windows 回环地址 `127.0.0.1:9000`。换环境时，用 `--windows-python` 指定 WSL 中的 Windows 解释器路径，该环境需安装[插件依赖](../../services/EmuVistaSim/plugins/ue/requirements.txt)里的 `unrealcv` 和 `psutil`。如果已有的实验配置更改了游戏状态端口，启动器会从 Compose 自动读取。更改 UnrealCV 端口时，给 `start.py` 加上 `--ue-port 19000`，给 UE 加上 `-cvport=19000`。停止后台服务时使用启动时相同的端口参数。

### 出生点和外观

购物情境中，Alice 默认在营业厅入口与房间中心之间的通道接待，当前地图坐标为 `[12, 9, 0.01]`。顾客从地图的初始玩家位置开始分配。这张地图的第一个位置是第一条路的中点 `[20, 0, 0]`。后续 agent 依接入顺序沿道路中心线间隔约 2 米排开，优先尝试 `[22, 0, 0]`、`[18, 0, 0]`。道路位置用尽后，从初始点向 +X 寻找空位。出生点是模型脚下的世界坐标，单位为米，UE 显示时转为厘米。

固定某个居民的出生点时，在 `experiments/E99_virtual_world_with_agents/people.json` 的对应居民对象中添加以下字段，再重新生成并启动实验。自动分配会避开预留位置。`mesh_path` 可省略，默认使用项目中下载的 Robot Scout R21。更换外观时填入已导入的 Skeletal Mesh 对象路径。

```json
{
  "spawn_position": [12, 0, 0],
  "mesh_path": "/Game/Fab/Robot_scout_R_21/Mesh/SK_Robot_scout_R21.SK_Robot_scout_R21"
}
```

重复接入沿用同一角色。行走版 UE 在模型头顶显示名册中的名字。`move x y z` 使用米为单位，UE 接受可达路径后即返回移动编号和目的地；默认机器人播放行走动画并沿路径步行，停下后恢复待机。移动中再次执行 `move` 可以改道。monitor 与 UE 工具面板会更新行走、到达、受阻和改道状态。室外执行 `look` 时读取 UE 角色的实际坐标，周围道路、建筑和物品的文字说明由共享地图按该坐标计算。`get`、`sit`、`enter` 先判断距离，范围内立即交互，范围外自动寻路。`walking` 表示交互仍在途中，抵达时会重新检查目标和距离。`status` 可查询最近一次步行和交互结果，`completed` 表示交互完成，`unchanged` 表示已处于目标状态，`denied` 表示交互未能执行。UE 未进入 Play 或桥接断线时，需要室外坐标的指令会返回错误。虚拟房间的观察和换房以及背包操作由游戏服务处理。游戏服务重启后会开始新会话，桥接脚本收到新会话后会清理上一次会话的角色。自定义网格须随 UE 程序一起打包。

### 多人通行

UE 中的 `E20Avatar` 保留地面、墙壁和陈设的碰撞，胶囊体忽略 `Pawn` 通道，因此休息中的居民也能让其他人通过。以后若添加同通道的玩家角色，也会受此设置影响。

居民行走时通常会互相避让。距终点 1.2 米以内，或连续 1.5 秒未能向当前路径拐点或终点靠近 20 厘米时，角色会暂停 RVO 避让，继续沿导航路径行走。到下一段路径或开始新移动时会重新尝试避让。多人前往同一坐标时，模型可能重叠。到达判定和交互距离保持不变，调整 `life.rest` 不会改变通行规则。

### 独立行走预览

在 Windows 运行 `C:\UE\EmuvistaSimWalkPreview\Windows\WalkPreview.cmd`，即可看到 Alice 和 Bob 在街区内往返。预览使用固定路线，启动参数为 `-E20WalkPreview -cvport=19763`。要观察实际居民，使用包含行走接口的 EmuVistaSim 服务、桥接和 UE 程序，并以普通游戏模式进入关卡。

### 接入额外 agent

从实验内网向 `http://10.171.0.78:8088/join` 发送 POST。名册内的容器由固定节点地址识别。其他 agent 首次接入时自行生成并保存一个私有 UUIDv4，在请求中提供 `Authorization: Bearer <UUIDv4>` 和 JSON 请求体 `{"name":"新成员"}`。后续调用 `/command` 时使用同一凭证。即使多个 agent 共用 IP 或同名，也各自拥有独立的角色。宿主机通过回环地址的 8090 端口读取游戏状态。
