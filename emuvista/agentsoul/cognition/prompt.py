"""决策参考（Prompt）把可见情景、选中的回忆和当前感受拼成文本。

核心问题
    哪些内容属于现在，哪些是先前的经历，怎样避免把同一条记忆讲两遍？

模块作用
    只渲染已经确定的内容，保持当前事项与此前观察的时间区别。


一、输入示例

    08:06 没有新消息，situation["recent_events"] 仍有 08:05 更新的 m1。
    associations["m1"]["knowledge"] 含 s1「Bob 办事挺主动。」
    state["selected"] = [{"key": "joy", "level": 3, "reason": "采购有进展"}]


二、方法与处理流程

    render_prompt(situation, associations, state)
        ├── render_situation() 按行动反馈、本轮事项、驻留事项组织情景
        ├── render_memories() 按记忆编号去重，保留触发事项
        │   └── _memory_label() 标明经历、认识类别及已有确信度
        └── state_text.render_state() 表达人物当前的主次感受
    单独查档时 render_impressions() 可渲染人物档案，主流程不调用它。


三、输出示例

    【当前时间】08:06

    【当前情景】
    点心采购（此前 08:05）：Bob 称点心已买好，发来 18 元收据，预算为 20 元。

    【人物印象】
    点心采购（m1）
      已有认知·印象（Bob，确信度 67%）：Bob 办事挺主动。

    【人物状态】
    因为采购有进展，我挺高兴的，总会想到事情顺利的一面，想把这份快乐分享出去。


四、关键设计说明

    没有相关回忆时省略这一节。渲染不调用模型，也不会改变记忆和人物状态。
"""

from datetime import datetime

from ..common.contracts import SituationResult, StateSnapshot
from ..memory.application.observations import ordered_events
from .state_text import DESCRIPTIONS, render_state

__all__ = ["render_prompt", "render_situation", "render_memories", "render_impressions",
           "render_state", "DESCRIPTIONS"]


def render_prompt(situation: SituationResult, associations: dict, state: StateSnapshot) -> str:
    """按当前情景、已选记忆、人物状态的顺序组织宿主读到的文本。"""
    sections = [render_situation(situation)]
    related = render_memories(associations)
    if related:
        sections.append(related)
    sections.append("【人物状态】\n" + render_state(state))
    return "\n\n".join(sections)


def render_situation(situation):
    """按事项逐行展示。驻留事件注明观察时间，避免被误读成本轮进展。"""
    now = situation["current_time"]
    lines = []
    for feedback in situation.get("action_feedback", []):
        lines.append("行动反馈：" + " ".join(feedback.splitlines()))
    for event in ordered_events(situation):
        line = event["description"]
        if not line.startswith(event["event"]):
            line = f"{event['event']}：{line}"
        lines.append(" ".join(line.splitlines()))
    for old in situation.get("recent_events", []):
        stamp = old["observed_at"]
        # 同日且时区相同时省略日期，跨日保留原时间，避免丢失时间语境。
        if "T" in stamp and "T" in now:
            try:
                past = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
                current = datetime.fromisoformat(now.replace("Z", "+00:00"))
                if past.date() == current.date() and past.utcoffset() == current.utcoffset():
                    stamp = past.time().isoformat()
            except ValueError:
                pass
        title = "" if old["description"].startswith(old["event"]) else old["event"]
        line = f"{title}（此前 {stamp}）：{old['description']}"
        lines.append(" ".join(line.splitlines()))
    if not lines:
        lines.append("本轮没有新的观察记录。")
    return f"【当前时间】{now}\n\n【当前情景】\n" + "\n".join(lines)


def _memory_label(unit):
    labels = {"facts": "事实", "impressions": "印象", "self-knowledge": "自我认识",
              "lessons": "经验", "methods": "做法"}
    if unit.type == "episodic":
        label = "相关经历"
    else:
        label = "已有认知·" + labels[unit.category]
        details = list(unit.persons) if unit.category == "impressions" else []
        if unit.confidence is not None:
            if unit.nature == "opinion" and unit.confidence <= .5:
                details.append("这条判断存疑")
            details.append(f"确信度 {unit.confidence:.0%}")
        if details:
            label += "（" + "，".join(details) + "）"
    return label


def render_memories(groups):
    """按来源事件组织文字。多件事想起同一条记忆时只写一次。"""
    origins = {}
    records = {}
    titles = {key: group["event"] for key, group in groups.items()}
    for key, group in groups.items():
        for unit in group["episodes"] + group["knowledge"]:
            origins.setdefault(unit.id, []).append(key)
            records[unit.id] = unit
    if not records:
        return ""
    lines = {}
    for key, unit in records.items():
        related = tuple(origins[key])
        label = _memory_label(unit)
        lines.setdefault(related, []).append(f"  {label}：{' '.join(unit.content.split())}")
    heading = "人物印象" if all(u.category == "impressions" for u in records.values()) else "相关记忆"
    result = [f"【{heading}】"]
    for keys, rows in lines.items():
        result.append("、".join(f"{titles[k]}（{k}）" for k in keys))
        result.extend(rows)
    return "\n".join(result)


def render_impressions(profiles):
    """单独回放人物档案时使用。正常决策只展示联想选中的内容。"""
    lines = []
    for person, profile in profiles.items():
        if profile["background"]:
            lines.append(f"{person} 的背景：" + " ".join(profile["background"].splitlines()))
        if profile["impression"]:
            lines.append(f"我对 {person} 的印象：" + " ".join(profile["impression"].splitlines()))
    return "\n".join(lines)
