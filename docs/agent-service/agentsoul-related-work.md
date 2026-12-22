# AgentSoul 与 DSH 的模块选型和相关工作

**保留 DSH 作为执行框架，逐个比较 AgentSoul 的子模块。** 我们想知道，现有框架怎样组织一个 Agent，哪些能力可以直接复用，哪些居民行为值得我们自己建模。

## 一、现有框架的设计是什么样的？

### 通用 Agent 的执行循环

DSH、LangChain、Deep Agents、Claude Agent SDK 和 OpenAI Agents SDK 在执行层面有相似的思路。给定一个目标，模型根据当前上下文决定下一步。框架负责调用工具，把结果带回下一步，直到本轮结束。下图抽取了这条共同路径，各框架保存状态和组织输入的方式有所不同。

```mermaid
flowchart TB
    input["用户请求或外界事件"] --> context["组装本步上下文"]
    persona["身份与系统指令"] --> context
    history["会话历史与相关记忆"] --> context
    tools["可用工具及参数说明"] --> context
    context --> model["模型推理与决策"]
    model --> choice{"下一步做什么？"}
    choice -->|调用工具| execute["框架检查权限并执行"]
    execute -->|记录调用和结果| history
    choice -->|给出答复或停止| done["结束本轮"]
    classDef decision fill:#def6eb,stroke:#358466,color:#104735
    classDef runtime fill:#e2f0ff,stroke:#3676b1,color:#193554
    class model,choice decision
    class context,execute,history runtime
```

这条循环能很好地回答「有了目标，接下来怎么做」。要让居民长期生活，还要解释「没有人布置任务时，为什么此刻想做这件事」。这两个问题决定了我们应该复用框架的哪一部分。

### 不同设计的侧重点

