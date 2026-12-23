"""情绪评价准备（Appraisal）把连续强度转成评分等级，只带上与本轮变化相关的旧原因。

核心问题
    评价海报印好这件事时，模型需要知道我现在有多高兴吗？还需要知道场地获批的事吗？

模块作用
    CharacterState._apply_event_changes() 在时间推进后调用 prepare_emotion_appraisal()。
    本文件准备情绪数据和评价规则。上一级 character_state/appraisal.py 再把情绪、
    需求和事件前后变化一起交给模型。


一、输入示例

    08:12，场地获批（m1）带来的快乐和惊讶已有所减弱。只有海报（m2）有新进展。
    下面摘出六项中的两项，时间用 datetime 表示。

    emotions = {
        "joy": StateValue(anchor_time=datetime(2000, 1, 1, 8, 5), anchor_score=2,
                          score=1.8446323871718784, reason="场地申请批下来了", event_id="m1"),
        "surprise": StateValue(anchor_time=datetime(2000, 1, 1, 8, 5), anchor_score=1,
                               score=0.9223161935859392, reason="预订比预想快获批", event_id="m1")
    }
    changed_ids = {"m2"}


二、方法与处理流程

    prepare_emotion_appraisal(emotions, changed_ids)
        └── 逐项调用 StateValue.to_appraisal_input(changed_ids)
            ├── level 属性将连续强度四舍五入为 0–5 的整数等级
            ├── event_id 在 changed_ids 中 → 带上旧原因和事件编号，供模型重新判断
            └── 其余情况 → 在本次请求中将 reason 和 event_id 置为 None
        ↓
    返回本次请求的 state["emotion"] → 交给上一级 appraise() 联合评价

    评价规则由上一级组装提示词时读取
        ├── EMOTION_DIMENSIONS 每项依次给出定义、可能增强的条件、可能减弱的条件
        ├── EMOTION_APPRAISAL 提醒模型结合目标、预期、责任等判断事件的影响
        └── model.EMOTION_RATINGS 给出各等级对应的主观感受


三、输出示例

    state["emotion"] 中对应的两项为

    {
        "joy": {"score": 2, "reason": None, "event_id": None},
        "surprise": {"score": 1, "reason": None, "event_id": None}
    }

    这是模型评分前看到的状态。回放中的模型随后把快乐评为 3、惊讶评为 2，
    这两个新等级和相应原因会交给 update.apply_emotion_ratings()。


四、关键设计说明

    为什么本次请求没有场地获批的原因？
        m1 的影响仍体现在强度里。本轮只评价 m2 的进展，省略 m1 的原因能避免混淆两件事。
        本方法只生成请求数据，原状态仍保留 m1。若本轮变化的恰好是 m1，旧原因就会随等级传入。
"""

from ..state_value import StateValue


EMOTION_DIMENSIONS = {
    "joy": ("对愉快体验或有利结果的欣喜", "获益或愿望实现", "愉快体验受阻或期待落空"),
    "sadness": ("因失去或落空产生的难过", "损失加重或希望破灭", "损失得到弥补或获得安慰"),
    "fear": ("面对具体或预期威胁时的害怕", "伤害更迫近或难以控制", "威胁减弱或控制感恢复"),
    "disgust": ("对刺激或行为的反感和排斥", "接触令人反感的事物或感到底线受侵犯", "刺激消失或对它的看法改变"),
    "anger": ("对不公、冒犯或可归责阻碍的愤慨", "感到受到不当对待", "责任认知改变或损害得到修复"),
    "surprise": ("现实偏离原有预期时的意外感", "出现预料之外的变化", "逐渐熟悉或理解这一变化"),
}

EMOTION_APPRAISAL = (
    "结合目标、预期、利弊、责任、确定性和可控性判断实际影响。"
    "区分可能发生的事与已发生的事，预期可以引发情绪"
)


def prepare_emotion_appraisal(emotions: dict[str, StateValue], changed_ids: set[str]) -> dict:
    return {key: emotion.to_appraisal_input(changed_ids) for key, emotion in emotions.items()}
