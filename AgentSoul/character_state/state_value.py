"""单项状态（StateValue）维护强度、起点和来源。

核心问题
    强度有小数，模型只给整数等级，怎样保留已经累积的变化？

模块作用
    情绪和需求共享同一份单项记录格式，具体时间计算由各自的模块完成。


一、输入示例

    某项需求经过时间计算后 score 为 1.2。本次模型回复
    rating = {"score": 1, "reason": None, "event_id": None}


二、方法与处理流程

    with_time_score() 接收连续值，level 用四舍五入得到当前等级
        └── 等级归零时清掉过期的原因和来源
    to_appraisal_input() 只附上本轮相关的原因和事件编号
    with_appraisal() 用 _updated_reason() 更新原因和来源
        ├── 等级不变 → 保留连续值与原起点
        └── 等级改变 → 用本轮时间和新等级重新起算


三、输出示例

    本例返回的新记录仍有 score == 1.2、level == 1。若改评为 2，新的起算强度变为 2。


四、关键设计说明

    原记录保持不变。时间变化和事件评价都先生成新值，再由主流程统一提交。
"""

import math
from dataclasses import dataclass, replace
from datetime import datetime


@dataclass(frozen=True)
class StateValue:
    anchor_time: datetime
    anchor_score: float = 0
    score: float = 0
    reason: str | None = None
    event_id: str | None = None

    @property
    def level(self) -> int:
        return math.floor(self.score + 0.5)

    def with_time_score(self, score: float) -> "StateValue":
        value = replace(self, score=score)
        if value.level == 0 and self.reason is not None:
            return replace(value, reason=None, event_id=None)
        return value

    def to_appraisal_input(self, changed_ids: set[str]) -> dict:
        related = self.event_id in changed_ids
        return {
            "score": self.level,
            "reason": self.reason if related else None,
            "event_id": self.event_id if related else None,
        }

    def with_appraisal(self, rating: dict, changed_ids: set[str], now: datetime) -> "StateValue":
        reason, event_id = self._updated_reason(rating, changed_ids)
        if rating["score"] == self.level:
            return replace(self, reason=reason, event_id=event_id)
        return StateValue(anchor_time=now, anchor_score=rating["score"], score=rating["score"],
                          reason=reason, event_id=event_id)

    def _updated_reason(self, rating: dict, changed_ids: set[str]) -> tuple[str | None, str | None]:
        level = rating["score"]
        same_event = self.event_id in changed_ids
        if not level:
            return None, None
        if level < self.level:
            return (None, None) if same_event else (self.reason, self.event_id)
        if level > self.level or same_event or (rating["reason"] and not self.reason):
            return rating["reason"], rating["event_id"]
        return self.reason, self.event_id
