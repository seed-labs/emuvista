# AgentSoul × DSH · 单居民决策架构

```mermaid
%%{init: {"flowchart": {"nodeSpacing": 28, "rankSpacing": 48, "padding": 10, "subGraphTitleMargin": {"bottom": 12}}}}%%
flowchart TB
    clock["ClockServer · 仿真时钟"] -->|按仿真时间定期推送| tick

    subgraph idle["AgentSoul · 状态推进"]
        tick["只推进状态，不启动认知"] -->|按时间差更新| state["人物状态 · 情绪与需求"]
        state -->|越过阈值| signal["内在刺激 · 待处理时去重<br/>持续未缓解则间隔提醒<br/>回到正常范围即停止"]
    end

    signal --> inbox["DSH Inbox<br/>唤醒或排队"]
    apps["应用通知 · 物理感知"] --> inbox
    schedule["DSH Schedule"] -->|到期提醒| inbox
    session["DSH Session · 行动记录"] -->|新增 tool/call 与 tool/result| pair["按调用 ID 配对<br/>提取本人行动与业务回执"]

    subgraph hook["AgentSoul 插件 · DSH agent/pre-step"]
        stamp["time · 主动查询仿真时间"]
        batch["result · 本步新增信息<br/>按来源和事件标识去重"]
        stamp --> updateSoul["每步调用一次<br/>soul.update(time, result)"]
        batch -->|记录列表或 None| updateSoul
    end
    clock -->|每步实时返回| stamp
    inbox -->|通知与提醒，排除内在刺激| batch
    pair --> batch

    updateSoul -->|result| cognition["AgentSoul V0.2 · 本轮认知<br/>观察、记忆与情景理解"]
    updateSoul -->|按 time 补齐状态变化| state
    state -->|每轮提供当前感受| cognition
    cognition -.->|新进展| state
    persona["Persona · 居民画像"] -->|稳定设定与访谈概览| system["DSH 系统提示词组装"]

    cognition -->|本步决策参考| context["DSH 动态上下文<br/>请求前刷新并拼接"]
    context --> request["本步模型请求"]
    system -->|系统指令| request
    history["DSH 模型可见历史<br/>原始消息与工具结果"] --> request
    request --> decision{"模型选择下一步"}
    decision -->|行动| tools["DSH 执行工具"]
    tools -->|调用与回执| feedback["写入同一 Session<br/>供下一步读取"]
    decision -->|设置提醒| plan["交由 Schedule 调度"]
    decision -->|决定结束且无待办输入| waiting["结束本轮，等待唤醒"]

    classDef soulNode fill:#def6eb,stroke:#358466,color:#104735
    classDef dshNode fill:#e2f0ff,stroke:#5184ba,color:#193554
    classDef plugin fill:#fff1d6,stroke:#b68127,color:#694410
    class tick,state,signal,cognition soulNode
    class inbox,session,system,context,request,decision,tools,waiting,schedule,plan,feedback,history dshNode
    class pair,batch,stamp,updateSoul plugin
    style idle fill:#f4fbf8,stroke:#358466
    style hook fill:#fffcf6,stroke:#b68127
```

## 读图笔记 · `result` 里放什么？

[`soul.update(time, result)`](../../emuvista/agentsoul/agent_soul.py) 中，`time` 是居民此刻的仿真时间，`result` 是**上次观察以来，居民新收到的信息、自己采取的行动和看到的结果**。V0.2 接受单条记录、记录列表或 `None`。其中一条工具记录里的 `result` 只代表那次调用的返回值。

**AgentSoul 定义能读懂的格式，插件负责选择来源。** [V0.2 的观察模块](../../emuvista/agentsoul/observation/perception.py#L201)允许混合传入以下记录，每类都可缺省。图中的 Inbox、Session 和去重规则是 DSH 接入方案。

| 居民需要知道什么 | 插件从哪里取、怎样取 | 交给 AgentSoul 的字段 |
| --- | --- | --- |
| 我收到了什么？ | 从 [`pre-step` 的 `messages`](https://cdn.jsdelivr.net/npm/@deepseek-ai/dsh-agent-loop@0.2.3-alpha.4/src/agent.ts#L290-L299) 取本步已领取的应用通知、环境感知和到期提醒。只传实际展示的内容。 | 通知用 `source, text`。已知交互对象时可整理为 `source, person, content`。 |
| 我尝试做了什么？ | 监听主会话的 [`session/event`](https://cdn.jsdelivr.net/npm/@deepseek-ai/dsh-session@0.2.3-alpha.4/src/types.ts#L353-L370)，从 `tool/call` 提取能确认的业务动作和对象。调用本身只说明尝试。 | `source, person, content`，加 `origin="previous_actions"` 标明由本人发起。 |
| 实际发生了什么？ | 从同一会话的 `tool/result` 取返回内容，用 `message.toolCallId` 对应调用的 `callId`。保留成功、失败或结果未知的区别。 | `tool, result`。观察模块可从一次返回中提取多条记录。 |

**为什么要读两处？** Inbox 只交付本步领取的消息。工具回执直接写入 Session，所以只看 Inbox 会漏掉行动反馈。插件在每次 `pre-step` 合并两路增量，按来源和事件标识去重，交付一次。内部刺激已体现在人物状态里。若本步仅由它唤醒，传 `None`。

**一次 Bash 调用可能包含多个动作。** 插件和 Monitor 共用 [Skill 识别逻辑](../../emuvista/services/AgentService/skill_calls.py)。能按顺序配对的动作与结果逐项交付，整批沿用同一个调用 ID 去重。无法配对时保留整批输出，标记各动作结果未知。命令行、登录参数和本地笔记操作不作为行动记录交给 AgentSoul。

## 实现与默认值

- [ClockServer](../../emuvista/services/ClockService/ClockTemplates.py) 以 UTC 运行。当前为 1 倍速，`/ticks` 连接建立时推送一次，之后每分钟推送。`/time` 提供决策时刻。DSH Schedule 仍使用容器时钟。
- [DSH 配置与插件](../../emuvista/services/AgentService/AgentTemplates/DshTemplates.py) 中，`main.mjs` 启动 SDK、接收应用通知并记录会话状态。`dsh.yml` 单独加载 `agentsoul.mjs`，由它监听工具回执、处理时钟和 `pre-step`，在模型请求前更新动态上下文。
- 插件用 [node-calls-python](https://github.com/hmenyus/node-calls-python#creating-python-objects) 在 DSH 进程内加载 CPython，每位居民独享一个 [AgentSoul](../../emuvista/agentsoul/agent_soul.py) 实例。插件串行调用 `advance` 和 `update`，保证排在前面的认知更新完成后再推进时间。AgentSoul 用同一份模型配置发起独立的 JSON 请求。居民画像只进入 DSH 系统提示词，AgentSoul 从仿真中的经历开始积累记忆。
- 四项需求的默认唤醒阈值均为 3/5。忙碌时由决策参考体现需求，空闲时才主动唤醒。持续未缓解时每隔 30 分钟仿真时间再次提醒，回落后重新计时。
- 每次 `pre-step` 只取本步通知和已经到达的工具回执。更新期间新到的回执留给下一步。成功后一起保存认知快照和已处理的事件编号。
- 遇到 `ValueError` 时，使用原时间和原输入重试一次。模型读取超时后直接恢复最近快照，避免每一步都重发积压的历史。失败时 DSH 仍可依据原始会话行动，本步没有认知参考，失败的输入也不会自动补入 AgentSoul 记忆。`agent.log` 的 `soul_error` 记录耗时、事件编号和可定位的出错位置，原始内容留在 DSH 会话中。
