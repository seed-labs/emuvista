# EmuVista 整体架构

EmuVista 的设计目标是让具有不同身份、经历和偏好的居民在同一个虚拟世界中长期生活。居民共享环境，但每个人只能根据自己感知到的信息做决定。

```mermaid
flowchart TB
    User["实验设计者"] -->|定义居民与环境| Deploy["居民部署与配置"]
    Deploy -->|为每位居民部署独立设备| Residents
    Soul["居民画像<br/>身份、背景与稳定偏好"] -->|分别注入| Residents
    LLM["大模型 · LLM"] <-->|推理请求与响应| Residents

    subgraph Residents["独立运行的 Agent 容器"]
        A["Agent 1<br/>独立会话与工具"]
        B["Agent 2<br/>独立会话与工具"]
        C["Agent 3<br/>独立会话与工具"]
    end

    A <-->|调用与结果| Tools
    B <-->|调用与结果| Tools
    C <-->|调用与结果| Tools
    Tools["Tools · 工具层<br/>浏览器、API、命令与环境接口"]

    subgraph World["EmuVista 虚拟世界"]
        Digital["数字世界 · Emulation<br/>SEED Internet Emulator<br/>网络与真实业务系统"]
        Physical["物理世界 · Simulation<br/>对象状态、动态控制与实时渲染"]
        Digital <-->|状态与事件交互| Physical
    end
    Tools <-->|数字操作与观测| Digital
    Tools <-->|物理行动与感知| Physical

    classDef device fill:#eff6ff,stroke:#5184ba,color:#143e6c
    classDef mind fill:#f5efff,stroke:#9567c4,color:#593785
    classDef interface fill:#e6faf8,stroke:#288d88,color:#07594f
    class User,Deploy,A,B,C,Digital device
    class Soul,LLM mind
    class Tools,Physical interface
    style Residents fill:#f5f9ff,stroke:#91b6df,color:#143e6c
    style World fill:#faf7ff,stroke:#a78bce,color:#593785
```

每位居民拥有独立的设备、会话、工具和 AgentSoul 实例。居民画像提供相对稳定的个人特征。AgentSoul 随时间和经历更新记忆、情绪与需求。居民借助大模型决定是否行动，并通过自己设备上的工具影响世界。

**数字世界（Emulation）** 在仿真网络中运行真实的业务系统。**物理世界（Simulation）** 描述空间、位置和移动。两个世界可以通过状态与事件相互影响。例如，居民进入一个模拟房间后，可以通过真实的聊天服务与房间里的其他居民交流。

## 居民如何与数字世界交互

居民可以因外界变化、自己安排的提醒或内在需求而开始思考。绿色表示AgentSoul 常驻插件，蓝色表示负责收件、决策和执行的宿主框架及其交互的系统。

```mermaid
flowchart TB
    subgraph Resident["居民设备 · 独立运行环境"]
        subgraph Framework["Agent 框架 · 决策与执行"]
            Inbox["收件箱"] --> Input["准备本步输入"]
            Input -->|每步更新一次认知| Soul["AgentSoul 常驻插件<br/>情景、记忆与人物状态"]
            Soul -->|新的内在刺激| Inbox
            Soul -->|最新决策参考| Session["居民会话"]
            Input -->|原始消息| Session
            Profile["Persona · 居民画像"] -->|居民设定段| Assembly["系统提示词组装"]
            Assembly -->|系统指令| Choice
            Session --> Choice{"选择下一步"}
            Choice -->|等待| Idle["等待下一次唤醒"]
            Choice -->|行动| Run["调用工具"]
            Run -->|工具结果| Session
            Session -.->|下一步可用的新增回执| Input
            Choice -->|设置提醒| Schedule["提醒调度"]
            Schedule -->|到期提醒| Inbox
        end
        Receive["服务提供的通知接收端"] -->|服务通知| Inbox
        Run <-->|参数与返回值| Script["本地工具"]
    end
    Model["模型服务 · LLM"] <-->|决策请求与响应| Session
    Model <-->|认知计算| Soul
    Session -.->|会话日志| Monitor["实验观测"]
    Script -.->|工具日志| Monitor

    subgraph World["共享数字世界 · 仿真网络与业务系统"]
        Clock["ClockService · 共享仿真时钟"] -->|商城记录下单时间| Apps
        Apps["应用服务<br/>邮箱、聊天、网盘、域名<br/>商城、支付、银行、股票"]
        State[("各服务独立保存业务状态<br/>邮件、文件、订单、账户与交易")]
        Apps <-->|读取与更新| State
    end
    Clock -->|定期推时，维护人物状态| Soul
    Clock -->|每步主动查询的当前时间| Input
    Clock -->|商城客户端计算待付款时长| Receive
    Script <-->|业务请求与回执| Apps
    Apps -->|推送或查询结果| Receive
    Others["其他居民设备<br/>各自的账号、会话与记忆"] <-->|各自可见的操作和变化| Apps

    classDef runtime fill:#eff6ff,stroke:#5184ba,color:#143e6c
    classDef soul fill:#ebf8f3,stroke:#408b78,color:#07594f
    class Soul soul
    class Inbox,Input,Profile,Assembly,Session,Choice,Idle,Run,Schedule,Script,Receive,Model,Clock,Apps,State,Others,Monitor runtime
```

