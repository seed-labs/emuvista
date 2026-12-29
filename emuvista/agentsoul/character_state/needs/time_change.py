"""时间变化（Time Change）按需求类型计算经过一段时间后的连续强度。

核心问题
    即使没有收到新消息，为什么我也会饿、会累，而不安全感可以保持不变？

模块作用
    update.advance_needs_over_time() 算出每项需求各自经过的小时数，再调用本文件。
    这里只计算时间的影响。午餐是否让我感到饱，留给后续的事件评价。


一、输入示例

    08:00 初始化后，饥饿一直没有因事件重新评分。先计算 13:01 进食记录生效前的饥饿。

    key = "hunger"
    initial_score = 0
    elapsed_hours = 5 + 1 / 60
    sleeping = False
    config = StateConfig()    # 默认 meal_scale=5，meal_shape=2


二、方法与处理流程

    calculate_need_score(key, initial_score, elapsed_hours, sleeping=sleeping, config=config)
        ├── hunger 饥饿 → 从 5 减去起始饥饿得到饱腹感，计算它还剩多少，再换回饥饿
        ├── fatigue 疲惫
        │   ├── 清醒 → 按 wake_tau 逐渐接近 5
        │   └── 睡眠 → 按 sleep_tau 逐渐回到 0
        ├── social 社交渴望 → 每小时增加 social_growth，最高为 5
        └── insecurity 不安全感 → 保持起始值，等待事件带来变化
        ↓
    返回 score → update.py 通过 StateValue.with_time_score() 保存连续强度


三、输出示例

    score = 3.1728449592070778

    此时饥饿约为 3.17。若这次没有午餐等新进展，这个值就会保留到本轮结束。


四、关键设计说明

    为什么从 08:00 算了 5 小时 1 分钟，而上一轮在 13:00？
        initial_score 取自 08:00 的起算值。按同一起点计算，期间观察多少次都不会改变饥饿曲线。
        午餐使饥饿降至 0 后，下一轮就会从 13:01 重新起算。
"""

import math

from ..config import StateConfig


def calculate_need_score(key: str, initial_score: float, elapsed_hours: float, *,
                         sleeping: bool, config: StateConfig) -> float:
    if key == "hunger":
        fullness = (5 - initial_score) * math.exp(-((elapsed_hours / config.meal_scale) ** config.meal_shape))
        return 5 - fullness

    if key == "fatigue":
        if sleeping:
            return initial_score * math.exp(-elapsed_hours / config.sleep_tau)
        return 5 - (5 - initial_score) * math.exp(-elapsed_hours / config.wake_tau)

    if key == "social":
        return min(5, initial_score + config.social_growth * elapsed_hours)

    return initial_score
