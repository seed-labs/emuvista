# AgentSoul V0.3

AgentSoul 为每位居民维护当前情景、记忆、情绪与需求。宿主传入时间和本轮新增信息，取回一段可供决策模型参考的中文文本。宿主负责通知、计时、决策与工具执行。

DSH 插件在每台设备上维护一个常驻的 AgentSoul 实例。会话空闲时人物状态继续演化，显著变化可以唤醒居民。决策前，插件提供认知参考，由宿主模型选择行动。参见 [AgentSoul 与 DSH 融合设计](../../docs/agent-service/agentsoul-dsh-design.md)。

## 本轮如何处理

1. [信息感知](observation/perception/perception.py) 解析通知、行动和回执，保留账号线索、上下文和原始顺序。未匹配到本地规则的片段集中提取。
2. [信息理解](observation/comprehension/comprehension.py) 在本地整理明确事实与短对话，其余材料按顺序分批交给模型，得到本轮事项列表。
3. [记忆](memory/application/observations.py) 检索和接续往事，写回新进展。[认知层](cognition/cognition.py) 组织驻留事项、联想和人物状态，交付中文决策参考。

默认使用 V0.3。仅在回放旧信念与事件流程时传入 `legacy_observation=True`。宿主可在创建实例时显式传入 `persona=`，提供姓名、背景和本人账号。无参 `create()` 仍然有效，不自动载入访谈材料。

## 接入

从包含 `emuvista/agentsoul/` 的父目录运行 `python -m pip install -r emuvista/agentsoul/requirements.txt`，并确保该父目录在 Python 导入路径中。

宿主提供支持同步调用 `llm.generate_json(messages, *, schema=None)` 的对象。该方法接收消息列表，返回符合给定结构的 Python 字典。如果宿主已有返回文本的生成函数，也可以使用 [LLM 适配器](llm.py) 包装。

```python
from emuvista.agentsoul import AgentSoul

# 每位居民创建一个实例，跨轮复用。llm 由宿主提供。
soul = AgentSoul(llm=llm)

# 传入工具返回
prompt = soul.update(time="08:00", result={
    "tool": "chat.inbox",
    "result": {"messages": [{"from": "usr42", "content": "我是 Bob，我负责采购点心。"}]},
})

# 也可以传入已整理的记录
prompt = soul.update(time="08:05", result={
    "source": "chat", "person": "Bob", "content": "点心买好了，花了 18 元。",
})

# 空闲时只推进状态，不消耗短期驻留轮数
state = soul.advance("08:10")

# 决策前即使没有新事件，也读取此刻的认知参考
prompt = soul.update(time="08:12", result=None)
```

## 初始饥饿

`AgentSoul(llm=llm, physical_world=True, initial_hunger=3)` 在第一次计时后从 3 分开始。范围为 0–5，默认 0。宿主也可在编译前调用 `agent.setInitialHunger(3)`。分值保存在独立的 `soul` 配置中，由 AgentSoul 动态表达当前感受。恢复存档时保留已保存的分值和提醒时间。

## 进食和睡眠

启用 `game.command` 的宿主用 `AgentSoul(llm=llm, physical_world=True)` 初始化。收到 EmuVistaSim 成功回执后，按居民串行调用下列接口，照常将动作结果交给下一轮 `update()`。

```python
if reply.get("action_status") == "completed" and "physical_event" in reply:
    applied = soul.apply_physical_event(clock.now().isoformat(), reply["physical_event"])
```

`eat` 抵消 `satiety_hours` 小时的饥饿积累。`sleep` 和 `wake` 切换疲惫公式。接口首次应用返回 `True`，重复的 `event_id` 返回 `False`。宿主调用 `save()` 时，事件编号与状态一同保存。接入物理世界后，模型对事件的评价不再改变饥饿和疲惫。

接入游戏的居民执行 `sleep` 时，游戏客户端用 [sleep_check()](checkpoint.py) 从最近一次疲劳起点推算当前分值。低于 1 分时不能占床。起床回执尚未存档时，游戏会拒绝使用旧状态再次入睡。

睡眠时，`advance(time, idle=...)` 在疲劳降至 0.05 或以下时返回 `natural_wake=True`。宿主执行 `wake`，收到成功回执后才切换到清醒状态。DSH 在时钟推送时检查，LangChain 在决策前和休息等待期间检查。两个阈值见 [StateConfig](character_state/config.py)。

## 运行约定

- 内置模型客户端保留 120 秒连接超时，不设响应读取时限。仅理解请求附加 `chat_template_kwargs={"enable_thinking": false}`。请求日志保留阶段、耗时和用量，不记录提示词及回复正文。
- 每轮只传新增信息，多条输入使用列表。用返回的 `str` 替换上一轮的参考文本。宿主负责去重。
- 时间按先后顺序传入。跨日运行从第一轮起使用完整的 ISO 8601 日期时间，时区格式保持一致。
- 默认使用 `BAAI/bge-small-zh-v1.5` 编码记忆。首次使用可能下载模型，离线运行需提前缓存，或在初始化时传入 `embed(texts)`，按输入顺序返回等维向量。
- 情节记忆即时写入。默认每隔 1800 秒模拟时间，在下一次更新时检查是否需要后台整理。可用 `memory_seconds` 调整。共用的模型客户端及编码器需支持并发。
- 前台更新失败时，使用相同时间和相同输入重试。后台整理失败会记录警告，后续更新会重试。已成功返回提示词的输入无需重新投递。
- 调试时可传入空字典 `trace={}` 收集各阶段记录。记录可能包含原始消息，按宿主的数据保护要求处理。

## 代码入口

[组件接口](agent_soul.py) · [认知层](cognition/cognition.py) · [观察](observation/observation.py) · [记忆](memory/application/memory.py) · [人物状态](character_state/character_state.py) · [数据结构](common/contracts.py)
