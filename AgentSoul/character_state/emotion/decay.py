"""自然衰减（Decay）计算经过一段时间后，单项情绪还剩多少强度。

核心问题
    08:05 场地获批时我的快乐是 2。到 08:12，先不考虑海报的消息，还剩多少？

模块作用
    update.advance_emotions_over_time() 为每种情绪算出经过的小时数，
    再调用这里的公式。这里只返回一个数，原因和起算时间由调用方维护。


一、输入示例

    initial_score = 2        # 起算时的快乐强度
    elapsed_hours = 7 / 60   # 从 08:05 到 08:12，经过 7 分钟
    baseline = 0             # 情绪逐渐接近的水平
    half_life = 1            # 每过 1 小时，与基线的差距缩小一半


二、方法与处理流程

    decay_emotion(initial_score, elapsed_hours, baseline=baseline, half_life=half_life)
        ├── 算出剩余比例 remaining = 0.5 ** (elapsed_hours / half_life)
        └── 将起始强度与基线的差乘以该比例，再加回基线
        ↓
    返回连续强度 → update.py 将它写入该项情绪的 score


三、输出示例

    score = 1.8446323871718784

    若再过一段时间，正好到 09:05，且期间没有重新评分，快乐将降到 1。


四、关键设计说明

    为什么用 7 分钟，上一轮 08:09 距今只有 3 分钟？
        传入的 2 是 08:05 的分数，经过的时间也要从 08:05 起算。
        无论中间查看几次，只要起算值没有变化，08:12 算出的强度就相同。
"""

def decay_emotion(initial_score: float, elapsed_hours: float, *,
                  baseline: int, half_life: float) -> float:
    remaining = 0.5 ** (elapsed_hours / half_life)
    return baseline + (initial_score - baseline) * remaining