| 框架或系统 | 核心设计 | 相对 DSH，最值得借鉴的部分 |
| --- | --- | --- |
| [DeepSeek Harness](https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/architecture.md) | Cordis 组合插件。执行循环、工具注册表、模型适配器和会话服务均可替换。会话日志派生出模型可见历史和当前状态。 | 作为基准。可以只干预一个环节，保留其余执行能力。 |
| [LangChain](https://docs.langchain.com/oss/python/langchain/agents) | 用模型、提示词、工具和中间件组成 Agent。 | 用很少的配置建立一个只依赖人设和历史的对照组。 |
| [LangGraph](https://docs.langchain.com/oss/python/langgraph/overview) | 用状态、节点和边描述流程，支持[检查点、中断和恢复](https://docs.langchain.com/oss/python/langgraph/interrupts)。 | 当研究者需要单独检查或替换「观察、回忆、决策」中的一步时，显式的状态转移更容易分析。 |
| [Deep Agents](https://docs.langchain.com/oss/python/deepagents/overview) | 在 LangChain 和 LangGraph 上组合规划、文件系统、上下文管理、Skills 和子 Agent。 | 与 DSH 定位最接近。可以通过[中间件](https://docs.langchain.com/oss/python/deepagents/customization)组织模型调用前后的处理，并独立选择存储后端。 |
| [OpenAI Agents SDK](https://openai.github.io/openai-agents-python/running_agents/) | Runner 驱动执行，Agent 可以调用工具或将任务移交给其他 Agent。 | 可以把「运行一次行动」作为独立操作，交给外部程序决定何时发起。 |
| [Claude Agent SDK](https://platform.claude.com/docs/en/agent-sdk/overview) | 通过 SDK 复用 Claude Code 的执行循环、工具、权限、会话和钩子。 | 对照公开的钩子，判断接入某项能力究竟需要替换内部模块，还是只需监听执行事件。 |
| [OpenClaw](https://docs.openclaw.ai/concepts/architecture) | 常驻 Gateway 接收多渠道消息，管理调度与会话。 | 消息合并、打断和延后处理，为居民的注意力策略提供参考。 |
| [Concordia](https://arxiv.org/abs/2312.03664) | 用认知组件结合记忆与模型推理，居民表达行动意图，Game Master 组织环境反馈。 | 分开研究居民想做什么，以及环境允许他做成什么。 |
| [AgentSociety](https://arxiv.org/html/2502.08691v1) | 显式表示情绪、需求、动机和认知，让它们参与消费、工作、移动及社交决策。 | 可以对照心理状态如何变化、如何产生行动，以及如何评价仿真行为。 |

这些系统解决的问题有重叠，但所处层次不同。**DSH 的优势是执行组件可以独立替换，LangGraph 的优势是处理过程显式可见，社会仿真框架则更具体地描述了行动动机。** 对 EmuVista 而言，可以借鉴后两者的设计，同时沿用 DSH 的执行环境。

## 二、AgentSoul 的分工演进

以下保留选型时的分工对比。独立的行动选择现仅用于 LangChain，DSH 自行决定行动。当前设计见[单居民架构](agentsoul-dsh-design.md)。

| 模块 | 当前职责 |
| --- | --- |
| [人格 Persona](../../emuvista/services/AgentService/cognition.py) | 接收居民的背景、兴趣、关系、初始知识和资产概况。画像由外部提供。 |
| [观察 Observation](../../emuvista/agentsoul/observation/observation.py) | 结合通知、上次行动回执和相关往事，理解当前情景。 |
| [信念 Belief](../../emuvista/agentsoul/observation/observation.py) | 将看到的内容解释为居民自己的判断，再按交互对象整理事件。 |
| [情节记忆 Episodic Memory](../../emuvista/agentsoul/memory/application/memory.py) | 记录一次具体经历，已有事件出现新进展时更新记录。 |
| [语义记忆 Semantic Memory](../../emuvista/agentsoul/memory/application/memory.py) | 从经历中提炼对他人背景的认识和主观印象。 |
| [记忆检索 Memory Retrieval](../../emuvista/agentsoul/memory/application/memory.py) | 同时用向量相似度和 BM25 关键词查找相关经历。 |
| [记忆巩固 Memory Consolidation](../../emuvista/agentsoul/memory/application/memory.py) | 根据新增或变化的事件，按人物更新印象。 |
| [情绪 Emotion](../../emuvista/agentsoul/character_state/character_state.py) | 维护快乐、悲伤、恐惧、厌恶、愤怒和惊讶六种情绪。 |
| [需求 Needs](../../emuvista/agentsoul/character_state/character_state.py) | 维护饥饿、疲惫、不安全感和社交渴望。 |
| [行动选择 Decision](../../emuvista/services/AgentService/LangChainAgentServer/decision.py) | 综合画像和当前情景，选择行动或等待。行动时生成一个简短目标。 |
| [状态保存 Checkpoint](../../emuvista/agentsoul/checkpoint.py) | 保存和恢复个人经历、人物印象、情绪与需求等状态。 |

这里最容易重复开发的是通用存储、检索和会话管理。需要重点讨论的是，什么信息对这个人重要、他怎样解释这些信息，以及它们何时足以让他采取行动。

## 三、针对我们关心的模块进行选型

### 1. 人格管理（Persona）

| 方案 | 人格如何表示和使用 | 值得借鉴的地方 |
| --- | --- | --- |
| [DSH Persona](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/preset/persona/README.md) | 通过插件在系统指令中加入人格描述，可按作用域覆盖。 | 复用框架已有的人格注入和更新机制。 |
| [Deep Agents](https://docs.langchain.com/oss/python/deepagents/memory) | 可将稳定设定放在系统指令里，将详细资料保存在记忆文件中。 | 关键设定常驻，详细资料按需读取。 |
| [Letta](https://docs.letta.com/concepts/memfs) | 把人格作为独立的持久化记忆文件，保留修改历史。 | 能追踪某项认识何时发生了变化。 |
| [AgentSociety](https://arxiv.org/abs/2502.08691) | 将个人属性、当前心理状态与行为选择关联。 | 研究同一件事对不同人的影响。 |
| AgentSoul | 画像与当前情景共同参与最终选择，执行会话也有一份从画像生成的系统指令。 | 能把人物设定与实际身份、可用应用、交往经历联系起来。 |

**选型建议**　保留一份初始画像，由 DSH 装配执行提示词。稳定的人格与后天形成的认识分开维护。例如，Alice 生性谨慎是初始设定，她是否信任 Bob 则会随交往经历变化。

目前[执行提示词](../../emuvista/services/AgentService/AgentTemplates/PersonaTemplates.py#L33)和[最终选择](../../emuvista/services/AgentService/LangChainAgentServer/decision.py)使用画像，[观察与情绪更新](../../emuvista/agentsoul/agent_soul.py#L36)没有显式接收完整画像。可以比较同一条推销消息在两个阶段的差异。谨慎的人是否会先留意卖家的可信度？节俭的人是否先注意价格？这里改变的是注意和解读，商品标价等客观事实应保持一致。

### 2. 记忆管理（Memory）

表中按具体机制比较。DSH 一列以 SDK 默认配置为准，AgentSoul 一列指当前 Python 实现。Hindsight 是独立记忆组件，表中按其论文设计讨论。

| 能力 | [DSH](https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/architecture.md) | [Deep Agents](https://docs.langchain.com/oss/python/deepagents/memory) | [Letta](https://docs.letta.com/configuration/memory) | [Hindsight](https://arxiv.org/abs/2512.12818) | AgentSoul |
| --- | --- | --- | --- | --- | --- |
| 会话历史 | Session 事件日志 | 线程状态与检查点 | 会话记录 | 由调用方写入经历 | 交给 DSH |
| 上下文压缩 | 按需裁剪和摘要 | 自动管理上下文 | 支持会话压缩 | 由执行框架负责 | 交给 DSH |
| 跨会话长期记忆 | 可接外部记忆服务 | 持久化记忆文件 | 居民独立的记忆文件 | 独立记忆库 | 按居民保存经历和印象 |
| 记忆检索 | 按需配置搜索或外部工具 | 读取文件，可接搜索后端 | 按路径和内容查阅 | 结合语义、实体与时间召回 | 向量与 BM25 召回，再筛选 |
| 记忆整理 | 默认压缩服务面向当前会话 | 可在对话中或后台更新文件 | Dreaming 后台整理 | 整合事实并反思 | 观察时按仿真时间检查是否整理 |
| 人物印象演化 | 需定义更新规则 | 可写入人物资料 | 可更新专属记忆 | 实体摘要与可修正的信念 | 按人物和新经历更新 |
| 仿真时间 | 需适配世界时钟 | 需适配世界时钟 | 需适配整理时机 | 需核对事件时间与检索边界 | 已用仿真时间推进部分状态 |

**不同方案的优势**

- **Letta** 的 [Dreaming](https://docs.letta.com/configuration/memory) 可以在后台整理记忆。值得比较的是，居民行动前需要等待哪些更新，哪些整理可以延后。
- **Hindsight** 的 [Retain、Recall、Reflect](https://arxiv.org/abs/2512.12818) 分别对应保存经历、提取相关信息和形成判断。与 AgentSoul 重叠最多，尤其值得比较它如何区分证据与推断。
- **Generative Agents** 在[检索时考虑相关性、近期性和重要性](https://arxiv.org/abs/2304.03442)。可以和当前的[向量与关键词检索](../../emuvista/agentsoul/memory/application/memory.py)对照，看一次重要承诺是否会被大量近期闲聊淹没。
- **AgentSoul** 可以从当前事件出发，在居民决定是否行动之前主动回忆相关往事。记忆按当事人的经历组织，便于单独检查对同一个人的印象如何变化。

**选型建议**　优先评估现有组件能否承担存储、索引和通用检索，保留居民视角、回忆时机和印象修正策略。DSH 的[第三方记忆接入指南](https://deepseek-harness.github.io/deepseek-harness/en/guide/mcp-memory)列出了 Memorix、MCP Reference Memory 和 Engram 三个参考配置。Letta 和 Hindsight 与本项目的兼容性还需验证。

有一个容易忽略的区别。若只把记忆注册成执行工具，居民要先决定行动，才有机会调用它。但 Alice 可能需要先想起 Bob 曾经履约，才能决定是否提醒他还款。因此，候选组件必须允许观察模块在决策前检索。执行期间再由 DSH 按需查询细节。

### 3. 决策机制（Decision）

| 框架或系统 | 主要回答的决策问题 |
| --- | --- |
| [DSH](https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/architecture.md) | 为了完成当前目标，下一步调用什么工具，何时可以结束？ |
| [Deep Agents](https://docs.langchain.com/oss/python/deepagents/overview) | 如何拆解复杂任务、组织计划和委派子任务？ |
| [OpenAI Agents SDK](https://openai.github.io/openai-agents-python/) | 继续调用工具、移交给其他 Agent，还是返回结果？ |
| [OpenClaw](https://docs.openclaw.ai/concepts/queue) | 新消息在当前活动中处理、延后处理，还是与其他消息合并？ |
| [Concordia](https://arxiv.org/abs/2312.03664) | 结合身份、记忆和所处情景，这个人想采取什么行动？ |
| [AgentSociety](https://arxiv.org/abs/2502.08691) | 心理状态和社会环境怎样驱动行为？ |
| [AgentSoul](../../emuvista/services/AgentService/LangChainAgentServer/decision.py) | 根据我正在经历的生活，此刻要不要行动？如果要，我想做什么？ |

**AgentSoul 和 DSH 都会做决策，但决定的内容不同。** 例如，一位居民收到朋友的聚餐邀请，是否想去取决于他与对方的关系、当前感受和个人安排。形成意图后，执行会话再选择如何核对日程、查询余额或回复朋友。

```mermaid
flowchart TB
    invitation["收到聚餐邀请"] --> soul["AgentSoul · 是否想参加？"]
    personal["人格、关系与往事<br/>当前情绪与需求"] --> soul
    soul -->|先不处理| wait["等待下一次决策机会"]
    soul -->|想去，但不确定是否有空| intent["行动意图 · 确认时间"]
    intent --> dsh["DSH · 下一步怎么做？"]
    dsh -->|按需选择| action["查日程、询问或回复"]
    action -->|工具结果| dsh
    dsh -->|活动结束| result["保留实际回执，供下次观察"]
    style soul fill:#def6eb,stroke:#358466,color:#104735
    style dsh fill:#e2f0ff,stroke:#3676b1,color:#193554
```

**选型建议**　保留独立的行动意图决策作为可比较的方案。它的直接好处是能区分「没打算回复」和「想回复但发送失败」。代价是增加模型调用，而且执行会话只看到筛选后的目标，可能遗漏影响行动的细节。需要对照的简单方案是把同样的人格、情景、记忆和等待选项直接交给 DSH。

### 4. 情绪、需求与唤醒（Emotion & Needs）

| 问题 | 可借鉴的机制 | 对 AgentSoul 的取舍 |
| --- | --- | --- |
| 事件怎样改变感受？ | [AgentSociety](https://arxiv.org/html/2502.08691v1) 显式建模情绪、需求和认知。 | 保留居民独立的状态，检验不同经历怎样影响之后的选择。 |
| 没有外部消息，状态如何变化？ | [Agentopia](https://arxiv.org/abs/2606.07513) 研究长期社会生活中的需求、关系与个人目标。 | 目前[人物状态](../../emuvista/agentsoul/character_state/character_state.py)会按经过的仿真时间计算情绪衰减、清醒和睡眠期间的疲惫变化、饥饿与社交需求增长。不安全感随事件变化。 |
| 收到通知是否要立即处理？ | [OpenClaw](https://docs.openclaw.ai/concepts/queue) 提供消息队列策略，[DSH Inbox](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/core/agent-loop/README.zh.md) 提供分步、分轮投递。 | 框架负责排队与投递，居民的注意力决定打断、延后还是等下次醒来再看。 |
| 什么时候重新考虑？ | [DSH Schedule](https://cdn.jsdelivr.net/npm/@deepseek-ai/dsh-schedule@0.2.3-alpha.4/README.zh.md) 提供提醒和重复调度。仓库中的 Soul 插件（已移除的原型） 还可预约回顾某项意图。 | 复用提醒机制，研究仿真时间变速和需求变化怎样触发一次新的决定。 |

**当前缺口是，需求会变化，却还不能独立触发决策。** [居民入口](../../emuvista/services/AgentService/LangChainAgentServer/resident.py)在没有新事件时直接返回。即使已经过了饭点，居民也可能到下一条消息到达时才意识到自己饿了。我们希望饥饿能给他一次重新考虑的机会，至于是否吃饭，仍由他决定。

当前[设备队列](../../emuvista/services/AgentService/AgentTemplates/DshTemplates.py#L76)会保存到达的通知，等正在进行的活动结束后合并观察。提醒依据设备时间投递，观察时读取仿真时钟。如果夜间加速，只更改提示词中的时间仍可能导致早上八点的提醒晚到。

## 四、哪些子模块值得融入 DSH？

| 子模块 | 选型建议 | 理由 |
| --- | --- | --- |
| 人格生成 | 保留 EmuVista 的人口与画像生成 | 实验需要可控的身份、背景和社会关系。 |
| 人格注入 | 复用 DSH | 框架已有系统提示词装配与 Persona 插件。 |
| 会话历史 | 复用 DSH | Session 记录输入、回复、工具调用和结果。 |
| 上下文压缩 | 复用 DSH | 已有工具结果裁剪、历史摘要和图片卸载。 |
| 长期记忆存储 | 优先评估现有组件 | 重点核对居民隔离、来源追溯和存档恢复。 |
| 记忆检索 | 对照 Hindsight 与当前实现 | 决策前必须能按人物、事件和仿真时间查找经历。 |
| 记忆整理 | 借鉴 Letta、Hindsight | 比较后台整理和按仿真时间整理的效果与成本。 |
| 人物印象 | 保留并改进 | 同一件事可能让不同居民形成不同的认识，且允许后来修正。 |
| 情绪与需求 | 保留并与社会仿真模型比较 | 研究心理状态变化如何影响行为。 |
| 环境观察 | 保留居民视角 | 区分本人看到的信息、他人陈述和后台实际状态。 |
| 行动意图决策 | 保留作重点研究 | 研究居民为何行动、为何等待，并与直接提示 DSH 比较。 |
| 工具选择与执行 | 复用 DSH | 由 Agent Loop 决定具体操作和先后次序。 |
| 通知排队 | 优先复用 DSH Inbox | 迁移前核对去重、恢复，以及接收消息后暂不唤醒的能力。 |
| 定时提醒 | 复用 Schedule，适配仿真时钟 | 变速后仍需按仿真时间准时投递。 |
| 注意力 | 保留居民自己的判断 | 消息已送达时，居民仍可选择推迟处理。 |
| 状态持久化 | 复用存储与恢复机制 | 居民状态由认知模块定义，通用读写能力优先交给现有组件。 |
| 行动反馈 | 合用 DSH 事件与业务回执 | 分清调用是否执行、业务是否成功、居民是否已经知情。 |

### 仓库里已有两套相关实现

| 比较点 | [Python AgentSoul](../../emuvista/agentsoul/README.md) | 早期 DSH Soul 插件（已移除） |
| --- | --- | --- |
| 记忆如何进入决策 | 观察时自动查找相关经历和人物印象 | 提供记录与回忆工具，反思引用保存的证据 |
| 意图如何产生 | 每次观察后选择行动或等待，行动时生成短目标 | 反思提出候选愿望，可以采纳、推迟、完成或放弃 |
| 状态与唤醒 | 根据仿真时间更新情绪和需求，当前依赖外部事件启动观察 | 可选情绪、周期活动和意图回访提醒 |
| 值得保留什么 | 决策前主动联想、人物印象和仿真时间 | 证据引用、跨轮意图及后续回顾 |

当前 E99 的 DSH 路径使用 Python AgentSoul。插件原型面向较早的 DSH 版本，复用前需要核对接口。建议先比较这两套实现的相同职责，避免同一居民同时维护两份经历和两组意图。

## 五、建议的融合架构

绿色表示居民认知，蓝色表示拟复用的 DSH 原生能力，黄色表示仿真环境和可替换的外部组件。这是职责划分提案，具体插件挂载位置仍待确定。

```mermaid
flowchart TB
    subgraph host["DeepSeek Harness"]
        schedule["Schedule · 提醒"] --> inbox["Inbox · 消息投递"]
        subgraph soul["AgentSoul · 居民认知模块"]
            attention["注意力"] --> observation["环境观察与理解"]
            persona["人格与背景"] --> observation
            observation --> decision{"行动意图决策"}
            emotion["情绪与需求"] --> decision
            impression["人物印象"] --> decision
            decision -->|等待| idle["保持空闲"]
        end
        inbox --> attention
        persona --> prompt["系统提示词组装"]
        prompt --> loop["Agent Loop · 行动执行"]
        decision -->|行动意图与约束| loop
        loop --> tools["工具注册表"]
        loop -->|记录交互| session["Session · 会话历史"]
        session -->|按需| compact["上下文压缩"]
        compact -->|更新可见历史| session
        session -->|构建请求时读取| loop
    end
    world["仿真世界"] -->|应用通知| inbox
    clock["仿真时钟"] --> schedule
    clock --> emotion
    emotion -->|需求触发| attention
    observation -->|记录经历| memory["可替换的长期记忆组件"]
    memory -->|回忆往事| observation
    memory -->|相关经历| impression
    tools -->|执行操作| world
    world -.->|回执留给下次观察| observation

    classDef native fill:#e2f0ff,stroke:#3676b1,color:#193554
    classDef own fill:#def6eb,stroke:#358466,color:#104735
    classDef external fill:#fff1d6,stroke:#b68127,color:#694410
    class inbox,schedule,prompt,loop,tools,session,compact native
    class observation,attention,persona,emotion,impression,decision,idle own
    class memory,clock,world external
    style host fill:#f7f9fc,stroke:#a2b1c3,color:#193554
    style soul fill:#f4fcf8,stroke:#358466,color:#104735
```

**建议先比较记忆模块。** 给不同方案同一批经历，检查它们能否在行动前找回有关承诺，保留信息来源，并根据后来到达的证据修正印象。通过这些条件后，再比较模型调用量、存储成本和维护难度。

## 附录：论文对照与待验证的问题

**范围与依据**　这是面向选型的定向调研。论文用于比较研究问题和方法，官方文档用于核实可复用能力，仓库代码用于说明当前行为。代码基线为 EmuVista `5e64aaa` 和 [DSH SDK 0.2.3-alpha.4](../../emuvista/services/AgentService/AgentTemplates/AgentConstants.py#L26)。其他项目按各处链接的版本或在线文档讨论。文中的取舍是设计建议，尚未做同条件的效果或成本比较。

[Park 等的人物仿真研究](https://arxiv.org/abs/2411.10109v4)比较了人口属性、问卷和访谈等信息。更丰富的资料提高了部分问卷回答的预测准确性，但在有实际激励的经济选择上没有呈现相同收益。人格资料的丰富程度和行为的真实性需要分别评价。

### 如何确认居民真正做了什么？

三项相关工作分别提供了不同的比较基准。

| 工作 | 已经解决的问题 | 可以怎样与 EmuVista 比较 |
| --- | --- | --- |
| [Concordia](https://github.com/google-deepmind/concordia) | 居民提出行动意图，Game Master 组织环境反馈并判定行动结果，也可以接入数字环境。 | 当银行等服务已部署时，由服务处理交易。居民只接收自己有权看到的回执。 |
| [WebArena](https://arxiv.org/abs/2307.13854) | 在可运行的网站上执行给定任务，按实际完成情况评价。 | 可以借鉴业务状态核验。对于自主居民，还需记录他是否选择发起任务，以及为什么有些任务根本没有开始。 |
| [Pare](https://arxiv.org/abs/2604.00842) | 用有状态的应用和主动用户仿真评估助手何时介入、如何跨应用行动。 | 可比较应用状态机与实际部署的多服务系统，特别关注通知迟到、订单状态与银行入账暂时不一致的情况。 |

例如，Bob 发消息说已还款。Bob 的消息只能证明他这样说过。Alice 查账超时，只能记为「结果未知」。她后来看到银行入账，才有新证据修正判断。研究者可以另外核对银行后台的交易记录，但不应提前把后台结果交给 Alice。

当前[反馈采集](../../emuvista/services/AgentService/LangChainAgentServer/resident.py)从应用日志和提醒工具提取回执，留到下一次观察。它只保留最近 12 条，并截短过长结果。若之后没有新事件，回执也不会单独触发观察。因此，工具执行、业务成功和居民知情需要分别记录，现有回执不足以充当完整的实验真值。

### 哪些判断需要实验支持？

建议固定模型、初始画像、服务状态、事件顺序和仿真时钟，分别改变一个模块。保留一个只给 DSH 同样资料、允许它选择等待的简单对照组，避免把额外信息带来的改善归因于架构。

| 待验证的判断 | 最小对照 | 观察什么 |
| --- | --- | --- |
| 按人物整理经历有助于修正印象 | 同一批经历，仅检索原始事件或同时提供人物印象 | 迟到的回执能否纠正早先判断，能否找回对应证据，有无混淆人物 |
| 人格介入观察会改变理解 | 只在最终选择中加入人格，或在观察阶段也加入 | 相同事实是否仍被准确识别，不同人的解读是否与独立的人类判断相符 |
| 单独决定是否行动有价值 | 直接交给 DSH，或先由 AgentSoul 选择行动与等待 | 何时行动、何时等待、误触发和遗漏，以及每次有效行动的模型调用量与延迟 |
| 内在需求可以改善自主活动 | 只响应通知和提醒，或增加需求触发 | 长时间无消息时的行动时机、休息时长、无效唤醒，以及变速前后提醒的仿真时间误差 |

### Related Work 的写作线索

1. **记忆与个人判断。** Park 等的 [Generative Agents](https://arxiv.org/abs/2304.03442) 将回忆、反思与计划联系起来。Latimer 等的 [Hindsight](https://arxiv.org/abs/2512.12818) 进一步区分经历与信念。对 EmuVista 而言，需要追踪一条消息或一次业务回执如何改变某位居民对另一个人的判断，以及这种变化能否被后续证据纠正。
2. **自主行动与时间。** Piao 等的 [AgentSociety](https://arxiv.org/abs/2502.08691) 研究心理状态怎样驱动行为，Wang 等的 [Agentopia](https://arxiv.org/abs/2606.07513) 将观察范围延伸到长期生活。我们关心变速仿真中谁先触发下一次决定，以及居民在没有外部任务的情况下如何安排注意力。
3. **行动与环境反馈。** Zhou 等的 [WebArena](https://arxiv.org/abs/2307.13854) 以网站上的实际任务结果评价执行能力。Nathani 等的 [Pare](https://arxiv.org/abs/2604.00842) 引入主动用户和有状态的应用。EmuVista 还可以分别观察服务何时改变状态、居民何时得知变化、何时据此再次行动。

三条线索汇合到同一个问题。**在变速仿真中，当居民只能看到部分信息，且多个业务系统的反馈先后到达时，居民如何修正判断，又在何时选择行动？** 现阶段能说明的是设计差异。若要声称行为更接近真人，还需要人类行为数据或独立评审作为参照。