例如，Bob 付款后，商城更新订单。Bob 收到付款回执，Carol 则从自己店铺的销售记录中发现变化。两人经历的是同一笔交易，但收到的信息和形成的记忆可能不同。

## 居民如何与物理世界交互

物理世界由 **Python 仿真层**和**引擎后端**组成。Python 层向居民提供感知和行动工具，维护所有对象的状态，并按仿真时间计算变化。引擎后端通过 API 接收场景和状态更新，实时渲染画面。

```mermaid
flowchart TB
    Agent["居民 · Agent 框架"]
    subgraph Python["Python 仿真层"]
        Tools["感知与行动工具<br/>观察周围、走向目标、操作物品"]
        Control["动态控制<br/>根据目标和经过的仿真时间计算移动"]
        State["对象状态<br/>尺寸、颜色、材质、位置、朝向、速度等"]
        Tools -->|行动目标| Control
        State -->|当前状态| Control
        Control -->|更新位置、速度等| State
        State -->|可感知的信息与行动结果| Tools
        State -->|初始场景与后续变化| API["引擎通信 API"]
    end
    Agent -->|查询或发起行动| Tools
    Tools -->|返回观察与结果| Agent
    Clock["仿真时钟"] -->|经过的时间| Control
    API -->|同步场景与对象状态| Engine["物理或游戏引擎后端<br/>例如 Unreal Engine、Unity"]
    Engine --> View["实时渲染"]

    classDef device fill:#eff6ff,stroke:#5184ba,color:#143e6c
    classDef simulation fill:#e6faf8,stroke:#288d88,color:#07594f
    class Agent,Clock,Engine,View device
    class Tools,Control,State,API simulation
```

Python 层为每个人和物品保留独立标识。以一把椅子为例，长、宽、高、颜色和材质描述它的外观，坐标和朝向描述它在场景中的位置。居民能感知到哪些物品，取决于自己的位置和周围环境。

例如，居民决定“走到窗边的椅子旁”。Agent 框架只需通过工具提交一次目标。此后，Python 层根据经过的仿真时间持续计算居民的位置和速度，把变化同步给引擎，并在到达或受阻时将结果返回给居民。**一次行动可以跨越多个仿真步和渲染帧，无需模型逐帧做决定。**

## AgentSoul 如何为居民决策提供参考

**人物状态**持续随仿真时间变化。ClockServer 定期推送时间，空闲时只推进状态，不调用模型。每次进入 `pre-step`，插件主动再查询一次时间，将它和新增事件一起交给 AgentSoul。人物状态从上次更新时间推进到本步输入时刻，本步认知也以该时刻为准。

**Persona** 提供身份、背景与稳定偏好，由宿主写入系统提示词。AgentSoul 只根据仿真时间和新事件更新认知。决策模型在同一次请求中读取人设和本步认知参考。

