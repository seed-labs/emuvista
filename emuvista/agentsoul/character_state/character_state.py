"""人物状态主流程（CharacterState）合并时间变化和事件评价。

核心问题
    怎样让饥饿随时间变化，同时避免同一张收据反复触发快乐？

模块作用
    协调情绪和需求两条独立路径，完成本轮后一起保存，给认知层最强的两项有效感受。


一、输入示例

    initialize("08:00") 之后收到
    situation = {"current_time": "08:01", "by_counterpart": {"Bob": [
        {"id": "m1", "persons": ["Bob"], "event": "点心采购",
         "description": "Bob 答应采购点心，预算 20 元。", "importance": 0.7}]},
        "previous_events": {}}


二、方法与处理流程

    __init__() 保存配置，initialize() 建立两组状态和时间起点
    update(situation)
        ├── prepare_event_changes() 按时间整理变化
        ├── 逐个时间点推进情绪和需求
        │   └── 有变化时 _apply_event_changes() 调用 appraise()，两组分别应用新等级
        ├── 入睡或醒来时 reset_fatigue_anchor() 切换疲惫起点
        ├── _build_snapshot() 用 _collect_scores() 收集强度，选出最突出项
        └── 可选 _build_trace() 记录前后变化，最后提交本轮状态
    snapshot() 单独读取当前状态，不推进时间


三、输出示例

    固定回放的 selected 为 [{"key": "joy", "level": 3, "reason": "采购有进展"}]。
    完整结果还包含 scores、reasons 和 reason_events。


四、关键设计说明

    按连续强度跨组排序，取前两项再排除取整后为零的项。只驻留、没有新进展的事件不会再次送去评价。
"""

from copy import deepcopy
from datetime import datetime

from ..common.clock import parse_time
from ..common.contracts import AppraisalInput, StateSnapshot
from ..llm import LLM
from .appraisal import appraise
from .config import StateConfig
from .emotion import (
    initialize_emotions, advance_emotions_over_time, prepare_emotion_appraisal, apply_emotion_ratings,
)
from .events import prepare_event_changes
from .needs import (
    initialize_needs, advance_needs_over_time, prepare_need_appraisal, apply_meal, apply_need_ratings,
    reset_fatigue_anchor,
)
from .needs.model import NeedSignals
from .state_value import StateValue


class CharacterState:
    def __init__(self, *, llm: LLM, config: StateConfig | None = None, physical_world=False):
        self.llm = llm
        self.config = config or StateConfig()
        self._emotions: dict[str, StateValue] = {}
        self._needs: dict[str, StateValue] = {}
        self._updated_at: datetime | None = None
        self._sleeping = False
        self.physical_world = physical_world
        self._standalone_events = {}
        self.signals = NeedSignals()

    def initialize(self, current_time, *, sleeping=False):
        if self._updated_at is not None:
            raise RuntimeError("人物状态已经初始化")
        if type(sleeping) is not bool:
            raise ValueError("sleeping 应为布尔值")
        now = parse_time(current_time)
        self._emotions = initialize_emotions(now)
        self._needs = initialize_needs(now, self.config)
        self._updated_at = now
        self._sleeping = sleeping
        return self._collect_scores(self._emotions, self._needs)

    def update(self, situation: AppraisalInput, *, sleeping=None, satiety_hours=None, trace=None) -> StateSnapshot:
        if self._updated_at is None:
            raise RuntimeError("请先调用 initialize")
        if sleeping is not None and type(sleeping) is not bool:
            raise ValueError("sleeping 应为布尔值或 None")
        now = parse_time(situation["current_time"])
        if (now.tzinfo is None) != (self._updated_at.tzinfo is None) or now < self._updated_at:
            raise ValueError("时间必须单调递增且时区格式一致，跨天请使用完整日期")

        timeline, history = prepare_event_changes(situation, now, self._updated_at, self._standalone_events)
        emotions, needs = self._emotions, self._needs
        after_time = None
        for index, (at, stamp, changes) in enumerate(timeline):
            emotions = advance_emotions_over_time(
                emotions, at, baseline=self.config.emotion_baseline, half_life=self.config.emotion_half_life,
            )
            needs = advance_needs_over_time(needs, at, sleeping=self._sleeping, config=self.config)
            if trace is not None and index == 0:
                after_time = self._collect_scores(emotions, needs)
            if changes:
                emotions, needs = self._apply_event_changes(emotions, needs, changes, at, stamp)

        if satiety_hours is not None:
            needs = {**needs, "hunger": apply_meal(needs["hunger"], now, satiety_hours, self.config)}
        if sleeping is not None and sleeping != self._sleeping:
            needs = reset_fatigue_anchor(needs, now)

        snapshot = self._build_snapshot(emotions, needs)
        if trace is not None:
            trace["character_state"] = self._build_trace(situation, sleeping, after_time, snapshot)

        self.signals.check(now, snapshot["scores"]["needs"], idle=False)
        self._emotions, self._needs = emotions, needs
        self._updated_at = now
        if history is not None:
            self._standalone_events = history
        if sleeping is not None:
            self._sleeping = sleeping

        return snapshot

    def _apply_event_changes(self, emotions, needs, changes, at, stamp):
        changed_ids = {event["id"] for event in changes}
        state = {
            "emotion": prepare_emotion_appraisal(emotions, changed_ids),
            "needs": prepare_need_appraisal(needs, changed_ids),
        }
        ratings = appraise(self.llm, {"current_time": stamp, "state": state, "events": changes})
        emotions = apply_emotion_ratings(emotions, ratings["emotion"], changed_ids, at)
        needs = apply_need_ratings(needs, ratings["needs"], changed_ids, at, physical_world=self.physical_world)
        return emotions, needs

    @staticmethod
    def _collect_scores(emotions, needs):
        return {
            "emotion": {key: value.score for key, value in emotions.items()},
            "needs": {key: value.score for key, value in needs.items()},
        }

    def snapshot(self) -> StateSnapshot:
        if self._updated_at is None:
            raise RuntimeError("人物状态尚未初始化")
        return self._build_snapshot(self._emotions, self._needs)

    def _build_snapshot(self, emotions, needs) -> StateSnapshot:
        values = {**emotions, **needs}
        strongest = sorted(values, key=lambda key: values[key].score, reverse=True)[:2]
        selected = [
            {"key": key, "level": values[key].level, "reason": values[key].reason}
            for key in strongest if values[key].level
        ]
        return {
            "scores": self._collect_scores(emotions, needs),
            "reasons": {key: value.reason for key, value in values.items()},
            "reason_events": {key: value.event_id for key, value in values.items()},
            "selected": selected,
        }

    def _build_trace(self, situation, sleeping, after_time, snapshot):
        previous = {**self._emotions, **self._needs}
        return {
            "input": {
                "situation": deepcopy(situation),
                "previous": self._collect_scores(self._emotions, self._needs),
                "previous_reasons": {key: value.reason for key, value in previous.items()},
                "previous_time": self._updated_at.isoformat(),
                "was_sleeping": self._sleeping,
                "sleeping": sleeping,
            },
            "after_time": after_time,
            "output": deepcopy(snapshot["scores"]),
            "reasons": snapshot["reasons"].copy(),
            "reason_events": snapshot["reason_events"].copy(),
            "selected": deepcopy(snapshot["selected"]),
        }
