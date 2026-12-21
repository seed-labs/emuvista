"""情绪更新（Update）先计算时间带来的变化，再根据事件评价更新强度和原因。

核心问题
    上次的感受还剩多少？新消息改变了哪些感受？下一次衰减要从什么时候算起？

模块作用
    CharacterState.update() 按时间推进六种情绪。有事件变化时，主流程再组织模型评价，
    把已经校验的情绪评分交回来。这里的两个方法分别返回新的情绪字典。


一、输入示例

    第一阶段接收上一轮 08:09 的状态。以下只展开快乐一项。

    emotions = {
        "joy": StateValue(anchor_time=datetime(2000, 1, 1, 8, 5), anchor_score=2,
                          score=1.909683207820833, reason="场地申请批下来了", event_id="m1")
    }
    now = datetime(2000, 1, 1, 8, 12)
    baseline = 0
    half_life = 1

    第二阶段接收第一阶段的结果和海报印好（m2）后的模型评分。

    ratings = {"joy": {"score": 3, "reason": "海报已印好", "event_id": "m2"}}
    changed_ids = {"m2"}


二、方法与处理流程

    第一阶段 · advance_emotions_over_time(emotions, now, baseline=baseline, half_life=half_life)
        ├── 分别从每项的 anchor_time 算到 now，快乐已经过 7 分钟
        ├── decay.decay_emotion() 从 anchor_score 算出当前连续强度
        └── StateValue.with_time_score() 更新 score，保留起算值和起算时间
            └── 若取整后降至 0，清除原有原因与来源事件
        ↓
    返回 advanced → 没有事件变化时，本时间点的情绪更新到此结束
        ↓
    有变化时，CharacterState._apply_event_changes() 准备评价输入并取得模型评分
        ↓
    第二阶段 · apply_emotion_ratings(advanced, ratings, changed_ids, now)
        └── 逐项调用 StateValue.with_appraisal()，将新评分与当前整数等级比较
            ├── _updated_reason() 根据等级变化和事件归属，保留、替换或清除原因
            ├── 等级相同 → 保留连续强度和原起算时间，原因仍可更新
            └── 等级改变 → 用新等级作为起算值，从 now 开始下一段衰减
        ↓
    返回更新后的情绪字典 → CharacterState 在本轮处理成功后保存


三、输出示例

    第一阶段 · 时间推进到 08:12，仍保留场地获批的影响。

    advanced = {
        "joy": StateValue(anchor_time=datetime(2000, 1, 1, 8, 5), anchor_score=2,
                          score=1.8446323871718784, reason="场地申请批下来了", event_id="m1")
    }

    第二阶段 · 快乐由 2 级升到 3 级，原因改为海报印好。

    emotions = {
        "joy": StateValue(anchor_time=datetime(2000, 1, 1, 8, 12), anchor_score=3,
                          score=3, reason="海报已印好", event_id="m2")
    }


四、关键设计说明

    如果模型仍给 2 级，为什么保留 1.8446 这个小数？
        2 是模型看到的四舍五入结果。每次同分都写回 2，会反复抹去已经发生的衰减。
        保留连续强度和 08:05 的起算时间，下一轮就能继续沿原来的曲线变化。
"""

from datetime import datetime

from ..state_value import StateValue
from .decay import decay_emotion


def advance_emotions_over_time(emotions: dict[str, StateValue], now: datetime, *,
                               baseline: int, half_life: float) -> dict[str, StateValue]:
    advanced = {}
    for key, emotion in emotions.items():
        elapsed_hours = (now - emotion.anchor_time).total_seconds() / 3600
        score = decay_emotion(emotion.anchor_score, elapsed_hours, baseline=baseline, half_life=half_life)
        advanced[key] = emotion.with_time_score(score)
    return advanced


def apply_emotion_ratings(emotions: dict[str, StateValue], ratings: dict,
                          changed_ids: set[str], now: datetime) -> dict[str, StateValue]:
    return {
        key: emotion.with_appraisal(ratings[key], changed_ids, now)
        for key, emotion in emotions.items()
    }