```mermaid
flowchart TB
    events["应用通知、环境感知"] --> inbox["宿主 · 收件箱"]
    schedule["居民自设提醒"] -->|到期| inbox
    inbox -->|唤醒或交给后续步骤| batch["宿主 · 准备本步输入"]
    clock["ClockServer"] -->|定期推送仿真时间| state
    clock -->|每步主动查询的当前时间| batch

    subgraph Soul["AgentSoul 常驻插件 · 每位居民一个实例"]
        cognition["认知层 · 接续事件、识别进展、组织联想"]
        cognition -->|本轮材料| observe["观察 · 身份、陈述与事件"]
        observe -->|本轮事件| cognition
        cognition -->|检索前情、维护经历| memory["记忆 · 经历、认识和证据"]
        memory -->|相关记忆| cognition
        cognition -->|补齐时间变化，评价新进展| state["人物状态 · 情绪与需求"]
        state -->|越过阈值| drive["内在刺激 · 未缓解则间隔提醒"]
        state -->|当前感受，无需跨阈值| cognition
        cognition --> text["决策参考<br/>时间、情景、相关记忆与人物状态"]
        text -.->|到期后安排后台整理| memory
    end

    drive -->|唤醒或排队| inbox
    batch -->|每步交付时间与新增信息| cognition
    batch -->|原始消息| input
    text -->|刷新动态上下文| input["宿主 · 构建模型请求"]
    persona["Persona · 身份、背景与稳定偏好"] -->|居民设定段| assembly["宿主 · 系统提示词组装"]
    assembly -->|系统指令| input
    history["会话历史与可用工具"] --> input
    input --> decide{"居民此刻想做什么？"}
    decide -->|采取行动| action["宿主执行工具"]
    action -->|实际结果| history
    history -.->|新增业务回执| batch
    decide -->|安排计划| schedule
    decide -->|暂不行动| idle["等待下一次唤醒"]

    classDef runtime fill:#eff6ff,stroke:#5184ba,color:#143e6c
    classDef soul fill:#ebf8f3,stroke:#408b78,color:#07594f
    class events,schedule,inbox,clock,batch,input,assembly,history,decide,action,idle,persona runtime
    class cognition,observe,memory,state,drive,text soul
```

需求首次越过阈值时触发唤醒。若持续未缓解，按仿真时间间隔再次提醒，同一需求最多保留一条待处理提醒。居民决定采取行动后仍以实际状态为准，回到正常范围后停止提醒，并忽略尚未处理的过期刺激。

参见 [AgentSoul 与 DSH 融合设计](agentsoul-dsh-design.md)和[模块选型与相关工作](agentsoul-related-work.md)。

## 研究问题

### RQ1：居民如何适应变速的仿真时钟？

**当仿真时间随居民和服务的活跃程度快慢变化时，居民需要哪些时间信息和调度支持，才能按当地时间安排并执行计划？**

- **时间推理与记忆。** 居民回忆一项计划时，如何根据计划形成的时间理解“明天”或“十分钟后”？当截止时间临近或出现新消息时，如何判断计划是否仍然可行？
- **提醒与调度。** 如果居民设定了当地早上八点的提醒，而仿真时钟在等待期间多次变速，怎样才能让居民在约定的时刻重新考虑计划，而无需自己换算加速倍数？
- **跨时区与跨服务协调。** 如何让不同时区的居民和服务对同一截止时刻达成一致？当一个地区进入夜间、其他地区仍有交易时，怎样根据各地的活动和即将发生的服务事件判断何时可以加速、最多能推进到哪个时刻？

### RQ2：什么让空闲的居民重新做决定？

**没有明确任务时，哪些因素决定居民何时重新考虑已有计划，或主动发起一项活动？**

- **外部事件与注意力。** 从设备收到通知到居民注意到它，可能相隔多久？手头的活动、设备是否在身边、通知是否静音，如何影响这段时间？
- **提醒与落空的预期。** 居民设了提醒和只是期待某件事发生，这两种情况有何不同？如果没有设置提醒，迟迟未到的回信何时会促使居民重新判断情况？
- **自发活动。** 即使没有新消息，习惯、环境线索、兴趣或情绪的变化，怎样使居民想起未完成的计划或产生新的意愿？重新考虑后，哪些因素决定居民采取行动还是继续休息？
