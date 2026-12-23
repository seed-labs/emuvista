"""观察主流程（Observation）把我做过的事和刚收到的信息整理成本轮事件。

核心问题
    这一轮我和谁发生了什么事？每件事进展到了哪一步？

模块作用
    上游的认知层传入当前时间和本轮新增信息。这里依次组织感知、身份识别、
    信念生成和事件整合，按交互对象返回本轮事件，供认知层结合过往记忆理解当前局面。
    每位居民有自己的身份表，下一轮仍能认出本轮认识的人。


一、输入示例

    Alice 在 08:00 发出请求，08:10 收到回复。认知层在 08:12 交来这两条记录。
    current_time 表示本轮观察时间，每条记录里的时间表示那条信息发生的时间。

    current_time = "08:12"
    result = [
        {
            "origin": "previous_actions",
            "source": "chat",
            "person": "usr42",
            "time": "08:00",
            "content": "能帮忙买点心吗？"
        },
        {
            "tool": "chat.inbox",
            "result": {
                "messages": [
                    {
                        "from": "usr42",
                        "ts": "08:10",
                        "content": "我是 Bob，点心我来买，预算 20 元。"
                    }
                ]
            }
        }
    ]


二、方法与处理流程

    初始化 · 每位居民执行一次

    Observation.__init__(llm=..., aliases=...)
    保存共享模型，复制初始身份表，创建轮次锁。
        └── identity.validate_aliases() 检查初始身份表中的账号与姓名

    每轮观察 · 同一居民按轮串行处理

    Observation.observe(current_time, result, trace=...)
    接收观察时间和本轮输入，返回按交互对象分组的事件及可选的临时反馈。
        │
        ├── perception.collect_records() 整理 Alice 的提问、收到的回复和身份线索
        │   → actions、incoming、identity_clues
        │
        ├── identity.update_aliases() 根据 ("usr42", "Bob") 生成本轮身份表
        ├── identity.resolve_aliases() 分别解析提问和回复，两条记录都关联到 Bob
        │
        ├── perception.prepare_observations() 分离临时反馈，标明方向并按时间排序
        │   ├── observations → 交给下一步生成信念
        │   └── feedback → 有内容时作为 action_feedback 随结果返回
        │
        ├── belief.create_beliefs() 将每条观察提炼为一句判断
        │   ├── b1 → 我问 Bob 能否帮忙购买点心。
        │   └── b2 → Bob 答应购买点心，预算 20 元。
        │
        └── event.create_events_by_counterpart() 按人物和事项整合信念
            → b1、b2 合成 Bob 名下的“点心采购”

    组装 observed → 若传入 trace，将解析后的输入和结果写入 trace["observation"]
        ↓
    保存本轮身份表 → 返回 observed 给认知层


三、输出示例

    observe() 返回一个字典。两条记录合成一件事，进展停在 Bob 答应采购这一步。

    observed = {
        "current_time": "08:12",
        "by_counterpart": {
            "Bob": [
                {
                    "event": "点心采购",
                    "description": "Bob 答应购买点心，预算 20 元。",
                    "importance": 0.5,
                    "source": ["b1", "b2"]
                }
            ]
        }
    }

    source 中的 b1 和 b2 分别指向本轮的提问和答复。没有事件时 by_counterpart 为空字典。
    如果还有临时反馈，返回值会多出 action_feedback 字段，例如 ["发送超时"]。
    本轮成功后，实例的 aliases 更新为 {"usr42": "Bob"}，该表单独保存在实例中。


四、关键设计说明

    为什么只处理本轮？
        如果 Bob 只发来“买好了”，本轮只能记录他自称已经买好。
        他买的是不是上次说的点心，留给认知层结合记忆判断。

    为什么在生成信念前先核对身份？
        Bob 在回复里才说出姓名。先看完整轮线索，较早的提问也能归到 Bob 名下。

    为什么最后才保存身份表？
        同一居民的观察按轮串行处理。若中途校验失败，后续轮次仍使用上次成功的身份表。
"""

from copy import deepcopy
from threading import Lock

from ..common.contracts import ObservationResult
from ..llm import LLM
from .belief import create_beliefs
from .event import create_events_by_counterpart
from .identity import resolve_aliases, update_aliases, validate_aliases
from .perception import collect_records, prepare_observations


class Observation:
    def __init__(self, *, llm: LLM, aliases=None):
        self.llm = llm
        self.aliases = dict(aliases or {})
        validate_aliases(self.aliases)
        self._round_lock = Lock()

    def observe(self, current_time: str, result=None, *, trace=None) -> ObservationResult:
        """只整理本轮事件。例如 Bob 说“买好了”，买的是什么留给认知层结合历史判断。"""
        with self._round_lock:
            # 信息感知
            actions, incoming, identity_clues = collect_records(self.llm, result)

            # 身份识别。后面的自我介绍也能解释前面的账号。
            aliases = update_aliases(self.aliases, identity_clues)
            actions = resolve_aliases(actions, aliases)
            incoming = resolve_aliases(incoming, aliases)

            # 信息理解。临时反馈跳过信念和事件生成。
            observations, feedback = prepare_observations(actions, incoming)
            beliefs = create_beliefs(self.llm, observations)

            # 事件整合
            events = create_events_by_counterpart(self.llm, beliefs)
            observed: ObservationResult = {"current_time": current_time, "by_counterpart": events}
            if feedback:
                observed["action_feedback"] = feedback

            if trace is not None:
                trace["observation"] = deepcopy({
                    "input": {"current_time": current_time, "previous_actions": actions,
                              "pending": incoming, "aliases": aliases},
                    "output": observed,
                })
            # 只有全部步骤成功，下一轮才使用新的身份映射。
            self.aliases = aliases
            return observed
