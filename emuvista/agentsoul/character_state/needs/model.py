"""需求建模（Model）定义四种需求、各级感受和初始值。

核心问题
    居民启动时需要跟踪什么？每一项的 0 分和 5 分分别代表什么？

模块作用
    CharacterState.initialize() 调用 initialize_needs() 建立初始需求。
    上一级评价模块读取 NEEDS 和 NEED_RATINGS，告诉模型每种强度对应怎样的感受。


一、输入示例

    读书会回放从 08:00 开始，调用方已将时间转为 datetime。

    now = datetime(2000, 1, 1, 8, 0)


二、方法与处理流程

    initialize_needs(now)
        ├── 遍历 NEEDS 中的饥饿、疲惫、不安全感和社交渴望
        └── 为每一项创建独立的 StateValue(anchor_time=now)
            ├── anchor_score 和 score 初始均为 0
            └── reason 和 event_id 初始均为 None
        ↓
    返回 needs → CharacterState 保存为 _needs，后续各轮沿用


三、输出示例

    needs = {
        "hunger": StateValue(anchor_time=now),
        "fatigue": StateValue(anchor_time=now),
        "insecurity": StateValue(anchor_time=now),
        "social": StateValue(anchor_time=now)
    }

    以饥饿为例，anchor_time 和 anchor_score 记录从何时、从几分开始算。
    score 记录此刻的强度。到 13:00，起点仍是 08:00 的 0 分，当前强度约为 3.16。


四、关键设计说明

    分数越高代表什么？
        分数表示需要有多强烈。NEED_RATINGS["hunger"][0] 是“我完全不饿”，
        第 5 级是“我感到极度饥饿”。不安全感同样越高越缺乏保障。
        初始饥饿由居民配置指定，默认 0。其余需求从 0 开始。
"""

import math
from datetime import datetime, timedelta

from ..config import StateConfig
from ..state_value import StateValue

NEEDS = {"hunger": "饥饿", "fatigue": "疲惫", "insecurity": "不安全感", "social": "社交渴望"}

NEED_RATINGS = {
    "hunger": ("我完全不饿", "我刚有一点饿意", "我有些饿了", "我明显感到饥饿", "我非常饿", "我感到极度饥饿"),
    "fatigue": ("我精力充沛", "我略有倦意", "我有些累了", "我明显感到疲惫", "我非常疲惫", "我感到精疲力竭"),
    "insecurity": ("我很有安全感", "我略有些不踏实", "我有些缺乏安全感", "我明显感到缺少保障", "我非常缺乏安全感", "我感到极度缺乏安全保障"),
    "social": ("我当下没有社交需求", "我略微想找人说说话", "我有些想念与人交流的感觉", "我明显渴望有人陪伴", "我非常渴望交流和回应", "我此刻极其渴望有人陪在身边"),
}


def initialize_needs(now: datetime, config: StateConfig | None = None) -> dict[str, StateValue]:
    config = config or StateConfig()
    needs = {key: StateValue(anchor_time=now) for key in NEEDS}
    score = config.initial_hunger
    if score == 5:
        # 饥饿曲线渐近于 5，没有有限逆值。进食时沿用满级存档的处理。
        needs["hunger"] = StateValue(anchor_time=now, anchor_score=score, score=score)
    elif score:
        # 反推空腹时长。微秒向上取整，避免恰好 3 分的居民跌到提醒阈值以下。
        hours = config.meal_scale * (-math.log1p(-score / 5)) ** (1 / config.meal_shape)
        elapsed = timedelta(microseconds=math.ceil(hours * 3_600_000_000))
        needs["hunger"] = StateValue(anchor_time=now - elapsed, score=score)
    return needs


class NeedSignals:
    """需求持续超过阈值时按仿真时间提醒，缓解后重新计时。"""

    threshold = 3.0
    interval = timedelta(minutes=30)
    messages = {'hunger': '我饿了。', 'fatigue': '我很累。', 'social': '我想找人聊聊。', 'insecurity': '我有些不安。'}

    def __init__(self):
        self.last = {}

    def check(self, now, scores, idle):
        due = []
        for key, score in scores.items():
            if score < self.threshold:
                self.last.pop(key, None)
            elif idle and (key not in self.last or now - self.last[key] >= self.interval):
                due.append(key)
                self.last[key] = now
        return due
