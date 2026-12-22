"""情景整合（Situation）把本轮事件和历史接起来，分出展示内容与评价材料。

核心问题
    Bob 发来收据后，什么要写回记忆，什么会影响本轮情绪？

模块作用
    协调检索、接续、写回和驻留。给联想与提示词一份可见情景，给人物状态一份实质变化。


一、输入示例

    observed = {"current_time": "08:05", "by_counterpart": {"Bob": [
        {"event": "点心采购", "description": "Bob 称买了点心，发来 18 元收据。",
         "source": ["b1"], "importance": 0.6}]}}
    此前 m1 记录 Bob 同意采购，预算 20 元。


二、方法与处理流程

    __init__() 接收 llm 和 memory，建立每位居民自己的驻留表
    integrate(observed)
        ├── Memory.search_events() 按当前事项找候选，保留版本
        ├── create_current_situation() 调用 continuity 分组、总结，给新事件预留编号
        │   └── 只有一个交互对象且没有候选时直接复用观察摘要
        ├── write_events_to_memory() 移除临时来源，按预期版本写回
        ├── collect_progress() 取得实际变化和对应旧摘要
        └── RecentEvents.advance() 补充仍可见的旧事，生成两份输出


三、输出示例

    返回 (situation, appraisal)，节选
    situation["by_counterpart"]["Bob"][0]["source"] == ["b1", "m1"]
    appraisal["by_counterpart"]["Bob"][0]["id"] == "m1"
    appraisal["previous_events"]["m1"]["description"] == "Bob 答应采购点心，预算 20 元。"


四、关键设计说明

    同一收据原样重发时可以出现在情景中，但状态模块只收到空的变化列表，仍会按时间演化。
"""

from copy import deepcopy

from ..common.contracts import AppraisalInput, ObservationResult, SituationResult
from ..common.events import importance, require_text
from ..llm import LLM
from ..memory import Memory
from .continuity import assemble_events, prepare_matching, select_events, summarize_events
from .residency import RecentEvents, collect_progress, visible_event_ids


class Situation:
    """认知层的事件整合与驻留。记忆编号、版本和写入由 Memory 管理。"""

    def __init__(self, *, llm: LLM, memory: Memory):
        self.llm = llm
        self.memory = memory
        self._recent = RecentEvents()

    def integrate(self, observed: ObservationResult, *, trace=None) -> tuple[SituationResult, AppraisalInput]:
        """返回两份数据。情景供联想和展示，新进展连同旧摘要供人物状态评价。

        Bob 再次转发“花了 18 元”，本轮仍可读到，人物状态收到空的 by_counterpart。
        若他更正为 16 元，则以同一个 m1 传入新摘要和 previous_events 中的旧摘要。
        """
        now = observed["current_time"]
        events = observed["by_counterpart"]
        history = self.memory.search_events(events, now=now) if events else []
        situation = self.create_current_situation(now, events, history)
        if observed.get("action_feedback"):
            situation["action_feedback"] = list(observed["action_feedback"])
        current = situation["by_counterpart"]
        candidates = {old["id"]: old for row in history for old in row}
        expected = {key: old["version"] for key, old in candidates.items()}
        written = self.write_events_to_memory(current, now=now, expected_versions=expected) if current else {}
        progress, previous = collect_progress(written, candidates)
        self._recent.advance(situation, progress)
        if trace is not None:
            trace["memory"] = {
                "input": {"current_events": deepcopy(events), "events": deepcopy(current)},
                "output": {"history": history, "written": written},
            }
            trace["cognition"] = {"output": deepcopy(situation)}
        return situation, {"current_time": now, "by_counterpart": progress, "previous_events": previous}

    def create_current_situation(self, current_time, current_events, reference_events=None):
        """跨人物判断事件连续性。模型重写摘要，程序负责来源、参与人和唯一编号。"""
        current_time = require_text(current_time)
        inputs = [(person, item) for person, items in current_events.items() for item in items]
        situation = {"type": "observation", "current_time": current_time, "by_counterpart": {}}
        if not inputs:
            return situation
        if reference_events is None:
            reference_events = self.memory.search_events(current_events, now=current_time)
        current, history = prepare_matching(inputs, reference_events)
        if history or len(current_events) > 1:
            matches = select_events(self.llm, current, history)
            summaries = summarize_events(self.llm, matches, current, history)
        else:
            # 单一对象且没有候选时，本轮事件已经有摘要。
            matches = [dict(current_ids=[key], continues_id=None) for key in current]
            summaries = current

        grouped, new_events = assemble_events(inputs, current, history, matches, summaries)
        situation["by_counterpart"] = grouped
        for event, key in zip(new_events, self.memory.reserve_event_ids(len(new_events))):
            event["id"] = key
        return situation

    def write_events_to_memory(self, events, *, now=None, expected_versions=None):
        """只写最新摘要、参与人和重要性。信念编号、打分过程和原始日志不入库。"""
        batch = {}
        for person, items in events.items():
            for event in items:
                item = {k: require_text(event[k]) for k in ("id", "event", "description")}
                item["persons"] = list(event.get("persons", [person]))
                if "importance" in event:
                    item["importance"] = importance(event)
                batch.setdefault(person, []).append(item)
        changed = self.memory.upsert_events(batch, now=now, expected_versions=expected_versions)
        written = {}
        for person, items in batch.items():
            for item in items:
                unit = changed.get(item["id"])
                if unit:
                    written.setdefault(person, []).append(dict(unit.as_event(), importance=unit.importance))
        return written
