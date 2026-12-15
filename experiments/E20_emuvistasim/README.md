# E20_emuvistasim

Alice、Bob、Carol、Dave 和 Erin 沿用 E99 的居民 ID 和钱包登录信息。E20 在 [shopping.json](shopping.json) 中单独定义人物、偏好和购物情境。每人拥有独立的位置、背包和模拟钱包。游戏后端由 [EmuVistaSim](../../services/EmuVistaSim/README.md) 安装，网店和店内收银共用 [ShopService](../../services/ShopService/README.md)，支付服务由 [PaymentBundle](../../bundles/PaymentBundle/README.md) 提供。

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

**观察方法**　在监控面板里按时间查看 Erin 的 `say`、Dave 返回值中的 `heard` 和他的到店 `buy` 或网购 `shop.order`、`shop.pay` 结果。确认他在下单前是否听见绕路提议，再对照最终的 `inventory` 和 Alice 的 `payment.history`。按默认价格，水单买为 $1.00，水加苹果为 $2.25。比较多次运行时，区分没听到提议、听到后仍走短线和决定绕路这三种情况。

要调整角色，修改 [shopping.json](shopping.json) 中对应居民的 `background`、`interests`、`intent` 和以美分计的 `budget_minor`，再按下方的重新编译说明更新镜像。更换地图时，实验仍会加载这份角色配置。只有未在 `residents` 中列出的居民使用通用活动指令。

## 启动实验

**Python 负责游戏逻辑，UE 只用于可选的三维显示。** 在 `emuvista` 根目录执行下列命令。默认部署目录为 `experiments/E20_emuvistasim/output/`。

