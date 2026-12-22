"""情绪建模（Model）定义六种情绪及其评分用语，为每种情绪建立初始状态。

核心问题
    我会有哪些感受？刚开始运行时，各自的强度、原因和起算时间是什么？

模块作用
    CharacterState.initialize() 在居民启动时调用 initialize_emotions()。
    这里还提供 EMOTIONS 和 EMOTION_RATINGS，供上一级评价模块构建评分提示词。


一、输入示例

    读书会回放从 08:00 开始。调用方已将实验时间转为 datetime。

    now = datetime(2000, 1, 1, 8, 0)


二、方法与处理流程

    initialize_emotions(now)
        ├── 遍历 EMOTIONS 中的快乐、悲伤、恐惧、厌恶、愤怒和惊讶
        └── 分别创建 StateValue(anchor_time=now)
            ├── score 和 anchor_score 默认为 0
            └── reason 和 event_id 默认为 None
        ↓
    返回 emotions → CharacterState 保存为 _emotions，供后续各轮更新


三、输出示例

    emotions = {
        "joy": StateValue(anchor_time=now),
        "sadness": StateValue(anchor_time=now),
        "fear": StateValue(anchor_time=now),
        "disgust": StateValue(anchor_time=now),
        "anger": StateValue(anchor_time=now),
        "surprise": StateValue(anchor_time=now)
    }

    展开其中一项，emotions["joy"] 的初始值为
    StateValue(anchor_time=now, anchor_score=0, score=0, reason=None, event_id=None)


四、关键设计说明

    为什么同时保存 anchor_score 和 score？
        假设 08:05 场地获批后快乐变为 2，08:09 时已衰减到约 1.910。
        anchor_score 仍为 2，anchor_time 仍是 08:05，score 保存当下的 1.910。
        EMOTION_RATINGS["joy"][2] 给模型的含义是“我有些开心”。
"""

from datetime import datetime

from ..state_value import StateValue


EMOTIONS = {
    "joy": "快乐",
    "sadness": "悲伤",
    "fear": "恐惧",
    "disgust": "厌恶",
    "anger": "愤怒",
    "surprise": "惊讶",
}

EMOTION_RATINGS = {
    "joy": ("我没有感到快乐", "我略感愉快", "我有些开心", "我明显感到高兴", "我感到非常喜悦", "我欣喜若狂"),
    "sadness": ("我没有感到悲伤", "我略感失落", "我有些难过", "我清楚地感到悲伤", "我非常伤心", "我感到极度悲痛"),
    "fear": ("我没有感到害怕", "我隐约有点担心", "我有些害怕", "我明显感到恐惧", "我非常害怕", "我感到极度恐惧"),
    "disgust": ("我没有感到厌恶", "我略有抵触", "我有些反感", "我明显感到厌恶", "我非常厌恶", "我感到极度厌恶"),
    "anger": ("我没有生气", "我略有不满", "我有些生气", "我明显感到愤怒", "我非常愤怒", "我内心的愤怒到了极点"),
    "surprise": ("我不感到意外", "我略感意外", "我有些惊讶", "我明显感到吃惊", "我非常震惊", "我震惊到了极点"),
}


def initialize_emotions(now: datetime) -> dict[str, StateValue]:
    return {key: StateValue(anchor_time=now) for key in EMOTIONS}
