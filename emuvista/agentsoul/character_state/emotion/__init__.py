"""情绪（Emotion）提供六种情绪的初始化、自然衰减、事件评价准备和评分写回方法。

核心问题
    过去的感受还剩多少？刚发生的事又让我产生了什么感受？

模块作用
    本文件导出下列方法，调用顺序由上一级的 CharacterState 控制。
    六种情绪保存在居民各自的 CharacterState 实例中。


一、输入示例

    读书会回放第 11 轮。08:05 场地获批（m1），快乐升到 2，惊讶升到 1。
    08:12，Carol 告知我海报已印好（m2）。主流程将新旧描述整理成下面这组变化。

    current_time = "08:12"
    changes = [{
        "id": "m2",
        "previous": {"person": "Carol", "event": "读书会海报地点修改确认",
                     "description": "Carol 称已把读书会海报地点改成 B205，20 张海报尚未印，等我最后确认。"},
        "current": {"person": "Carol", "event": "读书会海报印制",
                    "description": "Carol 称改为 B205 的 20 张读书会海报已全部印好并放在前台。"}
    }]


二、方法与处理流程

    CharacterState.initialize() 在 08:00 启动时调用一次
        └── model.initialize_emotions() 为六种情绪分别建立初始状态

    CharacterState.update() 按时间顺序处理本轮的每个时间点
        ├── update.advance_emotions_over_time() 先算此刻还剩多少情绪
        │   └── decay.decay_emotion() 逐项计算连续强度
        └── 有事件变化时 → CharacterState._apply_event_changes()
            ├── appraisal.prepare_emotion_appraisal() 准备整数等级和相关原因
            ├── 上一级 character_state/appraisal.py 的 appraise() 联合评价情绪和需求
            └── update.apply_emotion_ratings() 把本次情绪评价写入新状态
        ↓
    CharacterState._build_snapshot() 汇总情绪与需求，由 update() 返回本轮快照


三、输出示例

    08:12 的快照中，六种情绪都保留了分数。以下两项进入最终选出的状态。

    snapshot["scores"]["emotion"] = {
        "joy": 3, "sadness": 0.0, "fear": 0.0, "disgust": 0.0, "anger": 0.0, "surprise": 2
    }
    snapshot["selected"] = [
        {"key": "joy", "level": 3, "reason": "海报已印好"},
        {"key": "surprise", "level": 2, "reason": "海报提前印好了"}
    ]


四、关键设计说明

    为什么没有新事件时感受也会变化？
        时间推进会让情绪逐渐回到基线。只有事件出现变化时，才额外请求模型评价。

    情绪原因能直接当作事实吗？
        示例中的“提前”来自回放中的模型判断。消息没有给出约定时间，不能据此认定提前完工。
"""

from .appraisal import EMOTION_APPRAISAL, EMOTION_DIMENSIONS, prepare_emotion_appraisal
from .model import EMOTIONS, EMOTION_RATINGS, initialize_emotions
from .update import advance_emotions_over_time, apply_emotion_ratings

__all__ = [
    "EMOTIONS", "EMOTION_RATINGS", "EMOTION_DIMENSIONS", "EMOTION_APPRAISAL",
    "initialize_emotions", "advance_emotions_over_time", "prepare_emotion_appraisal", "apply_emotion_ratings",
]
