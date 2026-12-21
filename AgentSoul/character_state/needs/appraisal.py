"""需求评价准备（Appraisal）把连续强度转换成模型要看的等级，并筛选相关原因。

核心问题
    判断一条午餐记录对我有什么影响，模型需要知道哪些状态？哪些旧原因与本轮有关？

模块作用
    时间推进后，CharacterState._apply_event_changes() 将需求和变化事件的编号交给本文件。
    上一级 character_state/appraisal.py 负责把整理好的需求、情绪和事件一起发给模型。


一、输入示例

    13:01，新增午餐记录 m3。下方摘出饥饿和社交渴望两项，便于对照取整前后的数据。

    needs = {
        "hunger": StateValue(anchor_time=datetime(2000, 1, 1, 8, 0), anchor_score=0,
                             score=3.1728449592070778, reason=None, event_id=None),
        "social": StateValue(anchor_time=datetime(2000, 1, 1, 8, 0), anchor_score=0,
                             score=0.5016666666666667, reason=None, event_id=None)
    }
    changed_ids = {"m3"}


二、方法与处理流程

    prepare_need_appraisal(needs, changed_ids)
        └── 逐项调用 StateValue.to_appraisal_input(changed_ids)
            ├── level 属性将连续强度四舍五入为 0–5 的整数等级
            ├── 原因来自本轮有变化的事件 → 带上 reason 和 event_id
            └── 缺少原因或事件无关 → 在请求中把这两个字段设为 None
        ↓
    返回本次请求的 state["needs"] → 上一级 appraise() 加入午餐记录并请求模型评价

    上一级组装提示词时还读取三组规则
        ├── NEED_DIMENSIONS 每项依次给出需求定义、可能增强的条件、可能减弱的条件
        ├── NEED_APPRAISAL 提醒模型检查需求是否得到实际缓解
        └── model.NEED_RATINGS 列出各级感受，供模型判断当前等级


三、输出示例

    state["needs"] 中对应的两项为

    {
        "hunger": {"score": 3, "reason": None, "event_id": None},
        "social": {"score": 1, "reason": None, "event_id": None}
    }

    以上是评价前的等级。模型读到“已很饱、一点也不饿”后，回放中的饥饿评分变为 0，
    社交渴望仍为 1。两项评分交给 update.apply_need_ratings()。


四、关键设计说明

    为什么饥饿已经有 3 级，原因还可以为空？
        这次饥饿随时间自然累积，没有具体的起因事件。午餐解释了饥饿为何缓解，
        不能把它记成引起饥饿的原因。这里筛选原因只影响本次请求，原状态保持不变。
"""

from ..state_value import StateValue


NEED_DIMENSIONS = {
    "hunger": ("身体对进食的需要", "生理消耗增加或感到更饿", "实际进食带来饱腹感"),
    "fatigue": ("身体疲劳、困倦和休息的需要", "体力消耗增加或困意加深", "身体得到休息并恢复"),
    "insecurity": ("感到自身、资源或重要安排缺少保障的程度", "保障受损或风险增加", "风险解除或保障恢复"),
    "social": ("对陪伴、回应与归属的渴望", "感到孤立或缺少联结", "感受到理解、陪伴或归属"),
}

NEED_APPRAISAL = "需求缓解要有相应体验或实际满足的依据。"


def prepare_need_appraisal(needs: dict[str, StateValue], changed_ids: set[str]) -> dict:
    return {key: need.to_appraisal_input(changed_ids) for key, need in needs.items()}
