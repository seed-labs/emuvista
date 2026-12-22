# DeepSeek Harness 架构概览

以 EmuVista 使用的 [DSH 0.2.3-alpha.4](https://www.npmjs.com/package/@deepseek-ai/dsh-sdk-client/v/0.2.3-alpha.4) 为准。图中展示官方 `sdk` 配置的典型路径。一次输入可以开启一轮活动（Turn），一轮可以包含多个步骤（Step）。每一步通常调用一次模型。

```mermaid
flowchart TB
    app["外部应用 · SDK 客户端"]
    subgraph dsh["DSH · Cordis 插件树"]
        rpc["SDK 服务<br/>创建或恢复 Agent"] --> inbox
        schedule["Schedule<br/>到期投递消息"] --> inbox
        goal["Goal Round Driver<br/>按条件继续已有目标"] --> inbox
        inbox["Inbox · 待处理消息"] -->|Agent Loop 开始一轮 Turn| step

        subgraph loop[" "]
            step["组装本步请求 · Step<br/>指令、历史、可用工具"]
            step --> model["模型适配器 ↔ LLM"]
            model -->|请求调用工具| tools["工具注册表分发执行<br/>skill 读说明 · bash 跑命令"]
            model -->|回答完成，无后续步骤| done["结束本轮"]
        end

        tools -->|写入工具结果| session[("Session · 会话事件日志<br/>消息、工具调用与结果")]
        session -->|提取下一步可见历史| step
    end
    app -->|JSON-RPC| rpc
    done -->|会话空闲后| result["SDK 返回结果与事件"]

    classDef entry fill:#e6f1ff,stroke:#4777ab,color:#163b60
    classDef action fill:#e5f5ee,stroke:#388467,color:#154936
    classDef history fill:#fff2d8,stroke:#ba8831,color:#67450b
    class app,result,rpc,goal,schedule,inbox entry
    class step,model,tools,done action
    class session history
    style dsh fill:#f7f9fc,stroke:#91a3b7,color:#193554
    style loop fill:#f3fbf7,stroke:#79a892,color:#154936
```

## 读图要点

- **启动时装什么？** [Profile](https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/architecture.md#profiles-and-bundles) 选择插件组合。[SDK](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/sdk/client/README.md) 启动同版本的 DSH 子进程。模型适配器、工具注册表、会话存储，甚至执行循环本身都可以替换。
- **谁决定下一步？** [Agent Loop](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/core/agent-loop/README.md) 负责推进步骤。模型根据当前信息选择工具或给出回答。[Skill](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/skill/tool-skill/README.md) 按需提供操作说明，读完购物指南并不会自动下单。
- **模型记得什么？** [Session](https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/subsystems/session.md) 按顺序记录事件。每次请求只取模型可见的内容，历史过长时可[压缩为摘要](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/compaction/compaction-basic/README.md)。保留了某次对话，不代表模型每次都能看到原文。
- **谁让它再次行动？** [时间上下文](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/context/time-context/README.md) 在执行时提供时间信息，[Schedule](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/schedule/schedule/README.md) 到点投递消息。[Goal Round Driver](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/goal/goal-round-driver/README.md) 在会话空闲、允许继续且仍有轮次额度时推进已有目标。

**给 AgentSoul 的设计判断**　优先复用 DSH 的会话恢复、工具执行、定时投递和已有目标的推进机制。AgentSoul 重点决定居民此刻想做什么、哪些经历值得记住，以及收到提醒后是否仍愿意继续。若每次提醒都要重新权衡，应先交给居民判断，再决定是否开始执行。
