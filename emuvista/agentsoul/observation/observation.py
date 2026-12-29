"""观察模块的轮次入口。

输入  current_time 和本轮 result，例如 {"source": "chat", "person": "usr42", "content": "我来准备点心。"}。
过程  perception_round 统一提取记录并生成候选称呼表。后续处理成功后才提交称呼表。
      comprehend → understand → comprehend_batch，组织本轮事实、对话和待理解材料。
      observe → legacy_events，沿用旧版的信念和事件分组流程。
输出  comprehend 返回事项文本列表，observe 返回带 current_time 和 by_counterpart 的事件对象。
      认知层也可以在 perception_round 内获取感知结果，再传入参考资料调用 understand。
"""


from contextlib import contextmanager
from copy import deepcopy
from threading import Lock

from ..common.contracts import ObservationResult
from ..llm import LLM
from .comprehension import BATCH_CHARS, BATCH_RECORDS, GROUP_CHARS, SHORT_CHARS, comprehend_batch
from .identity import resolve_aliases, update_aliases, validate_aliases
from .legacy.belief import create_beliefs
from .legacy.event import create_events_by_counterpart
from .perception import extract_and_format, legacy_records, prepare_observations


class Observation:
    def __init__(self, *, llm: LLM, aliases=None):
        self.llm = llm
        self.aliases = dict(aliases or {})
        validate_aliases(self.aliases)
        self._round_lock = Lock()

    @contextmanager
    def perception_round(self, result=None):
        """在同一居民的轮次锁内提供感知结果和候选别名。后续步骤抛错时不提交别名。"""
        with self._round_lock:
            perceived = extract_and_format(self.llm, result)
            aliases = update_aliases(self.aliases, perceived.identity_clues)
            yield perceived, aliases
            self.aliases = aliases

    def understand(self, current_time, perceived, *, aliases, reference=None, trace=None,
                   short_chars=SHORT_CHARS, group_chars=GROUP_CHARS, prompt_format="natural",
                   batch_records=BATCH_RECORDS, batch_chars=BATCH_CHARS) -> list[str]:
        """理解已完成感知的材料并整理调试记录，不再请求感知或修改身份表。"""
        log = None
        if trace is not None:
            log = {}
            trace["observation"] = {
                "perception": perceived.records,
                "perception_routes": perceived.routes,
                "perception_groups": perceived.groups,
                "perception_links": perceived.links,
                "action_feedback": perceived.action_feedback,
                "comprehension": log,
            }
        items = comprehend_batch(self.llm, perceived, reference=reference, aliases=aliases,
                                 current_time=current_time, short_chars=short_chars,
                                 group_chars=group_chars, trace=log, prompt_format=prompt_format,
                                 batch_records=batch_records, batch_chars=batch_chars)
        if trace is not None:
            trace["observation"]["output"] = items.copy()
        return items

    def comprehend(self, current_time: str, result=None, *, reference: str | None = None, trace=None,
                   short_chars=SHORT_CHARS, group_chars=GROUP_CHARS, prompt_format="natural",
                   batch_records=BATCH_RECORDS, batch_chars=BATCH_CHARS) -> list[str]:
        """独立调用的便捷入口。调用方可直接提供一段自然语言参考材料。"""
        with self.perception_round(result) as (batch, aliases):
            return self.understand(current_time, batch, aliases=aliases, reference=reference, trace=trace,
                                   short_chars=short_chars, group_chars=group_chars, prompt_format=prompt_format,
                                   batch_records=batch_records, batch_chars=batch_chars)

    def observe(self, current_time: str, result=None, *, trace=None) -> ObservationResult:
        """只整理本轮事件。例如 Bob 说“买好了”，买的是什么留给认知层结合历史判断。"""
        with self.perception_round(result) as (batch, aliases):
            return self.legacy_events(current_time, batch, aliases=aliases, trace=trace)

    def legacy_events(self, current_time, perceived, *, aliases, reference=None, trace=None) -> ObservationResult:
        """供仍消费 V0.2 事件的情景整合流程使用，与 understand 共用感知入口。"""
        actions, incoming, _ = legacy_records(perceived)
        actions = resolve_aliases(actions, aliases)
        incoming = resolve_aliases(incoming, aliases)
        observations, feedback = prepare_observations(actions, incoming)
        beliefs = create_beliefs(self.llm, observations, reference=reference)
        events = create_events_by_counterpart(self.llm, beliefs)
        observed: ObservationResult = {"current_time": current_time, "by_counterpart": events}
        if feedback:
            observed["action_feedback"] = feedback

        if trace is not None:
            trace["observation"] = deepcopy({
                "perception": perceived.records,
                "perception_routes": perceived.routes,
                "perception_groups": perceived.groups,
                "perception_links": perceived.links,
                "input": {"current_time": current_time, "previous_actions": actions,
                          "pending": incoming, "aliases": aliases},
                "output": observed,
            })
        return observed
