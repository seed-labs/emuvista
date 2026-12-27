"""需求更新（Update）先推进时间，再按事件评分更新需求，入睡或醒来时切换疲惫的起点。

核心问题
    吃饱后哪些需求需要重新起算？睡了一觉以后，疲惫又该从哪里接着算？

模块作用
    CharacterState.update() 根据本轮是否有事件变化、是否切换睡眠状态，依次调用下列方法。
    每个方法都返回新的需求字典，主流程在本轮成功后统一保存。


一、输入示例

    第一阶段接收 13:00 的旧状态。以下只展开饥饿和社交渴望。

    needs = {
        "hunger": StateValue(anchor_time=datetime(2000, 1, 1, 8, 0), score=3.1606027941427883),
        "social": StateValue(anchor_time=datetime(2000, 1, 1, 8, 0), score=0.5)
    }
    now = datetime(2000, 1, 1, 13, 1)
    sleeping = False
    config = StateConfig()

    第二阶段接收时间推进后的需求和上一级校验过的午餐评分。

    changed_ids = {"m3"}
    ratings = {
        "hunger": {"score": 0, "reason": None, "event_id": None},
        "social": {"score": 1, "reason": None, "event_id": None}
    }


二、方法与处理流程

    第一阶段 · advance_needs_over_time(needs, now, sleeping=sleeping, config=config)
        ├── 逐项计算从 anchor_time 到 now 经过的小时数
        ├── time_change.calculate_need_score() 根据起算值、时长和睡眠状态计算强度
        └── StateValue.with_time_score() 更新连续强度，保留起算时间和起算值
        ↓
    返回 advanced → 本时间点有事件变化时，主流程取得评分后进入第二阶段
        ↓
    第二阶段 · apply_need_ratings(advanced, ratings, changed_ids, now)
        └── 逐项调用 StateValue.with_appraisal()，比较新评分和当前整数等级
            ├── _updated_reason() 按事件归属和等级变化更新原因
            ├── 等级改变 → 饥饿由 3 级降到 0 级，从 13:01 的 0 分重新起算
            └── 等级相同 → 社交渴望仍为 1 级，保留连续强度和原起点
        ↓
    返回新的需求字典 → 交给 CharacterState 处理下一时间点或生成快照

    补充分支 · 若本轮入睡或醒来，主流程在所有时间点处理完后调用 reset_fatigue_anchor(needs, now)
        ├── replace() 将当前疲惫值和切换时间设为新的起算值、起算时间
        └── 原样保留其余需求 → 下一段时间按新的睡眠状态计算疲惫


三、输出示例

    第一阶段 · 13:01，尚未计入午餐的影响。

    advanced = {
        "hunger": StateValue(anchor_time=datetime(2000, 1, 1, 8, 0), score=3.1728449592070778),
        "social": StateValue(anchor_time=datetime(2000, 1, 1, 8, 0), score=0.5016666666666667)
    }

    第二阶段 · 计入午餐后，只有饥饿改变了起点。

    needs = {
        "hunger": StateValue(anchor_time=now, anchor_score=0, score=0),
        "social": StateValue(anchor_time=datetime(2000, 1, 1, 8, 0), score=0.5016666666666667)
    }

    补充分支 · 在独立的睡眠测试中，22:00 入睡时疲惫约为 2.517。
    次日 06:00 醒来时已降到约 0.046，此值成为新的起算值。07:00 时回升到约 0.288。


四、关键设计说明

    为什么社交渴望保留 0.5017，模型明明给了 1 级？
        模型看到的本来就是 1 级。同等级写回整数会把取整误差累积到下一轮。

    为什么在本轮最后才切换睡眠状态？
        22:00 入睡，之前的时间都在清醒中度过。先算完这段时间积累的疲惫，
        再把它作为睡眠恢复的起点，才能让入睡前后的强度连续。
"""

import math
from dataclasses import replace
from datetime import datetime, timedelta

from ..config import StateConfig
from ..state_value import StateValue
from .time_change import calculate_need_score


def advance_needs_over_time(needs: dict[str, StateValue], now: datetime, *,
                            sleeping: bool, config: StateConfig) -> dict[str, StateValue]:
    advanced = {}
    for key, need in needs.items():
        elapsed_hours = (now - need.anchor_time).total_seconds() / 3600
        score = calculate_need_score(key, need.anchor_score, elapsed_hours, sleeping=sleeping, config=config)
        advanced[key] = need.with_time_score(score)
    return advanced


def apply_meal(hunger: StateValue, now: datetime, hours: float, config: StateConfig) -> StateValue:
    """沿原饥饿曲线回退，保留下一次时钟更新所需的等效空腹时间。"""
    elapsed = (now - hunger.anchor_time).total_seconds() / 3600
    if hunger.anchor_score:
        # 旧存档可能由模型设置了非零起点。满级 5 没有有限逆值，采用该等级的下界。
        initial = 4.5 if hunger.anchor_score == 5 else hunger.anchor_score
        exponent = (elapsed / config.meal_scale) ** config.meal_shape - math.log1p(-initial / 5)
        elapsed = config.meal_scale * exponent ** (1 / config.meal_shape)
    remaining = 0 if hours >= elapsed else elapsed - hours
    score = calculate_need_score("hunger", 0, remaining, sleeping=False, config=config)
    return StateValue(anchor_time=now - timedelta(hours=remaining), score=score)


def apply_need_ratings(needs: dict[str, StateValue], ratings: dict,
                       changed_ids: set[str], now: datetime, *, physical_world=False) -> dict[str, StateValue]:
    return {
        key: need if physical_world and key in ("hunger", "fatigue")
        else need.with_appraisal(ratings[key], changed_ids, now)
        for key, need in needs.items()
    }


def reset_fatigue_anchor(needs: dict[str, StateValue], now: datetime) -> dict[str, StateValue]:
    fatigue = needs["fatigue"]
    return {**needs, "fatigue": replace(fatigue, anchor_time=now, anchor_score=fatigue.score)}
