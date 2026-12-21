"""跨模块数据结构（Contracts）给同一条经历在不同阶段的字典约定字段。

核心问题
    Alice 在 08:05 收到收据，08:06 没收到新消息。为什么还会想起这件事，却不会再为它评分？

模块作用
    这里用 TypedDict 说明调用方交给下游的普通字典。实际生成、转换和校验由各模块完成。
    读下面的例子时，冒号右侧的类型名说明数据格式。b1 是本轮信念，m1 是跨轮保存的情节。


一、输入示例

    08:01 的旧承诺和 08:05 的新观察来自七轮回放。

    old: StoredEvent = {
        "id": "m1", "persons": ["Bob"], "event": "点心采购",
        "description": "Bob 答应采购点心，预算 20 元。", "importance": 0.7
    }
    observed: ObservationResult = {
        "current_time": "08:05",
        "by_counterpart": {"Bob": [{
            "event": "点心采购", "description": "Bob 称买了点心，发来 18 元收据。",
            "importance": 0.6, "source": ["b1"]
        }]}
    }


二、方法与处理流程

    观察模块 · 由 Belief 生成 ObservedEvent，按交互对象放入 ObservationResult
        ↓
    认知层 · Situation.integrate() 查前情，确认本轮线索接续 m1
        ├── SituationResult 给联想和展示，CurrentEvent 保留本轮与历史来源
        ├── 写回记忆时去掉临时来源，返回有变化的 StoredEvent
        └── AppraisalInput 给人物状态模块，同时携带变化项和历史摘要
        ↓
    下一轮 · 没有新进展，RecentEvent 保留此前看到的情景及时间
        ├── RecallRequest 把仍然可见的编号交给记忆模块
        └── AppraisalInput 只交付这次的时间和空的变化集
            ↓
    人物状态 · StateSnapshot 保存强度、原因、来源及最多两个 SelectedState


三、输出示例

    08:05，三个去向共用同一份最新描述。

    updated: StoredEvent = {
        "id": "m1", "persons": ["Bob"], "event": "点心采购",
        "description": "Bob 称点心已买好，发来 18 元收据，预算为 20 元。", "importance": 0.6
    }
    event: CurrentEvent = {**updated, "source": ["b1", "m1"]}
    situation: SituationResult = {
        "type": "observation", "current_time": "08:05", "by_counterpart": {"Bob": [event]}
    }
    appraisal: AppraisalInput = {
        "current_time": "08:05", "by_counterpart": {"Bob": [updated]}, "previous_events": {"m1": old}
    }

    08:06，只有驻留事件。交给联想和状态评价的两份输入开始不同。

    recent: RecentEvent = {
        "id": "m1", "person": "Bob", "observed_at": "08:05",
        "event": "点心采购", "description": updated["description"]
    }
    visible: SituationResult = {
        "type": "observation", "current_time": "08:06", "by_counterpart": {}, "recent_events": [recent]
    }
    recall: RecallRequest = {"current_time": "08:06", "event_ids": ["m1"]}
    quiet: AppraisalInput = {"current_time": "08:06", "by_counterpart": {}, "previous_events": {}}


四、关键设计说明

    同名字段为什么有时为空？
        SituationResult.by_counterpart 表示本轮看到的事件，recent_events 另列此前的观察。
        AppraisalInput.by_counterpart 只列实质进展。空轮仍推进时间，旧事不再触发一次模型评价。

    如何分辨人物字段？
        StoredEvent.persons 保存全部参与人，RecentEvent.person 只保存该记录的分组对象。
        对照 tests/cognition/V0.2/result/03_progress.json 可以逐轮检查。
"""

from typing import TypedDict


class Belief(TypedDict):
    """一条观察支持的判断。id 只在本轮有效，counterpart 是交互对象。"""
    id: str
    counterpart: str
    belief: str


class Summary(TypedDict):
    """所有事件共用的两个文本字段。event 是标题，description 是进展。"""
    event: str
    description: str


class ObservedEvent(Summary):
    source: list[str]  # 本轮信念编号，如 ["b1", "b2"]
    importance: float


class StoredEvent(Summary):
    """传给状态模块的新旧情节摘要。完整的记忆单元另有时间、实体等字段。"""
    id: str
    persons: list[str]
    importance: float


class CurrentEvent(StoredEvent):
    source: list[str]  # 接续时再带上旧事件编号，如 ["b1", "m1"]


class RecentEvent(Summary):
    """驻留中的旧事。observed_at 是上次实质进展的观察时间。"""
    id: str
    person: str
    observed_at: str


class _Feedback(TypedDict, total=False):
    """可选的临时行动反馈，供当前情景展示。"""
    action_feedback: list[str]


class ObservationResult(_Feedback):
    """观察模块交出的本轮事件，还没有接续历史情节。"""
    current_time: str
    by_counterpart: dict[str, list[ObservedEvent]]


class _Context(_Feedback, total=False):
    """情景可携带行动反馈和驻留事件。两项都允许省略。"""
    recent_events: list[RecentEvent]


class SituationResult(_Context):
    """认知层整合后的可见情景。新观察与驻留事件分开保存。"""
    current_time: str
    by_counterpart: dict[str, list[CurrentEvent]]
    type: str


class RecallRequest(TypedDict):
    current_time: str
    event_ids: list[str]  # 认知层排好顺序，记忆模块按编号读取最新单元


class AppraisalInput(TypedDict):
    """本轮需要评价的变化。接续时可按 m 编号从 previous_events 读取原摘要。"""
    current_time: str
    by_counterpart: dict[str, list[StoredEvent]]
    previous_events: dict[str, StoredEvent]


class SelectedState(TypedDict):
    """选中状态的一项，level 是显示用的整数等级，reason 可以为空。"""
    key: str
    level: int
    reason: str | None


class StateSnapshot(TypedDict):
    """scores 保留连续强度，reason_events 记录原因来自哪件事，selected 供生成文本。"""
    scores: dict[str, dict[str, float]]
    reasons: dict[str, str | None]
    reason_events: dict[str, str | None]
    selected: list[SelectedState]
