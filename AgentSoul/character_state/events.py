"""事件变化（Event Changes）把新增事项按评价时刻排列。

核心问题
    哪些内容相对上一版真正变了？迟到的消息应该在什么时候产生影响？

模块作用
    为状态更新构造按时间排列的新旧对照。没有事件时仍保留当前时刻。


一、输入示例

    本轮 08:05 的 m1 为「Bob 称发来 18 元收据。」。
    previous_events["m1"] 是 08:01 的预算承诺。


二、方法与处理流程

    prepare_event_changes(situation, now, last_update, standalone_events)
        ├── 解析事件时间，晚于 now 则报错，早于上次更新时间则在本轮处理
        ├── 优先使用 previous_events，单独运行时可对照模块自己的历史
        ├── 按时间分组，只为人物、标题或描述有差异的事件构造新旧对照
        └── 保留 now 时间点，确保空轮也能推进状态


三、输出示例

    返回 (timeline, history)。在认知层已给出前情时，history 为 None。
    timeline 中 08:05 的变化包含 {"id": "m1", "previous": 预算承诺, "current": 收据进展}。


四、关键设计说明

    跨模块运行时由认知层交付旧版本，人物状态不直接查询记忆库。
"""

from datetime import datetime

from ..common.clock import parse_time
from ..common.contracts import AppraisalInput


def prepare_event_changes(situation: AppraisalInput, now: datetime, last_update: datetime,
                          standalone_events: dict) -> tuple[list, dict | None]:
    timeline = {now: []}
    for person, events in situation["by_counterpart"].items():
        for event in events:
            at = parse_time(event["time"]) if event.get("time") else now
            if (at.tzinfo is None) != (now.tzinfo is None) or at > now:
                raise ValueError("事件时间必须与当前时间格式一致且不晚于当前时间")
            if at < last_update:
                at = now
            timeline.setdefault(at, []).append((person, event))

    history = situation.get("previous_events")
    if history is None:
        previous = standalone_events.copy()
    else:
        previous = {
            key: {"person": old["persons"][0], "event": old["event"], "description": old["description"]}
            for key, old in history.items()
        }

    event_groups = []
    for at, events in sorted(timeline.items()):
        changes = []
        for person, event in events:
            event_id = event["id"]
            current = {"person": person, "event": event["event"], "description": event["description"]}
            old = previous.get(event_id)
            if old != current:
                changes.append({"id": event_id, "previous": old, "current": current})
                previous[event_id] = current
        stamp = situation["current_time"] if at == now else events[0][1]["time"]
        event_groups.append((at, str(stamp), changes))

    return event_groups, previous if history is None else None