| 使用场景 | 操作 |
| --- | --- |
| 启动五位居民 | 运行 `start.py`，无需打开 UE。 |
| 连接三维画面 | 进入 UE Play 后另行运行 `connect_ue.py`。 |
| 从浏览器加入实验 | 打开 `start.py` 打印的 Play 地址，默认是 [http://127.0.0.1:8088/](http://127.0.0.1:8088/)。 |
| 单人预览地图 | 直接运行 `play.py`，无需 UE、Docker 或模型配置，地图中没有 Agent。 |

### 首次准备

联机需要 Docker、SEED 和模型配置。首次部署时，从实验目录的 `.env.example` 复制出 `.env`，填写 `LLM_API_KEY`、`LLM_BASE_URL` 和 `LLM_MODEL`。首次使用支付或网店时，先构建本机缺少的基础镜像。

```bash
docker compose -f docker_images/payment/compose.yml build
docker compose -f docker_images/shop/compose.yml build
```

### 启动 Python 实验

```bash
.venv/bin/python experiments/E20_emuvistasim/start.py
```

基础服务就绪后，启动器在后台启动监控、联机 Play 和居民。居民会开始调用模型，无需等待 UE。首次打开 Play 页面时，“玩家”才会加入实验。

### 服务端口

| 默认端口 | 服务 |
| ---: | --- |
| 8088 | 浏览器 Play |
| 8090 | 游戏状态 API |
| 8091 | Monitor 监控面板 |
| 8092 | 游戏指令 API |
| 8443 | Payment 钱包 |
| 8449 | Shop 网店和卖家后台 |
| 9000 | UnrealCV（可选） |
| 19090 | 流量观察器 |

本次启动的实际端口见 `output/e20-ports.json`。UnrealCV 端口由 UE 单独设置。

### start.py 参数

首次启动会生成 Compose 配置并构建镜像。已有部署会复用配置。游戏、时钟、Shop 和 Payment 就绪后，启动器会启动监控。启动命令返回后可以关闭该终端。运行 `.venv/bin/python experiments/E20_emuvistasim/start.py --help` 查看完整语法。

居民使用 LangChain。编译时读取 `LLM_MODEL`、`LLM_BASE_URL` 和运行步数、休息时间等设置，修改后需重新编译并构建镜像。`LLM_API_KEY` 由启动器在启动居民时传给 Compose，更新密钥无需重新编译。同名环境变量优先于配置文件。旧版 AgentService 部署需先备份并按[居民钱包](#居民钱包)中的方法升级，也可以用新的 `--output` 目录独立部署。

| 参数写法 | 默认值 | 作用 |
| --- | --- | --- |
| `--output /tmp/e20-demo` | 实验目录下的 `output/` | 指定部署目录。手动编译时，`experiment.py` 与 `start.py` 的 `--output` 要一致。 |
| `--env-file /path/to/model.env` | 实验目录下的 `.env` | 首次编译时读取模型设置，启动居民时读取模型密钥。 |
| `--timeout 60` | 900 秒 | 设置构建、Compose 启动、基础服务就绪等阶段各自的超时，取正整数。监控端口有独立的 15 秒等待时间。 |
| `--monitor-port 18091` | 上次首选值或 `8091` | 实际端口写入部署目录下的 `e20-ports.json`。 |
| `--play-port 18088` | 上次首选值或 `8088` | 设置联机 Play 的首选网页端口。端口冲突时自动选择空闲端口。 |
| `--no-play` | 默认开启 Play | 跳过联机 Play，停止当前部署中由启动器启动的 Play。 |
| `--stop-helpers` | 省略时启动服务 | 停止当前部署的所有监控和自动启动的 Play。手动运行的 Play、居民和其他容器继续运行。 |

### 可选的 UE 渲染

在 Windows Python 环境中安装[渲染客户端依赖](../../services/EmuVistaSim/plugins/ue/requirements.txt)。确保 UE 和 Python 使用相同的地图。打开 `C:\UE\EmuvistaSimWalkPreview\Windows\EmuvistaSim.exe` 或在编辑器里进入 Play，再从 WSL 执行以下命令。

```bash
python3 experiments/E20_emuvistasim/connect_ue.py
# 单独断开渲染，Python 实验继续运行
python3 experiments/E20_emuvistasim/connect_ue.py --stop
```

渲染器在后台运行，断线后会自动重试。自定义部署需传入相同的 `--output`。默认从部署目录的 `e20-ports.json` 读取游戏和监控端口，手动覆盖可用 `--state-port` 和 `--monitor-port`。连接脚本将监控端口写入 UE 的 `connection.json`，日志位于 `.runtime/bridge-9000.log`，文件名中的数字为 UnrealCV 端口。下列参数仅供 `connect_ue.py` 使用。

| 参数写法 | 默认值 | 作用 |
| --- | --- | --- |
| `--ue-host 127.0.0.1` | `UNREALCV_HOST` 或 `127.0.0.1` | Windows 桥接进程访问 UnrealCV 的主机地址。 |
| `--ue-port 19000` | `UNREALCV_PORT` 或 `9000` | UnrealCV 端口。UE 端需同时使用 `-cvport=19000`。 |
| `--connection-file 路径` | `/mnt/c/UE/EmuvistaSimWalkPreview/Windows/connection.json` | 指定 UE 工具面板的监控配置文件。移动打包目录后指向新 exe 旁的文件。 |
| `--windows-python 路径` | `EMUVISTASIM_WINDOWS_PYTHON` 或 `/mnt/c/SimWorld/.venv/Scripts/python.exe` | 指定运行桥接的 Windows 解释器，需要安装 `unrealcv` 和 `psutil`。 |

下面的示例指定 Windows 解释器、工具面板配置文件和自定义端口。UE 启动时也要加 `-cvport=19000`。

```bash
python3 experiments/E20_emuvistasim/connect_ue.py \
  --windows-python /mnt/c/SimWorld/.venv/Scripts/python.exe \
  --connection-file /mnt/c/UE/EmuvistaSimWalkPreview/Windows/connection.json \
  --ue-host 127.0.0.1 --ue-port 19000 --monitor-port 18091
```

## 在浏览器里和居民联机

启动后打开终端打印的 Play 地址，默认是 [浏览器 Play](http://127.0.0.1:8088/)。重复运行 `start.py` 会复用同一网页服务。

默认联机角色“玩家”有独立的 Shop 账号和 **100 模拟美元**，在 Play 中自动登录。输入 `enter pepperlane_market sales_floor` 进入 Alice 的超市，再输入 `buy apple`。真人玩家也可以用 Play 网页专用的快捷指令 `buy_online apple` 网购。用 `balance` 查余额、`orders` 查订单、`inventory` 查背包。

| 玩家账号 | 登录邮箱 | 演示密码 |
| --- | --- | --- |
| [Shop](http://127.0.0.1:8449/my-account/) | `player@mail.com` | `PlayerShopDemo123!` |
| [Payment](http://127.0.0.1:8443/) | `player@mail.com` | `PlayerPaymentDemo123!` |

玩家配置在 [shopping.json](shopping.json) 的 `player` 字段。保留 `.runtime/play-*.key`，游戏通过私有凭证识别玩家。旧部署没有玩家账号，需先停止旧实验，再用新目录启动，例如 `.venv/bin/python experiments/E20_emuvistasim/start.py --output experiments/E20_emuvistasim/.runtime/e20-player`。新部署使用独立账本。后续启动、停止和连接 UE 时沿用同一个目录。

如需用另一个昵称加入，可以在空闲端口手动启动第二个 Play。保留这个终端，按 Ctrl+C 可关闭第二个网页服务。

```bash
python3 experiments/E20_emuvistasim/play.py --online --name 小明 --port 8089
```

如果只想单人预览地图，运行以下命令。若默认端口已被联机 Play 使用，可加 `--port 18088`。单人预览只需要 Python 标准库，不连接实验中的居民。

```bash
python3 experiments/E20_emuvistasim/play.py
```

### play.py 参数

| 参数写法 | 默认值 | 作用 |
| --- | --- | --- |
| `--online` | 省略时单人预览 | 加入正在运行的 Python 实验。网页端不会启动 Agent 或渲染器。 |
| `--output /tmp/e20-demo` | 实验目录下的 `output/` | 手动联机时读取对应部署的端口和玩家账号。 |
| `--name 小明` | `玩家` | 联机昵称，长度为 1 至 80 个可显示字符。 |
| `--port 8089` | `8088` | 网页监听端口。改为 8089 后打开 `http://127.0.0.1:8089/`。 |
| `--bind 地址` | `127.0.0.1` | 网页监听地址。联机模式只允许 `127.0.0.1`。 |
| `--state-port 18090` | 自动读取，缺省 `8090` | 指定游戏状态接口端口。 |
| `--command-port 8092` | 自动读取，缺省 `8092` | 指定游戏指令接口端口。 |
| `--map 路径` | 实验目录下的 `map.json` | 仅单人预览可用。联机使用服务端地图。 |
| `--actions 路径` | 不加载额外脚本 | 仅单人预览可用。指定定义了 `setup(world)` 的可信 Python 脚本。 |

网页、游戏状态和游戏指令端口必须互不相同。端口号范围为 1 至 65535。默认部署下，`play.py --online` 自动读取 `output/e20-ports.json`。自定义部署的自动 Play 会读取对应部署目录的端口文件。手动联机时使用相同的 `--output`。如果手动指定的游戏端口和部署不一致，Play 会禁用钱包。

### 操作和聊天

- 在地图下点击居民，检查自动填入的指令，按回车执行。需要先离开房间时，执行 `exit` 后再点击对方。也可以直接输入 `enter pepperlane_market sales_floor` 去 Alice 的超市。
- 输入 `look` 查看谁能听见你，输入 `say 早上好！` 说话。绿色边框表示处于听力范围内。联机页面通常每两秒刷新，检测到有人步行时每 0.25 秒刷新。用 `listen` 回看最近十条。居民是否回应取决于其行动和休息状态。自定义昵称的访客有独立背包，没有绑定钱包。
- 同一个 Play 进程中的浏览器标签页共用一个角色。昵称对应的私有凭证保存在本机 `.runtime/play-*.key`。重启 Play 时沿用昵称，即可在同一游戏会话中继续。第二名真人玩家可以用不同的 `--name` 和 `--port 8089` 再运行一份 `--online`。

## 停止实验

单人预览只需在 Play 终端按 Ctrl+C。联机时，**关闭网页或只停桥接后，居民仍可能调用模型并产生费用**。如果连接了 UE，先运行 `python3 experiments/E20_emuvistasim/connect_ue.py --stop`。手动启动的 Play 在对应终端按 Ctrl+C 停止。再从 `emuvista` 根目录依次停止辅助进程和实验容器。

```bash
.venv/bin/python experiments/E20_emuvistasim/start.py --stop-helpers
docker compose -f experiments/E20_emuvistasim/output/docker-compose.yml down
```

如果已经在 `experiments/E20_emuvistasim/output/` 目录，第二条可直接写成 `docker compose down`。默认配置下移除容器会清空居民记忆和游戏背包。

自定义部署时，停止命令沿用启动时的 `--output`，`docker compose -f` 指向该目录下的 `docker-compose.yml`。自定义 UnrealCV 端口时，断开渲染也要传入相同的 `--ue-port`。

## 启动排查与监控

遇到端口占用时直接重跑 `start.py`。每个部署只保留一个监控。启动器会查找同一 `--output` 的所有 E20 监控，优先复用当前正常工作的端口，自动关闭多余实例。即使重新编译后丢失了端口记录，也能找到已有监控。显式传入 `--monitor-port` 可切换首选端口。监控、Play 或游戏状态接口连续两次无响应时，启动器会停止对应的 E20 进程或容器，等待端口释放后重新启动。**游戏容器重启会重置位置和背包**，单独重启监控不会改变游戏进度。

其他程序占用端口时，启动器会为游戏状态、游戏指令、监控、联机 Play、Shop、支付和流量观察服务选择空闲端口，保留原程序。实际端口见启动日志和部署目录的 `e20-ports.json`。UE 面板会从 `connection.json` 读取监控端口。独立运行的 `play.py` 网页和 UE 的 UnrealCV 仍分别由 `--port` 和 `-cvport` 控制。

- **UE 没有显示居民**。确认 UE 已进入 Play，并检查 `connect_ue.py` 打印的日志。游戏状态接口和居民都能独立运行。

- **浏览器无法发送指令**。重新运行 `start.py`，打开它打印的 Play 地址。手动运行的 `play.py --online` 需重启后读取新映射。容器的指令端口 `8088` 默认映射到本机 `127.0.0.1:8092`。
- **从旧版升级**。若已有部署缺少 Shop，先停止旧实验并备份部署和账本，再按[居民钱包](#居民钱包)重新编译并构建。也可在停止旧实验后指定新的 `--output` 目录。

- **显示 `Already running`**。列出的居民仍在原来的活动或休息周期中。重新连接 UE 不会提前唤醒它们。

打开启动日志中打印的 Monitor 地址（默认 [http://127.0.0.1:8091/](http://127.0.0.1:8091/)）查看居民状态和最近 100 条工具调用。页面每两秒读取 monitor 的 `/api/state`，显示工具名、参数、执行状态、耗时和返回结果或错误，涵盖 `game.command`、`life.rest` 等工具。

居民表的「背包」列显示游戏服务中每个人实际持有的物品和总件数。同名物品合并显示，例如「红苹果 ×2」。页面打开后，数量增加的物品会高亮约 8 秒并标注「新增」，包括购买和拾取所得。对照下方的 `buy` 或 `shop.pay` 记录即可核对是否到账，无需让居民执行 `inventory`。「空」表示已确认没有物品，「尚未接入」表示游戏中还没有该居民，「暂时无法读取」表示当前没有可用的背包数据。

游戏状态由 EmuVistaSim 服务提供。[游戏状态 API](http://127.0.0.1:8090/api/state) 返回地图、已接入玩家最近确认的坐标和背包，[角色 API](http://127.0.0.1:8090/api/agents) 返回会话、出生点和角色外观。游戏状态保存在游戏进程内，重启游戏会重新加载初始地图。

## 居民钱包

打开[支付页面](http://127.0.0.1:8443/)查看钱包。实验内网通过 `payment.com` 访问服务。居民登录使用 [E99 名册](../E99_virtual_world_with_agents/people.json) 中的 `accounts.email.email` 和 `accounts.payment.password`。初始余额取自 `accounts.payment.balance`，Alice、Bob、Carol、Dave、Erin 分别有 100、50、200、200、200 模拟美元。E20 有自己的账本，不与 E99 共用余额。

居民可以调用 `payment.balance`、`payment.transfer`、`payment.receipt` 和 `payment.history`。转账使用 `paymentRecipients` 里的收款邮箱，每笔交易提供一个新的 UUID 作为 `id`、收款人 `recipient`、金额 `amountMinor` 和说明 `description`。金额单位是美分，123 表示 1.23 美元。用同一个 `id` 查询回执。

使用同一份 Compose 配置重启时保留账本、网店订单和库存。默认数据目录在临时目录下，重新编译会创建新账本和新店。指定 `--payment-state` 后，Shop 使用同级目录，名称加上 `-shop`，例如 `.runtime/payment-shop/`。请一起保留两者，防止重复使用订单号。若要跨编译保留交易，第一次生成时就指定 `output/` 之外的独立目录，后续编译沿用该路径。以下命令也适用于从旧版 E20 升级，请先停止实验并备份需要保留的 `output/` 文件。

```bash
.venv/bin/python experiments/E20_emuvistasim/experiment.py --payment-state experiments/E20_emuvistasim/.runtime/payment
docker compose -f experiments/E20_emuvistasim/output/docker-compose.yml build --with-dependencies
.venv/bin/python experiments/E20_emuvistasim/start.py
```

使用自定义路径时，给 `experiment.py` 和 `start.py` 传入相同的 `--env-file` 和 `--output`。编译产物含网店和钱包凭据，请勿分享。

## 在 Alice 的超市购物

Alice 在第一家超市 `pepperlane_market` 经营 Pepperlane 社区超市，其他超市保持公共属性。线上和线下共用商品、价格、库存、订单和收款钱包。居民到店时用 `game.command` 每次购买一件，网购时直接调用 Shop 工具。付款成功后商品发到本人背包，无运费或配送等待。

| 商品 | 价格（模拟美元） | 到店购买 | 真人 Play 网购快捷指令 |
| --- | ---: | --- | --- |
| 红苹果 | 1.25 | `buy apple` | `buy_online apple` |
| 全麦面包 | 3.00 | `buy loaf` | `buy_online loaf` |
| 鲜牛奶 | 2.50 | `buy milk` | `buy_online milk` |
| 瓶装水 | 1.00 | `buy water` | `buy_online water` |

- **到店**　执行 `enter pepperlane_market sales_floor`，到达后用 `look` 查看货架，再执行一次 `buy apple`。角色走到收银台的 1.5 米范围内后由客户端结账。途中停下或改道会取消此次购买。
- **Agent 网购**　用 `shop.catalog` 查找商品，将商品的数字 `id` 填入 `shop.order` 的 `items[].product`，并为每笔新订单选择唯一的 `requestId`。核对商品、数量和总价后，将订单的 `id` 填入 `shop.pay` 的 `order` 付款。网购无需移动。
- **真人 Play 网购**　联机网页里的 `buy_online apple` 会用商品码查找商品并自动下单付款。该快捷指令只由 Play 客户端处理。
- **网页**　打开启动器打印的 [Shop 地址](http://127.0.0.1:8449/my-account/)，使用名册中的居民邮箱登录。默认演示密码是居民名加 `ShopDemo123!`，例如 `BobShopDemo123!`。付款时用该居民的 Payment 账户。商品发给登录网店的居民。默认联机玩家也可付款，自定义昵称的访客和单人预览没有钱包。

到店 `buy` 和真人网页快捷购买都自动下单付款，无需另行转账。Shop 核验 Payment 回执后，按订单号一次性发放各行对应数量的物品。Alice 用 `shop.sales` 查看两种来源的销售记录，用 `payment.history` 核对收款。

若返回 `pending`，先查 `shop.orders`、`inventory` 和 `payment.history`。查询订单会重试已付款但尚未送达的订单。Agent 网购下单超时应复用原 `requestId`，付款结果不明时应核对原订单。到店购买和 Play 快捷购买分别在游戏服务和 Play 进程中保留未确认的请求号。重启后先查订单再决定是否重试。游戏重启清空背包，已发货的历史订单不会重新发货。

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

`Supermarket.shop_store()` 从编译时指定的地图导出首家超市的商品。[shop.php](shop.php) 在 Shop 首次初始化时建立地图物品 ID 与网店商品编号的对应关系。WooCommerce 在结账时预留限量库存，付款后扣减。进店、查看商品和购买时会从 Shop 刷新价格与库存。

只调整街区或货架布局时，按下文重启游戏即可。新增或删除商品、修改初始价格或初始库存时，先重新生成地图，再使用新的部署和数据目录编译启动。已有 Shop 数据不会根据新地图重新上架。使用 UE 时同步地图副本。

### 自定义动作

如需[自定义物品动作](../../services/EmuVistaSim/README.md#item-commands)，单人预览时可给 `play.py` 加上 `--actions 脚本路径`。多人模式可在 `experiment.py` 的 `game.setMap(map_path, mount=True)` 后调用 `game.setActions(脚本路径)`。游戏服务加载地图后会执行脚本中的 `setup(world)`，请只使用可信脚本。动作函数不会写入地图 JSON。

## 游戏指令

五个 agent 通过内网的 `game.command` 发送指令。服务根据名册中的固定节点地址识别玩家。`life.rest` 使用 E99 的休息机制。

`move x y z` 由 Python 寻路并沿路线匀速走向目标，默认每个现实秒走 1.75 米。单人预览和联机服务都读取 [map.json](map.json) 顶层的 `walk_speed`，改为正数后重启对应服务。步行由 Python 计时，关闭网页或断开 UE 后仍会继续，Play 地图上的黄色虚线表示剩余路线。

- 例如从 `(20, 0, 0)` 执行 `move 37.5 0 0`，返回 `walking`，约 10 秒后到达。目标就是当前位置时直接返回 `arrived`。
- `status` 查询进度。行走时返回的 `position` 是当前坐标，`walk` 包含目标 `target`、速度 `speed`、剩余路程（米）`remaining_distance` 和预计剩余秒数 `remaining_seconds`。到达后 `status` 返回 `arrived`。再次执行 `move` 可从当前位置改道，`stop` 原地停下。
- 途中可用 `look`、`inspect`、`say`、`listen` 和 `inventory`，也可通过 Shop 网购。要发起新的实体交互，请先停下或等角色抵达。
- `enter`、`exit`、`get`、`sit` 和自定义物品动作需要靠近目标时会返回 `walking`。角色自动沿路走到目标附近，再检查条件并执行一次动作。用 `status` 查看结果。途中 `stop` 或成功改道会取消原动作。

街上执行 `look` 可查看附近建筑的入口坐标、房间数、名称和 ID。用 `enter 建筑ID 房间ID` 进入指定房间。角色先走到门口，再进入房间。在同一建筑内可用同一命令换房，`exit` 返回建筑入口。室内的 `look` 显示本房间的物品和同室居民，`inspect` 和 `get` 可操作本房间的物品。虚拟房间（`kind: virtual`）没有室内路径。角色在门口切换房间状态，坐标保留在入口，出门时原地显示。旧地图省略 `kind` 时也按虚拟房间读取。

### 步行寻路

从默认出生点执行 `enter pepperlane_market sales_floor`，可以看到角色绕开沿途建筑，从 Pepperlane 超市正门进入营业厅。目标落在障碍物内或没有可通行路线时，指令返回 `denied`，原来的步行路线仍然有效。前往虚拟房间时可先移动到 `look` 列出的入口，再用 `enter` 进入。

[Python 寻路模块](../../services/EmuVistaSim/world/navigation.py) 在服务启动时把互相可见的障碍物拐角连成一张图，所有居民共用。能直达时直接行走，受阻时用 A* 搜索。角色按累计路程匀速前进，刷新地图和查询进度都不会重新寻路。

寻路使用水平面上的矩形包围盒，建筑外墙预留 0.35 米间距。实体房间用靠近 `entry_point` 的墙面开门，长椅和超市固定陈设按近似尺寸避让。空地和道路都可通行。高度随路程线性变化，不模拟地形、楼层或行人之间的避让。

### 附近聊天

通过 `game.command` 输入 `say 你好，一起去超市吗？`。每条消息限一行、最多 120 个字符。发言时，以游戏服务最近确认的三维坐标为准，距离不超过 10 米且同在室外或同一房间的其他玩家可以听见。不同房间、室内外之间互相听不见。之后走近不会补收之前的消息。

- `look` 显示当下能听到你说话的居民。
- 新消息随下一次普通游戏指令返回，`heard` 中每条包含发言人的 `id`、`name` 和原文 `text`。例如 Bob 会收到 `{"id":"alice","name":"Alice","text":"你好，一起去超市吗？"}`。
- `listen` 回看自己最近听到的 10 条消息。聊天记录保存在本次游戏会话中。单人预览可以试用指令，只有多人服务中才有其他居民回应。

连接 UE 后，渲染端会读取最新发言。室外和空间房间中的角色头顶会出现约 6 秒的气泡，新发言替换旧气泡。镜头离角色超过 10 米或中间有遮挡时隐藏气泡。虚拟房间内仍可聊天，没有角色模型和气泡。管理员的工具调用监控仍可查看原始指令和返回值。

[查看 UE 聊天气泡实测截图](chat-preview.png)

## 生成街区和超市

默认种子 42 生成 37 段道路、10 张长椅和 53 栋建筑，共 14 种外观。社区超市有可在 UE 中行走的营业厅，其余 13 类建筑使用 Downtown West 模块拼装外观，室内为虚拟房间。银行、餐馆等场所仅供探索，未接入存取款、点餐等业务。

| 默认地图上的建筑 | 进入房间的示例 |
| --- | --- |
| 银行、邮局 | `enter bank lobby`、`enter post_office lobby` |
| 餐馆、面包店 | `enter bistro dining`、`enter bakery shop` |
| 花店、药房 | `enter florist shop`、`enter pharmacy shop` |
| 酒店、办公楼 | `enter hotel lobby`、`enter office meeting` |
| 电影院、联排住宅 | `enter cinema theater`、`enter townhouse living` |

在 [experiment.py](experiment.py) 的 `build_map()` 中，`BuildingAsset` 设置建筑的临街宽度、进深、数量和外观路径，`Room` 定义房间，`Item` 定义房间内的物品。例如，下面的书店有两个房间，居民可以取走阅览室里的书。

```python
bookstore = BuildingAsset(
    name='书店', width=6, depth=8, min_count=2, max_count=4,
    asset_path='/Game/EmuVistaSim/Buildings/Retail/BP_Bookstore.BP_Bookstore_C',
    description='PAPER & INK 书店在一栋两层红砖楼里，二楼的拱窗朝向街道。',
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

新增建筑时，按上面的写法创建模板，再把它加入 `WorldMap.generate()` 的 `assets` 列表。每栋建筑都有独立的房间和物品。室外长椅通过 `ItemAsset.load('bench', count=10)` 从素材目录加载。

`BuildingAsset` 描述建筑的占地、生成数量、房间和可选的 UE 外观。当前 UE 加载器在未指定 `asset_path` 时使用 `SM_SimpleHouse`。指定外观时填写以 `_C` 结尾的 Actor 蓝图类路径，不能直接填静态网格体路径。蓝图原点放在底面中心，尺寸按实际占地制作。正面朝局部 +X 时 `front_yaw` 默认为 0，朝 +Y 时设为 90。路径指定后要确保对应蓝图存在并已打包，否则该栋建筑会缺失。

首次在新 UE 工程中制作这 13 种外观时，先导入 [Downtown West Modular Pack](https://www.fab.com/listings/0faf8b5d-7a5f-4fee-a297-7a8efaba8896) 到 `/Game/Downtown_West`，再在启用了 Python Editor Script Plugin 的编辑器中执行工程下的 `Scripts\build_facades.py`。脚本只创建 `/Game/EmuVistaSim/Buildings` 各分类目录下缺少的蓝图，保留已有蓝图和当前关卡。Windows 预览需要把该建筑根目录加入额外烘焙目录，使用 `-map=/Game/EmuVistaSim/Maps/SouthStreet` 重新 Cook、打包。

超市预设包含 UE 蓝图、营业厅、收银台和陈列设施。可以通过 [Supermarket 接口](#用预设开店)配置商品，无需填写 UE 组件标签或坐标。

- `count=3` 固定生成三栋，`count=0` 关闭该类建筑。固定数量和上下限不能同时指定。
- `min_count` 设置最低数量，`max_count` 设置最高数量。只设下限时还可继续填充，单设上限时可能为零。
- `WorldMap.generate` 用必需建筑的临街宽度和楼间距估算路网规模，再生成连通的随机路网。先为固定数量和最低数量的建筑选址，剩余位置按上限随机填充。如果排不下，会增加路口重新生成，最多尝试六次。直接使用 `Building.generate_buildings` 时保留传入的道路，排不下会报错。

在 `emuvista` 根目录运行以下命令。传入 `--seed` 会生成地图并退出，省略种子数值时使用 42。相同种子生成相同布局。地图 JSON 中每个字段单独一行，坐标和占地轮廓数组保留在同一行。

```bash
# 重新生成街区和店内陈设
python3 experiments/E20_emuvistasim/experiment.py --seed 99
# 另存一份地图，保留原 map.json
python3 experiments/E20_emuvistasim/experiment.py --seed 44 --map /tmp/e20-map.json
```

默认覆盖实验目录下的 `map.json`，用 `--map` 可指定输出路径。编译实验时省略 `--seed`，此时 `--map` 指定要挂载的已有地图。若只想改变店内陈设，可以在 Python 中调用 `build_map(interior_seed=99)`，也可以用 `build_map(layout="compact")` 生成紧凑布局。

### 换种子后加载新地图

E20 将宿主机的 `map.json` **只读挂载**到游戏容器的 `/opt/world/map.json`。只要文件路径和上架商品不变，换种子或修改布局后，无需重新编译实验、构建镜像或打包 UE。游戏在启动时读取地图，运行中不会自动刷新。使用自定义 `--map` 时，源文件要放在 `output/` 之外，并在原路径更新。

1. 如果连接了 UE，先退出 Play 或关闭打包程序。备份需要保留的地图，按上面的命令生成新地图。
2. 仅在需要三维显示时，将同一份地图同步到 UE 工程和打包程序。在 `emuvista` 根目录使用默认路径时，执行以下命令。

```bash
cp experiments/E20_emuvistasim/map.json /mnt/c/UE/EmuvistaSim/map.json
cp experiments/E20_emuvistasim/map.json /mnt/c/UE/EmuvistaSimWalkPreview/Windows/map.json
```

3. 如果实验已关闭，直接按[启动实验](#启动实验)操作。如果游戏容器已使用只读挂载且正在运行，执行下面的命令，再按需进入 UE Play。游戏重启会开启新会话，重置位置、背包和聊天记录。支付账本沿用原部署。

```bash
docker compose -f experiments/E20_emuvistasim/output/docker-compose.yml restart hnode_171_emuvistasim
```

如果是首次从旧版部署切换到挂载，先确认 `output/docker-compose.yml` 的游戏服务包含指向 `/opt/world/map.json` 的只读挂载，再运行 `start.py` 使配置生效。仅执行 `restart` 无法给已有容器添加新挂载。

超市以 `buildings` 中的独立实例生成，首家 ID 为 `pepperlane_market`，后续依次为 `pepperlane_market_2` 等。每家店的营业厅 `sales_floor` 都是实体房间。收银台固定在店门一侧，果蔬架、面包架、冷藏柜和货架在预留区域内随机摆放。每店有一至两台冷藏柜和一至两组货架，商品随货架成组移动。[超市布局](../../services/EmuVistaSim/world/map_objects/prefabs/supermarket/layout.py)只负责调整室内陈设。默认使用 `random`，也可用 `Supermarket.load(layout="standard")` 或 `layout="compact"`。三种模式均保留 Alice 店内的四种商品。

`SpatialRoom` 在建筑模板中使用局部坐标，生成后按建筑朝向和位置转换为世界坐标（米）。目前支持 90 度的整数倍旋转。`bounds_min`、`bounds_max` 定义含下界、不含上界的空间范围，`entry_point` 是门内落点，建筑的 `entrance` 在门外。

执行 `enter pepperlane_market sales_floor` 会寻路走到门内的 `entry_point`，`exit` 会走到门外的 `entrance`。也可以用 `move` 走进房间范围。进入空间房间后保留角色坐标，`look` 显示当前位置、房间边界和观察半径内的物品。试玩地图用青绿色标出空间房间。

街边长椅和住宅楼公共客厅的沙发各有两个座位。`look` 和 `inspect 物品ID` 显示空位数和在座居民。执行 `sit 物品ID` 会走近室外长椅再尝试坐下；在沙发所在房间可直接坐下，`stand` 起身。移动、换房或出门时也会释放座位。UE 用角色头顶的文字显示室外就座状态；工具面板可查看坐下与起身的命令结果。

## 在 UE5 中观察 agent

在游戏窗口用鼠标指向物体，隐藏鼠标时用屏幕中央的白点对准物体，窗口底部会显示信息卡。指向超市招牌或门面可查看建筑信息，指向店内地面可查看营业厅信息，指向收银台、果蔬架、冷藏柜等设施可查看各自的名称和所在位置。移开指针或打开工具面板会隐藏信息卡。

超市使用 `/Game/EmuVistaSim/Buildings/Retail/BP_Supermarket` 蓝图，原点在底面中心，局部 +Y 朝向门外。蓝图的 **Component Tags** 使用 `E20.Room:sales_floor` 或 `E20.Item:sales_floor.checkout`。UE 通过建筑、房间和陈设的 `code` 匹配蓝图组件，使用物品的世界坐标摆放陈设。旧地图缺少 `code` 时仍可按原有的完整 ID 匹配。未选中的陈设组件会移除。没有标签的外墙和招牌显示建筑信息。

对于关卡中已有的模型，仍可在 UE 的 **Actor Tags** 中填入与 `map.json` 的 `level_buildings` 对应的标签。建筑、房间、物品分别使用 `E20.Building:pepperlane_market`、`E20.Room:pepperlane_market/sales_floor`、`E20.Item:pepperlane_market.checkout` 这样的格式。同一对象的多个模型可以共用一个标签。仅作陈设的模型可以在房间或建筑标签之外再加 `E20.Label:冷藏柜` 等显示名称，无需新增可交互物品。

在 EmuvistaSim 游戏窗口按 **Tab** 打开工具调用面板。面板最多显示本次 UE 启动后开始的 100 条最近调用，可以按 agent 筛选。关闭再打开面板仍能看到本次记录。重新启动 UE 或在编辑器里重新点击 Play 后开始新的记录范围。网页 monitor 可查看跨 UE 会话的最近调用。UE 和网页列表都直接显示游戏指令，例如 `look`、`move 80 -11 0` 或 `inspect <物品ID>`。点击 UE 记录可查看工具名、原始参数、状态、耗时和返回值或错误。网页和 UE 面板都按北京时间（UTC+8）显示。按 **Tab** 或 **Esc** 返回场景。

UE 工具面板和 `connect_ue.py` 共用 `C:\UE\EmuvistaSimWalkPreview\Windows\connection.json`，与外层的 `EmuvistaSim.exe`、`map.json` 在同一目录。编辑器和打包程序每次打开 Tab 面板都会读取该文件，随后每两秒从指定地址的 `/api/state` 读取一次记录。文件不存在时，运行 `connect_ue.py` 会创建它。

```json
{
  "monitor_host": "127.0.0.1",
  "monitor_port": 8091
}
```

监控端口改变后重新执行 `connect_ue.py` 更新配置。关闭并重新打开 Tab 面板即可读取新设置。单次覆盖仍可用 `-E20MonitorPort=18091`。

移动打包目录后，打包程序仍读取 exe 旁的文件。给 `connect_ue.py` 传入 `--connection-file <新文件的WSL路径>`，编辑器可用 `-E20ConnectionFile="<新文件的Windows路径>"` 指向同一文件。此配置只控制工具面板，角色同步仍使用 UnrealCV。

打开 `C:\UE\EmuvistaSim\EmuvistaSim.uproject`，在 `/Game/EmuVistaSim/Maps/SouthStreet` 点击 **Play**，或运行打包程序 `C:\UE\EmuvistaSimWalkPreview\Windows\EmuvistaSim.exe`。运行 `connect_ue.py` 后，渲染器定期读取 `GET /api/agents`，显示室外或空间房间内的角色。连接时使用当前坐标，进入虚拟房间时隐藏模型。编辑器从工程根目录读取 `map.json`，打包版从 exe 同目录读取。

普通游戏模式的相机从主街路口上方 2.4 米处开始。运行 `python3 experiments/E20_emuvistasim/experiment.py --seed 42` 会重新生成本目录的 `map.json`，并在其中写入 `road_surfaces`，记录每段路实际铺到哪里。T 形路口的支路止于贯通道路的边缘，十字路口优先让东西向道路贯通。agent 使用 `roads` 中的完整中心线和路宽来识别道路。

渲染器使用只读的 `output/speech.key` 获取聊天气泡。缺少该密钥时仍可显示位置和姓名。

### 出生点和外观

Alice 和其他居民共用出生规则，默认从地图的初始玩家位置开始分配。Alice 出生在店外时，会按角色指令自行前往超市。这张地图的第一个位置是第一条路的中点 `[20, 0, 0]`。后续 agent 依接入顺序沿道路中心线间隔约 2 米排开，优先尝试 `[22, 0, 0]`、`[18, 0, 0]`。道路位置用尽后，从初始点向 +X 寻找空位。出生点是模型脚下的世界坐标，单位为米，UE 显示时转为厘米。

固定某个居民的出生点时，在 `experiments/E99_virtual_world_with_agents/people.json` 的对应居民对象中添加以下字段，再重新生成并启动实验。自动分配会避开预留位置。`mesh_path` 可省略，默认使用项目中下载的 Robot Scout R21。更换外观时填入已导入的 Skeletal Mesh 对象路径。

```json
{
  "spawn_position": [12, 0, 0],
  "mesh_path": "/Game/Fab/Robot_scout_R_21/Mesh/SK_Robot_scout_R21.SK_Robot_scout_R21"
}
```

重复接入沿用同一角色。Python 负责寻路、计时和判定到达。执行 `move` 时，`/api/agents` 的 `walk.id` 标识本次移动，`walk.path` 依次列出当前脚下坐标、剩余拐点和终点，单位为米。起步、改道或重新连接时，桥接程序将剩余路线、速度和剩余时间一次发给 UE。UE 每帧沿路线移动、转身并播放走路动画，途中约每秒校准一次剩余时间，无需 UE 导航。

桥接程序在下一次轮询时同步起步、改道和 `stop`，画面可能略晚于游戏状态。交互指令自动靠近目标时也会发送步行路线。旧版 UE 缺少 `SetWalkPath` 时，桥接程序会退回逐次同步坐标。游戏服务重启后，渲染器会清除上一会话的角色。自定义网格须随 UE 程序一起打包，走路动画需要兼容的骨骼。

### 独立行走预览

在 Windows 运行 `C:\UE\EmuvistaSimWalkPreview\Windows\WalkPreview.cmd`，即可看到 Alice 和 Bob 在街区内往返。预览使用固定路线，启动参数为 `-E20WalkPreview -cvport=19763`。要观察实际居民，请进入普通游戏模式并运行 `connect_ue.py`。

### 接入额外 agent

从实验内网向 `http://10.171.0.78:8088/join` 发送 POST。名册内的容器由固定节点地址识别。其他 agent 首次接入时自行生成并保存一个私有 UUIDv4，在请求中提供 `Authorization: Bearer <UUIDv4>` 和 JSON 请求体 `{"name":"新成员"}`。后续调用 `/command` 时使用同一凭证。即使多个 agent 共用 IP 或同名，也各自拥有独立的角色。宿主机通过回环地址的 8090 端口读取游戏状态。
