"""需求（Needs）维护饥饿、疲惫、不安全感和社交渴望，供人物状态模块选择当前最强的感受。

核心问题
    现在我有哪些需要？时间过去后它们变得多强？刚发生的事又满足了哪些需要？

模块作用
    本文件导出需求模块的方法。上一级 CharacterState 保存每位居民的状态并安排调用顺序。
    以下沿用读书会回放的第 17 轮，其他文件也用这顿午餐展示各自的输入和输出。


一、输入示例

    13:00 饥饿约为 3.16。13:01，居民记录了吃完午饭的感受。
    下方是 CharacterState.update() 收到的情景。

    situation = {
        "current_time": "13:01",
        "by_counterpart": {
            "self": [{
                "id": "m3", "event": "午餐", "persons": ["self"], "importance": 0.1,
                "description": "日志记录吃完午饭后已很饱、一点也不饿。"
            }]
        },
        "previous_events": {}
    }


二、方法与处理流程

    CharacterState.initialize() 在 08:00 启动时调用一次
        └── model.initialize_needs() 建立四项需求，按配置初始化饥饿

    CharacterState.update() 接收本轮情景
        ├── 按时间顺序处理各个时间点
        │   ├── update.advance_needs_over_time() 先推进到当前时间点
        │   │   └── time_change.calculate_need_score() 按各自的规则计算强度
        │   └── 有事件变化时 → CharacterState._apply_event_changes()
        │       ├── appraisal.prepare_need_appraisal() 准备当前等级和相关原因
        │       ├── 上一级 character_state/appraisal.py 的 appraise() 联合评价情绪和需求
        │       └── update.apply_need_ratings() 按模型给出的等级更新需求
        ├── 若本轮切换睡眠状态 → update.reset_fatigue_anchor() 记录切换时的疲惫值
        └── CharacterState._build_snapshot() 汇总情绪和需求，选出最多两项突出状态
        ↓
    返回 snapshot → 认知层使用突出状态组织提示词，完整需求留到下一轮继续更新


三、输出示例

    摘出本轮快照的需求分数和突出状态。

    snapshot["scores"]["needs"] = {
        "hunger": 0, "fatigue": 1.1092397361965811, "insecurity": 0, "social": 0.5016666666666667
    }
    snapshot["selected"] = [
        {"key": "fatigue", "level": 1, "reason": None},
        {"key": "social", "level": 1, "reason": None}
    ]


四、关键设计说明

    为什么饥饿降到 0，其他需求没有跟着归零？
        这条记录只说明已经吃饱。疲惫和社交渴望仍按各自的时间起点继续变化。
        两项取整后都是 1 级，排序时使用连续强度，疲惫排在前面。
"""

from .appraisal import NEED_APPRAISAL, NEED_DIMENSIONS, prepare_need_appraisal
from .model import NEEDS, NEED_RATINGS, initialize_needs
from .update import advance_needs_over_time, apply_meal, apply_need_ratings, reset_fatigue_anchor

__all__ = [
    "NEEDS", "NEED_RATINGS", "NEED_DIMENSIONS", "NEED_APPRAISAL",
    "initialize_needs", "advance_needs_over_time", "prepare_need_appraisal", "apply_need_ratings",
    "apply_meal", "reset_fatigue_anchor",
]
