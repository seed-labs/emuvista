"""进展与驻留（Residency）让刚发生的事件短暂留在视野里。

核心问题
    没有新消息时，怎样让居民还记着收据，又不把它当作刚收到的新刺激？

模块作用
    区分实质变化与本轮可见内容，同时确定哪些事件可以触发记忆联想。


一、输入示例

    08:05 的 m1 从预算承诺变成收到收据。
    08:06 输入 situation = {"current_time": "08:06", "by_counterpart": {}, "type": "observation"}
    本轮没有新写入，written = {}。


二、方法与处理流程

    collect_progress(written, candidates) 对照新旧描述，返回 progress 和 previous
        └── 只补充人物、正文未变 → 不再触发评价
    RecentEvents.__init__() 建立驻留表
        └── advance(situation, progress) 先消耗旧条目的一轮，再为新进展保留三轮
            └── 已在本轮展示的同一编号不再列入 recent_events
    visible_event_ids(situation) 先列当前编号，再补驻留编号并去重


三、输出示例

    08:06、08:07、08:08 均能看到 observed_at 为 08:05 的 m1。
    这三轮的 progress 都是 {}。08:09 可见编号变为 []。


四、关键设计说明

    驻留按观察轮次计数。退出可见范围只影响本轮展示与联想，长期记忆仍保存 m1。
"""

from copy import deepcopy

from ..common.contracts import RecentEvent, SituationResult
from ..memory.application.observations import collect_progress, ordered_events


def visible_event_ids(situation: SituationResult) -> list[str]:
    """先取本轮事件，再补仍驻留的事件。同一事件涉及多人时只触发一次联想。"""
    ids = [event["id"] for event in ordered_events(situation)]
    ids.extend(event["id"] for event in situation.get("recent_events", []))
    return list(dict.fromkeys(ids))


class RecentEvents:
    def __init__(self):
        self._entries: dict[str, tuple[RecentEvent, int]] = {}

    def advance(self, situation, progress):
        """事件发生后再驻留三轮。重复确认不重置计数，空轮也会消耗一轮。"""
        recent = {}
        for event_id, (record, remaining) in self._entries.items():
            if remaining > 0:
                recent[event_id] = (record, remaining - 1)
        changed = {item["id"]: person for person, items in progress.items() for item in items}
        current_ids = set()
        for item in ordered_events(situation):
            event_id = item["id"]
            current_ids.add(event_id)
            if event_id in changed:
                record = {"id": event_id, "person": changed[event_id], "observed_at": situation["current_time"],
                          "event": item["event"], "description": item["description"]}
                recent[event_id] = (record, 3)
        carried = [record for key, (record, _) in recent.items() if key not in current_ids]
        if carried:
            situation["recent_events"] = deepcopy(carried)
        self._entries = recent
