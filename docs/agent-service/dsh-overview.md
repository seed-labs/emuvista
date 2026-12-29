# DeepSeek Harness · SDK 默认架构

Linux · [0.2.3-alpha.4](https://www.npmjs.com/package/@deepseek-ai/dsh-sdk-client/v/0.2.3-alpha.4) · [基础配置](https://cdn.jsdelivr.net/npm/@deepseek-ai/dsh-base@0.2.3-alpha.4/cordis.patch.yml) · [SDK 配置](https://cdn.jsdelivr.net/npm/@deepseek-ai/dsh-sdk-app@0.2.3-alpha.4/cordis.patch.yml) · [Agent Loop](https://cdn.jsdelivr.net/npm/@deepseek-ai/dsh-agent-loop@0.2.3-alpha.4/README.zh.md)

**图例**　🟦 可换 · 替换默认实现　🟩 扩展 · 通过插件添加能力　🟨 钩子 · 在指定时机介入处理　⬜ 常规模块 · 图中未标注扩展点

**共享服务层**　所有模块共享 [Cordis](https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/cordis-tutorial/03-services.zh.md)，通过它注册服务、使用其他模块提供的服务或订阅事件。

**问答虚线**　工具通过 SDK 向外部用户提问，SDK 将用户答复交回工具。

**决策循环内**　实线表示执行顺序，虚线表示数据流。Inbox 消息直接进入 `pre-step`，与动态上下文汇合。构建模型请求时，Agent Loop 从 Session 读取模型可见历史。

```mermaid
%%{init: {"flowchart": {"nodeSpacing": 36, "rankSpacing": 36, "padding": 10}}}%%
flowchart TB
    subgraph platform["Cordis · 共享服务层"]
        direction LR
        config["扩展 · 配置与插件管理"] --> scope["共享与单 Agent 作用域"]
        scope --> services["服务注册与依赖注入<br/>运行时检查、事件与钩子<br/>通用存储"]
    end

    subgraph modules["DSH · 功能模块"]
        direction TB
        subgraph decision["Agent Loop · 决策循环"]
            direction LR
            claim["领取 Inbox 消息<br/>选定模型与工具"] -->|模型与工具| prompt["扩展 · 提示词组装"]
            claim -.->|Inbox 消息| check["① pre-step<br/>检查或补充本步消息"]
            prompt -.->|动态上下文| check
            check -->|通过| request["② request<br/>官方不推荐使用"]
            check -->|拒绝| done
            request --> commit["刷新上下文<br/>提交本步输入"]
            commit --> dispatch["读取可见历史<br/>构建并发送模型请求"]
            prompt -.->|系统指令更新| commit
            prompt -.->|工具定义| dispatch
            check -.->|已接纳的消息| commit
            dispatch -->|失败| retry["③ request-error<br/>判断是否重试"]
            retry -->|重试| request
            dispatch -->|工具结果或新输入| claim
            dispatch -->|准备结束且 next-step 为空| stop["④ turn-stopping<br/>可追加输入"]
            stop -->|追加后继续| claim
            stop -->|未追加| done(["结束本轮"])
        end

        subgraph model["模型调用"]
            direction TB
            creds["账号、授权与凭据"] --> adapter["可换 · 模型适配器<br/>DeepSeek"]
            route["模型选择与重试"] --> adapter
            adapter -->|流式响应| response["文本或工具调用<br/>Token 统计"]
        end

        subgraph tools["工具与协作"]
            direction TB
            reg["可换 · 原生工具注册表<br/>分派、并发、取消"] --> guard["钩子 · 权限与审批<br/>超时与重复调用提醒"]
            guard --> skill["原生工具 · skill<br/>按名称加载指令"]
            guard --> builtin["扩展 · 内置工具"]
            guard --> team["扩展 · 协作工具<br/>子 Agent · PTC 工作流"]
            guard --> external["扩展 · MCP<br/>服务管理与资源"]
            builtin --> control["Todo · 目标 · 提醒"]
            builtin --> actions["文件 · 命令 · 网页 · Office"]
        end

        subgraph skills["Skill · 发现与加载"]
            direction TB
            files["扩展 · Skill Filesystem<br/>发现并监听本地 Skill"] --> registry["Skill Registry<br/>合并来源 · 解析同名项"]
            registry --> provider["dsh-tool-skill"]
            provider -->|列出| catalog["Skill 目录<br/>名称与描述"]
            provider -->|按需加载| body["Skill 正文<br/>指令与资源路径"]
        end

        subgraph device["工作区与执行环境"]
            direction TB
            space["工作目录<br/>附件、上传与交付"] --> sandbox["可换 · 沙箱<br/>文件与命令隔离"]
            sandbox --> jobs["可换 · 本地进程<br/>Bash、后台任务"]
        end

        subgraph mem["会话与记忆"]
            direction TB
            disk[("默认 JSONL<br/>可换为 SQLite")] -->|回放| log["Session · 事件日志<br/>消息、调用、结果"]
            log -->|保存| disk
            log -->|按事件类型和压缩记录生成| history["模型可见历史"]
            history -->|按需压缩| compact["可换 · 上下文压缩<br/>摘要、工具结果裁剪、图片卸载"]
            compact -->|经 Session 更新| history
            compact -->|记录压缩结果| log
            log --> views["状态投影与缓存<br/>目标、待办、会话统计"]
            log -.-> watch["观测 · 会话事件<br/>反馈遥测"]
        end

        subgraph input["接入与唤醒"]
            direction TB
            sdk["SDK · JSON-RPC<br/>命令、问答、操作卡片"] --> inbox
            timer["扩展 · Schedule<br/>定时提醒"] -->|到期| inbox
            goal["扩展 · Goal<br/>目标续行"] -->|空闲且允许续行| inbox
            inbox["Inbox · 原生收件箱<br/>next-turn · next-step"]
        end

        input -->|Inbox 消息| decision
        decision -->|运行状态| input
        decision -->|模型请求| model
        model -->|流式回复| decision
        decision -->|调用工具| tools
        tools -->|工具结果| decision
        tools -->|工具调用与结果| log
        decision -->|写入输入与回复| log
        history -->|构建请求时读取最新历史| decision
        views -->|Goal 续行判断、客户端状态更新| input
        decision -->|检查 Skill 目录| skills
        skills -->|目录更新| decision
        tools -->|按名称查询 Skill| skills
        skills -->|技能正文| tools
        tools -->|本地操作| device
        device -->|执行结果| tools
        input -.->|用户答复| tools
        tools -.->|向用户提问| input
        tools -->|提醒与目标| input

    end
    platform -.->|共享服务与插件扩展| modules
    style modules fill:#fff,stroke:#a2b1c3,stroke-dasharray:5 4,color:#193554

    classDef replace fill:#e2f0ff,stroke:#3676b1,color:#124571
    classDef add fill:#def6eb,stroke:#358466,color:#104735
    classDef hook fill:#fff1d6,stroke:#b68127,color:#694410
    classDef unit fill:#fff,stroke:#9caac0,color:#213552
    class adapter,reg,sandbox,jobs,disk,compact replace
    class config,timer,goal,prompt,files,builtin,team,external add
    class check,request,retry,stop,guard hook
    class skill,registry,provider,catalog,body,sdk,inbox,scope,services,claim,commit,dispatch,done,creds,route,response,space,log,history,views,control,actions,watch unit
    style input fill:#f7f9fc,stroke:#a2b1c3,color:#193554
    style decision fill:#e2f0ff,stroke:#3676b1,stroke-width:2px,color:#124571
    style model fill:#f7f9fc,stroke:#a2b1c3,color:#193554
    style skills fill:#f7f9fc,stroke:#a2b1c3,color:#193554
    style tools fill:#f7f9fc,stroke:#a2b1c3,color:#193554
    style mem fill:#f7f9fc,stroke:#a2b1c3,color:#193554
    style device fill:#f7f9fc,stroke:#a2b1c3,color:#193554
    style platform fill:#f7f9fc,stroke:#a2b1c3,color:#193554
```

## 一、接入与唤醒

**什么会唤醒 Agent？** 外部消息、到期提醒和目标续行都可以向会话的 Inbox 投递消息。

| 模块 | 职责 | 运行细节 | 可扩展范围 |
| --- | --- | --- | --- |
| [SDK / JSON-RPC](https://github.com/deepseek-ai/deepseek-harness/tree/master/packages/bundle/sdk-app) | 接收输入、转发状态 | SDK 将输入发给指定会话，并向外部程序转发 Agent Loop 的状态变化。 | 外部程序可选择目标会话、发送消息并订阅状态。 |
| [Schedule](https://github.com/deepseek-ai/deepseek-harness/tree/master/packages/schedule/schedule) | 到期后向 Inbox 投递提醒 | 相对延时从任务创建时算起，指定时刻按任务时区或 UTC 偏移量换算。[定时器](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/schedule/schedule/src/time-source.ts)按系统时间安排下一次检查，等待期间仍能处理消息。 | 插件可向已有活动任务[追加投递](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/schedule/schedule/README.zh.md#source-delivery)、监听任务变更、接管已有会话的激活。内部时钟没有公开替换接口。 |
| [Goal](https://cdn.jsdelivr.net/npm/@deepseek-ai/dsh-goal-round-driver@0.2.3-alpha.4/README.zh.md) | 推进未完成的目标 | Agent 空闲、目标仍在进行、允许续行且有剩余轮次时，才发起下一轮。 | 自动续行由独立插件提供，可单独停用，保留目标管理。 |
| [Inbox](https://github.com/deepseek-ai/deepseek-harness/tree/master/packages/core/agent-loop) | 统一接收消息 | 投递方式决定消息进入下一步还是下一轮，以及是否唤醒空闲的 Agent。 | 插件可监听消息入队，在 Agent Loop 开始下一步前筛选输入。 |

**时钟与定时器**　Linux 容器默认与所在的 [Linux 宿主机共享实时时钟](https://man7.org/linux/man-pages/man7/time_namespaces.7.html)。使用 [Docker Desktop](https://docs.docker.com/desktop/features/networking/) 时，这台宿主机是 Linux 虚拟机。时区可以不同，时间流速相同。Schedule 用 `Date.now()` 读取当前时刻，用 [`setTimeout()`](https://nodejs.org/api/timers.html#settimeoutcallback-delay-args) 安排到期检查。只改变模型看到的时间，提醒不会随之加速。

**外部控制**　JavaScript 或 Python 程序通过 [官方 SDK](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/sdk/client/README.md) 启动 DSH、选择会话并提交输入。启动 DSH 进程和唤醒 Agent 是两个操作，同一进程可以处理多轮输入。

**内部协作**　Agent Loop 从 Inbox 取出消息，结合会话历史请求模型。模型可以调用工具设置提醒、更新目标，工具结果会写回会话。

**状态反馈**　[Agent Loop](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/core/agent-loop/src/agent.ts) 维护 `running` 和 `idle` 两种运行状态。状态反馈不进入 Inbox，三个模块各自使用它。

- [SDK](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/sdk/server/src/server.ts) 将 `agent/status` 事件转为 `session.status` 通知，发给外部程序。
- [Schedule](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/schedule/schedule/src/runtime.ts) 向复用的会话投递提醒后，等待 Agent 空闲，再允许同一任务继续投递。
- [Goal Round Driver](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/goal/goal-round-driver/README.zh.md) 在 Agent 空闲时检查目标状态和剩余轮数，决定是否自动续行。

### Agent 如何给自己设置提醒？

DSH 使用官方 `sdk` 配置启动时会自动注册[日程工具](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/schedule/tool-schedule/README.zh.md)，无需额外安装 Skill。模型看到可用工具及其说明后，可以根据当前对话决定何时调用。DSH 负责执行，到期后把提醒送回会话。

默认的日程工具指引要求明确授权。自定义 Cordis 插件可向 [`system-prompt` 模块](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/core/system-prompt/README.zh.md)注册标记为 `complete: true` 的提示词段，覆盖整套系统提示词，明确允许 Agent 自主管理提醒。无需修改负责调度和投递的 `Schedule` 模块，工具的运行权限仍由框架控制。

### 外部事件如何进入 Inbox？

EmuVista 的应用通知统一走 SDK。DSH 还支持给已有日程追加消息，仅在需要沿用该任务的投递目标时使用。

| 方式 | 投递路径 | 示例 |
| --- | --- | --- |
| 独立通知 | 外部程序通过 SDK / JSON-RPC 指定会话，无需定时任务。 | 收到微信消息后，客户端把通知直接发给 Alice 的会话。 |
| 给已有任务追加消息 | DSH 插件调用 [`schedule.submit()`](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/schedule/schedule/README.zh.md#source-delivery)，由 Schedule 按已启用任务的设置投递。 | Alice 设了每天上午 9 点查价的提醒。下午 3 点，插件发现商品降价，立即追加通知。第二天上午 9 点仍会照常提醒。 |

### 如何监听日程变化？

Alice 创建、修改或取消查价提醒时，插件收到 `schedule/changed` 事件，重新读取日程列表并更新 Monitor。这个事件本身不会唤醒 Agent。

### 如何让提醒和模型感知的时间同步变速？（设计提案）

**模型看到的时间和提醒到期的时间应由同一个时钟决定。** [Cordis 已支持服务注册和依赖注入](https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/cordis-tutorial/03-services.md)，但当前 DSH 的 [Schedule 在内部管理定时器](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/schedule/schedule/README.zh.md)，仅加载插件还无法替换它的时钟。

| 层级 | 职责 |
| --- | --- |
| Cordis（已有） | 在 DSH 进程的共享作用域中注册服务，供声明了依赖的模块使用。 |
| DSH（需改源码） | 定义共享的 `Clock` 接口，默认使用系统时钟。让 Schedule 通过它读取时间、设置定时器，让 Time Context 通过它获取提供给模型的时间。 |
| EmuVista（拟新增插件） | 通过 `dsh.yml` 选择 `clock.mjs` 作为 `Clock` 的实现。插件连接仿真世界的 ClockServer，在变速、暂停或恢复时重新安排唤醒，保留原定的仿真时间。 |

Schedule 继续管理任务和投递提醒。网络超时、模型请求重试仍按真实时间计算。

### Agent 如何决定何时接收通知？（设计提案）

**每个 Agent 都有自己的 Inbox，由 Agent Loop 管理。** 外部应用通过 SDK / JSON-RPC 向指定会话发送通知。定时提醒由 Schedule 自行计时、到期投递。两条路径与 Goal 续行共用同一个 Inbox。

**在消息入队前选择投递方式。** 实线表示消息路径，虚线表示注意力状态的设置与读取。Attention 插件只保存偏好，SDK 服务端根据偏好为每条应用通知选择队列和唤醒方式。

```mermaid
%%{init: {"flowchart": {"nodeSpacing": 32, "rankSpacing": 50, "padding": 11}}}%%
flowchart TB
    apps["外部应用通知"] --> sdk["SDK / JSON-RPC<br/>指定目标会话"]
    sdk --> route["SDK 通知入口（拟新增）<br/>先判断紧急程度，再看状态"]

    timer["Schedule · 闹钟"] --> steer
    route -->|休息或勿扰| inject["inject · 不唤醒"]
    route -->|活跃或紧急通知| steer["steer · 空闲时唤醒"]
    route -->|专注| followup["followup · 空闲时唤醒"]
    goal["Goal Round Driver"] -->|目标续行| followup

    subgraph inbox["Inbox · 原生双队列"]
        step["next-step · 下一步"]
        turn["next-turn · 下一轮"]
    end
    inject --> step
    steer --> step
    followup --> turn
    step -->|每步取出全部| loop["Agent Loop<br/>决策与执行"]
    turn -->|每轮取出一条| loop
    attention["Attention 插件（拟新增）<br/>保存每个 Agent 的状态"] -.->|提供当前状态| route
    loop -.->|set_attention| attention

    classDef base fill:#fff,stroke:#9caac0,color:#213552
    classDef add fill:#def6eb,stroke:#358466,color:#104735
    classDef replace fill:#e2f0ff,stroke:#3676b1,color:#124571
    classDef hook fill:#fff1d6,stroke:#b68127,color:#694410
    class apps,sdk,step,turn,inject,steer,followup base
    class attention,timer,goal add
    class loop replace
    class route hook
    style inbox fill:#eef4ff,stroke:#3676b1,stroke-width:2px,color:#124571
```

**原生行为**　[SDK 普通输入](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/sdk/server/src/server.ts)、[Schedule 到期提醒](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/schedule/schedule/src/runtime.ts)和 [Goal 续行](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/goal/goal-round-driver/src/index.ts)默认都通过 `followup` 入队。投递方选择队列和是否唤醒，[Agent Loop](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/core/agent-loop/README.zh.md) 在每轮开始时取出一条 `next-turn` 和全部 `next-step` 消息，轮内每一步只取出全部 `next-step` 消息。

**外部通知（拟新增）**　Agent 通过 `set_attention` 设置偏好。SDK 服务端需要新增通知入口，紧急通知一律走 `steer`，普通通知按下表选择 [DSH 原生投递方式](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/core/agent/README.zh.md)。普通用户指令保持原行为。

| 注意力状态 | 投递方式 | 进入队列 | 空闲时是否唤醒 | 忙碌时何时读取 |
| --- | --- | --- | --- | --- |
| 活跃（Available） | `steer` | `next-step` | 是 | 当前步骤结束后 |
| 专注（Focus） | `followup` | `next-turn` | 是 | 当前轮结束后，按顺序逐轮读取 |
| 休息或勿扰（Rest） | `inject` | `next-step` | 否 | 当前步骤结束后 |

**为什么三种方式只需要两个队列？** `steer` 和 `inject` 都进入 `next-step`，区别在于是否唤醒空闲的 Agent。切换到 Rest 不会中断当前活动，只有在 Agent 已经空闲时，静默消息才会等到下次唤醒再被读取。

**闹钟（拟调整）**　Schedule 的所有到期提醒统一走 `steer`，不受 Attention 状态影响。Agent 空闲时会被唤醒，忙碌时在下一步看到提醒。

## 二、决策与执行循环（Agent Loop）

总图中蓝色外框标出的整个循环由 [Agent Loop](https://cdn.jsdelivr.net/npm/@deepseek-ai/dsh-agent-loop@0.2.3-alpha.4/README.zh.md) 控制。默认实现采用 [ReAct](https://react-lm.github.io/)。LLM 根据上下文选择行动，Agent Loop 安排工具执行、将结果交给模型，并控制何时继续或结束。替换循环时，仍可复用模型、工具和会话服务。

### 提示词组装（System Prompt）

下图展开总图中的[提示词组装](https://cdn.jsdelivr.net/npm/@deepseek-ai/dsh-system-prompt@0.2.3-alpha.4/README.zh.md)过程。黄色钩子在组装过程中触发，组装完成后才进入 Agent Loop 的 ① `pre-step`。

```mermaid
flowchart LR
    identity["框架身份与 SDK 角色"] --> collect
    guidance["工具使用指导"] --> collect
    custom["插件提供的提示词段"] --> collect
    context["动态上下文与模板变量"] --> collect

    collect["1. 收集"] --> sortSections["2. 排序与求值"]
    sortSections --> assembleHook["3. 插件介入<br/>system-prompt/assemble"]
    assembleHook --> render["4. 确定最终内容"]
    subgraph assembly["本步组装结果"]
        system["系统指令 · 有序文本段"]
        snapshot["动态上下文 · 可刷新"]
        schemas["工具定义<br/>名称、用途与参数"]
    end
    render --> system
    render --> snapshot
    tools["本步可用工具"] -->|单独整理| schemas

    classDef unit fill:#fff,stroke:#9caac0,color:#213552
    class identity,guidance,custom,context,tools,system,snapshot,schemas unit
    classDef prepare fill:#def6eb,stroke:#358466,color:#104735
    class collect,sortSections,render prepare
    style assembleHook fill:#fff1d6,stroke:#b68127,color:#694410
    style assembly fill:#f7f9fc,stroke:#a2b1c3,color:#193554
```

1. **收集**当前 Agent 可见的提示词段、动态上下文和变量。同名提示词段优先采用离当前 Agent 最近的定义。
2. 按 `order` 从小到大**排列各段**，遇到动态正文就调用相应函数，取得本步文本。
3. 通过 [`system-prompt/assemble`](https://cdn.jsdelivr.net/npm/@deepseek-ai/dsh-system-prompt@0.2.3-alpha.4/src/index.ts) 让**插件依次调整**提示词段、上下文和变量。工具定义单独整理，不经过这个钩子。
4. 将调整后的提示词段重新排序，替换 `{{model}}` 等变量，**生成有序文本块**。

#### 插件如何提供提示词段？

DSH 用 [`PromptSection`](https://cdn.jsdelivr.net/npm/@deepseek-ai/dsh-system-prompt@0.2.3-alpha.4/src/index.ts) 规定提示词段的结构，正文可以用自然语言编写。下面的 [Cordis 插件](https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/cordis-tutorial/03-services.zh.md) 给当前作用域内的 Agent 增加一条通用指令。

```js
export const inject = ['systemPrompt']

export function apply(ctx) {
  ctx.systemPrompt.section({
    name: 'emuvista:currency',
    order: 100,
    text: 'When quoting a price, include its currency.',
  })
}
```

插件加载时注册一次。每次组装时，DSH 选择当前 Agent 可见的提示词段，按顺序组合正文。

| 必填字段 | 含义 |
| --- | --- |
| `name` | 这段指令的稳定标识。同名时，更靠近当前 Agent 的作用域优先。 |
| `order` | 排列位置，数字小的在前。示例中的 `100` 位于 SDK 角色前缀（`0`）和 Bash 指导（`1000`）之间。 |
| `text` | 提示词正文。可以是固定字符串，也可以是组装时根据上下文返回字符串的函数。 |

默认只补充一段。设置 `complete: true` 时，该段独占系统提示词，同一作用域内同时生效的完整提示词只能有一份。

#### 工具使用指导

部分内置工具会向系统指令提供使用建议，多个工具可以共用一段指导。工具本身由工具注册表提供。[Linux 基础配置](https://cdn.jsdelivr.net/npm/@deepseek-ai/dsh-base@0.2.3-alpha.4/cordis.patch.yml)和 [SDK 配置](https://cdn.jsdelivr.net/npm/@deepseek-ai/dsh-sdk-app@0.2.3-alpha.4/cordis.patch.yml)中常见的默认工具如下，实际可见范围取决于会话和运行环境。

| 类别 | 工具名 |
| --- | --- |
| 文件与搜索 | `read`、`read_image`、`write`、`edit`、`apply_patch`、`glob`、`grep` |
| 命令与后台任务 | `bash`、`job_list`、`job_output`、`job_kill` |
| 网页 | `web_search`、`web_fetch` |
| 待办与目标 | `todo_write`、`get_goal`、`create_goal`、`update_goal` |
| 日程 | `schedule_create`、`schedule_list`、`schedule_view`、`schedule_edit` |
| 协作与工作流 | `subagent`、`subagent_fork`、`list_agents`、`send_message`、`wait_agent`、`workflow` |
| 技能与插件 | `skill`、`plugin_manager`、`cordis_inspect` |
| 用户交互与交付 | `ask_user_question`、`present` |
| 文档处理 | `document_render`、`document_convert`、`document_recalculate` |

#### 动态上下文（Runtime Context）

图中的「动态上下文」是当前会话的运行环境快照。DSH [为内置插件预留了七类位置](https://cdn.jsdelivr.net/npm/@deepseek-ai/dsh-system-prompt@0.2.3-alpha.4/src/index.ts)，按下表顺序组装。前四类在默认 SDK 会话中常见，后三类取决于额外插件。

| 类别 | 模型能看到什么 | 何时出现 |
| --- | --- | --- |
| 工作目录 | 当前会话的工作目录绝对路径，供模型解析相对路径。 | 默认提供，切换目录后更新。 |
| 文件沙箱 | 当前文件读写权限、可写工作区和额外可写目录（如有）。 | 默认 `workspace-write`，随权限变化更新。 |
| 审批策略 | 能否请求授权。默认 `ask` 允许询问，无人可审批时拒绝。 | 默认提供。 |
| Agent 身份与委派 | 自己的协作名称、是否为根 Agent、如何联系其他 Agent。子 Agent 还会看到委派者、根 Agent、权限限制和汇报方式。 | 根 Agent 也有身份信息。达到委派深度上限时，另行提示不能继续委派。 |
| Harness 源码 | 当前 DSH 源码所在的本地目录。 | 启用 Harness 开发上下文插件时。 |
| Web 界面 | 当前 DSH Web 界面的访问地址。 | 启用同一开发插件且有 Web 界面时。 |
| 插件命令行工具 | 插件提供的命令及其可执行文件路径。 | 插件注册相应命令并就绪后。 |

**如何更新？** Agent Loop 在 `pre-step` 后、提交本步输入前再次核对运行环境。首次有内容、内容发生变化或旧快照被压缩移除时，才将[最新快照](https://cdn.jsdelivr.net/npm/@deepseek-ai/dsh-agent-loop@0.2.3-alpha.4/src/runtime-context.ts)作为一条带 `<system-reminder>` 标记的 `user` 消息写入会话。内容未变且旧快照仍可见时，不重复追加。

**哪些内容另行加入？** 当前时间、项目指令和 Skill 目录由各自的插件在 `pre-step` 阶段按需补充。Inbox 消息单独进入这一步。DSH 也不会自动把全部环境变量发给模型。

#### 本步可用工具（ToolStep）

每个 Step 开始前，Agent Loop 从[工具注册表](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/core/tools/README.zh.md#per-agent-tools)获取当前 Agent 可用的工具，通过模型请求的 `tools` 字段发送工具名称、用途和参数说明（参数名、类型、必填项等）。工具的执行代码留在 DSH 中，模型只需返回要调用的工具名和参数值。

#### EmuVista 可以替换或补充哪些内容？

以下是针对 [SDK 默认配置](https://cdn.jsdelivr.net/npm/@deepseek-ai/dsh-sdk-app@0.2.3-alpha.4/cordis.patch.yml) 的设计建议。

| DSH 默认内容 | EmuVista 的处理方式 |
| --- | --- |
| 框架身份与编程助手角色 | **替换**。用 `includeHarnessIdentity: false` 关闭框架自我介绍，把 `personaPrefix` 中的编程助手角色改成虚拟居民。 |
| 插件提示词段 | **按居民补充**。从 AgentSoul 画像中选取姓名、职业、长期偏好等稳定信息，注册到该居民自己的作用域。 |
| 动态上下文 | **按需补充**。保留工作目录等执行信息。若行动依赖物理环境，可加入居民当前能感知的位置和周围物品。 |
| 工具定义与使用指导 | **复用**。通过工具注册表提供可调用工具，通过 Skill 说明如何使用邮箱、支付等应用。只写提示词无法新增工具。 |

在 [AgentSoul 融合设计](agentsoul-dsh-design.md)中，“Carol 经营一家店”可以放进长期人设，“店里刚收到一笔新订单”属于本轮观察。是否立刻查看订单，由 DSH 模型结合本轮认知参考决定。常驻插件还可在会话空闲时通过 Inbox 投递内在刺激，唤醒路径独立于 `pre-step`。

### ① 步骤开始前（pre-step）

[Agent Loop](https://cdn.jsdelivr.net/npm/@deepseek-ai/dsh-agent-loop@0.2.3-alpha.4/src/agent.ts) 在 `pre-step` 阶段处理 Inbox 消息，按需加入动态上下文和插件补充的信息，形成本步输入。

```mermaid
flowchart TB
    input["Inbox 消息"] --> hook["① pre-step<br/>检查、修改或补充消息"]
    context["动态上下文"] -->|按需加入| hook
    plugins["项目指令、Skill、时间<br/>待办、上下文压缩"] -.->|插件监听| hook
    hook -->|enter| proceed["本步输入消息"]
    hook -->|reject| blocked["结束本轮"]

    classDef plugin fill:#def6eb,stroke:#358466,color:#104735
    class plugins plugin
    classDef unit fill:#fff,stroke:#9caac0,color:#213552
    class input,context,proceed,blocked unit
    style hook fill:#fff1d6,stroke:#b68127,color:#694410
```

Turn、Step、模型选择和取消信号供插件判断，不会自动写入本步消息。

**项目指令**　可以类比 Codex 的 `AGENTS.md`。DSH 的[项目指令插件](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/context/agent-instructions/README.zh.md)读取全局和项目目录下的指令文件，在 `pre-step` 将适用的内容作为一条带来源标记的 `user` 消息加入本步输入。没有指令文件时就跳过。

**Skill 目录**　[文件系统插件](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/skill/skill-filesystem/README.zh.md)发现本地 Skill，由 Skill Registry 汇总各来源。[dsh-tool-skill](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/skill/tool-skill/README.zh.md) 在 `pre-step` 检查目录，首次有可用项或目录变化时，把名称与描述加入会话。模型调用原生 `skill` 工具时才按名称加载完整指令。用户也可用 `/名称` 直接指定允许用户调用的 Skill，由插件在这一步注入正文。

**时间读数**　[时间插件](https://cdn.jsdelivr.net/npm/@deepseek-ai/dsh-time-context@0.2.3-alpha.4/README.zh.md)在本步获准继续时按需追加当前时间，默认两次读数至少间隔 10 分钟。这个间隔只控制何时补充时间，不能唤醒空闲的 Agent。

## 三、会话历史与上下文压缩

### 会话日志和模型可见历史有什么区别？

**会话日志记录「发生过什么」，模型可见历史决定「这次请求里，模型能看到哪些过往内容」。**

| | 会话事件日志（Session Log） | 模型可见历史（Model-visible History） |
| --- | --- | --- |
| 内容 | 按顺序追加的事件，包括消息、工具调用与结果、步骤开始和结束、压缩记录等。 | 从事件中整理出的消息序列。步骤开始和结束等运行记录不会作为对话发给模型。 |
| 保存与使用 | 默认用 JSONL 保存，重新打开会话时可以回放。 | Agent Loop 构建请求时从 Session 读取。历史可从日志重新生成，无需另存一份。 |

例如，商城工具返回了 100 笔订单，后来 DSH 裁剪了这段过长的结果。[会话日志](https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/subsystems/session.md)里仍有完整的 100 笔订单和后续裁剪记录，下一次请求中模型可能只看到首尾几笔。

### 被裁掉的内容还能找回来吗？

- **第 50 笔订单当时显示什么？** [裁剪记录](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/compaction/compaction-tool-result-pruner/README.md)通过 `sourceEventSeqs` 指向原始事件。插件可以用 [Session.readEvents()](https://cdn.jsdelivr.net/npm/@deepseek-ai/dsh-session@0.2.3-alpha.4/src/session.ts) 读回原文，只把相关订单返回给模型。
- **这笔订单现在付款了吗？** 重新查询商城。上次查询后，付款状态可能已经改变。

DSH 的 [SDK 默认配置](https://cdn.jsdelivr.net/npm/@deepseek-ai/dsh-base@0.2.3-alpha.4/cordis.patch.yml)保留了按事件位置读取的能力，默认关闭会话全文搜索。模型没有专用的历史回查工具。若要让它主动回查，可以把上述读取能力封装成只读工具。

### 上下文压缩（Compaction）

图中的「可换」指可以替换[压缩服务的实现](https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/subsystems/compaction.zh.md)，也可以只改其中一项策略。下表最后一列是需要自行实现的方案。

| 环节 | DSH 默认怎么做 | 现成配置能改什么 | 自定义实现可以怎么换 |
| --- | --- | --- | --- |
| [上下文压缩](https://cdn.jsdelivr.net/npm/@deepseek-ai/dsh-compaction-basic@0.2.3-alpha.4/README.zh.md) | 每步请求前估算历史占用。达到阈值时先裁剪工具结果，仍然过长才生成摘要。默认最晚在窗口用到 80% 时触发。若要为输出和额外的 65,536 个 token 留出空间，可能更早触发。 | 调整触发阈值、近期原文保留量，或关闭自动压缩，手动用 `/compact`。 | 换掉压缩服务，按事件是否结束选择压缩范围，保留尚未处理完的对话原文。 |
| [摘要](https://cdn.jsdelivr.net/npm/@deepseek-ai/dsh-compaction-basic@0.2.3-alpha.4/src/summarizer.ts) | 额外调用一次模型，默认优先用上次回答的模型。用一条包含进展、决定、约束和待办的摘要替换较早对话，保留近期原文。 | 指定摘要模型和输出长度上限。 | 只换摘要生成方法，按人物关系、承诺和未完成事项整理居民记忆。 |
| [工具结果裁剪](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/compaction/compaction-tool-result-pruner/README.zh.md) | 触发压缩后，工具结果的文本超过 8,192 个字符时，保留前 4,096 和后 1,024 个字符，中间加省略标记。无需调用模型，原文仍在日志中。 | 调整裁剪阈值和首尾保留长度。 | 换裁剪插件，按内容保留关键字段，例如订单列表只留商品、金额和付款状态。 |
| [图片卸载](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/compaction/compaction-image-offload/README.zh.md) | 模型请求因图片超限被拒时，优先把最早的图片换成文字占位符，附上可用的只读路径，再重试。后续请求仍保留占位符。 | 默认插件没有配置项。 | 换选图策略，优先移除重复截图，保留付款回执等重要图片。 |

## 四、状态投影、缓存与观测

**[状态投影](https://cdn.jsdelivr.net/npm/@deepseek-ai/dsh-session-projection@0.2.3-alpha.4/README.zh.md)**　每当 Session 写入新事件，相关插件就按自己的规则更新当前状态。例如，目标先创建、后暂停，日志保留两次操作，Goal 投影给出的当前状态是「已暂停」。

| 谁读取 | 用来做什么 |
| --- | --- |
| [Goal 续行模块](https://cdn.jsdelivr.net/npm/@deepseek-ai/dsh-goal-round-driver@0.2.3-alpha.4/README.zh.md) | Agent 空闲时，通过 Goal 服务读取目标状态和已用轮数。目标暂停后，即使还有剩余轮数，也不会自动发起下一轮。 |
| [目标工具](https://cdn.jsdelivr.net/npm/@deepseek-ai/dsh-goal@0.2.3-alpha.4/README.zh.md) | 模型调用 `get_goal` 时，工具读取并返回当前目标。投影变化本身不会自动写进模型提示词。 |
| 支持会话投影的客户端 | 打开会话时获取状态快照，之后接收变更通知，更新目标、待办和会话统计。 |

**[投影缓存](https://cdn.jsdelivr.net/npm/@deepseek-ai/dsh-session-projection-cache@0.2.3-alpha.4/README.zh.md)**　把算好的状态和已处理到的事件位置一起保存为检查点。历史列表可以直接读取快照。重启后若检查点有效，只需从该位置继续处理后面的事件。缓存缺失时仍能从日志重建状态。

### 观测与反馈

例如，Agent 查到订单「待付款」，却回答「已付款」。用户可以在 DSH Web 客户端提交反馈。

1. **用户 → DSH**　输入 [`/feedback 工具返回待付款，但回答说已付款`](https://cdn.jsdelivr.net/npm/@deepseek-ai/dsh-command-feedback@0.2.3-alpha.4/README.zh.md)，也可以通过反馈弹窗提交。
2. **DSH → Session**　DSH 把评价记入会话日志，向用户确认「已记录」。模型看不到这条评价，也不会因此重新查单。若希望 Agent 纠正回答，应直接在对话中要求它重新核对。
3. **Session → 遥测服务**　[OpenTelemetry 插件](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/session/session-telemetry-otel/README.zh.md)默认采用 `FEEDBACK_ONLY`。它监听到反馈事件后，将截至此时的会话记录（包括提问、工具结果、模型回答和评价）分批发送给遥测服务。「已记录」只确认本地记录成功，无法据此判断上传是否成功。

后续消息要等下一次反馈才会通过这条通道导出。[DeepSeek 官方 API 随请求传送会话日志](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/session/session-log-deepseek/README.zh.md)是另一条独立通道。无头模式和 JSON-RPC 入口不提供 `/feedback` 斜杠命令。

## 五、工具与协作

### 权限与审批

**权限**决定 Agent 可以直接做什么。DSH [默认使用 `workspace-write`](https://cdn.jsdelivr.net/npm/@deepseek-ai/dsh-base@0.2.3-alpha.4/cordis.patch.yml)，允许在工作区内写入文件。另有只读模式 `read-only` 和不施加 DSH 沙箱限制的 `danger-full-access`。

**审批**决定是否为本次调用授权。工具执行前，插件可以通过 [`tools/pre-execute` 钩子](https://cdn.jsdelivr.net/npm/@deepseek-ai/dsh-tools@0.2.3-alpha.4/README.zh.md)允许、拒绝或请求审批。需要审批时，只有获得[一次性授权](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/interaction/user-approval/README.zh.md)才能继续。若无人能处理审批请求，DSH 会拒绝本次调用。

我们可以考虑在工具侧通过这个钩子做权限控制，根据工具名称和调用参数判断是否放行。

## 可选模块

- **按会话开启**　计划模式（Plan Mode）· 团队模式（Agent Teams）
- **默认关闭**　Agent 预设注册 · 模型生成会话标题 · 会话全文检索 · 文件观察策略 · 子 Agent 中断 · 配置热重载
- **替代实现**　PTC 工具根注册表 · 字符串替换编辑器
- **需额外配置或依赖**　外部 MCP 服务 · Pi AI 其他模型路由 · 工作区依赖包 · LibreOffice 渲染
- **仅 Windows**　PowerShell 及对应沙箱
