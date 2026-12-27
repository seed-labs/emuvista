"""调度当轮展示和短期驻留。检索、接续、写入和进展判断均在记忆应用层。"""

from copy import deepcopy

from ..common.contracts import AppraisalInput, ObservationResult, SituationResult
from ..common.events import require_text
from ..llm import LLM
from ..memory import Memory
from ..memory.application import observations
from .residency import RecentEvents, visible_event_ids


class Situation:
    """每个居民只有一份驻留表。兼容旧事件接口，供 V0.2 回放使用。"""

    def __init__(self, *, llm: LLM, memory: Memory):
        self.llm = llm
        self.memory = memory
        self._recent = RecentEvents()

    def present(self, situation, appraisal, feedback=(), *, trace=None):
        """临时反馈只供本轮显示，驻留仅由实质进展触发。"""
        if feedback:
            situation["action_feedback"] = list(feedback)
        self._recent.advance(situation, appraisal["by_counterpart"])
        if trace is not None:
            trace["cognition"] = {"output": deepcopy(situation)}

    def integrate(self, observed: ObservationResult, *, trace=None) -> tuple[SituationResult, AppraisalInput]:
        """旧版事件已经按人物分组，新版直接调用 Memory.integrate_observations。"""
        events = observed["by_counterpart"]
        inputs = [(person, item) for person, items in events.items() for item in items]
        situation, appraisal = observations.integrate(
            self.memory, self.llm, require_text(observed["current_time"]), inputs, trace=trace, legacy_events=events)
        self.present(situation, appraisal, observed.get("action_feedback"), trace=trace)
        return situation, appraisal

    def create_current_situation(self, current_time, current_events, reference_events=None):
        now = require_text(current_time)
        inputs = [(person, item) for person, items in current_events.items() for item in items]
        if inputs and reference_events is None:
            reference_events = self.memory.search_events(current_events, now=now)
        return observations.create_situation(self.memory, self.llm, now, inputs, reference_events, legacy=True)

    def write_events_to_memory(self, events, *, now=None, expected_versions=None):
        return observations.write_events(self.memory, events, now=now, expected_versions=expected_versions)
