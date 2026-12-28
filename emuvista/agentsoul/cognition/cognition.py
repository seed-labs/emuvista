"""认知主流程（Cognition）按轮组织输入、情景、联想、状态和输出。

核心问题
    一轮执行到一半失败，怎样继续而不把同一张收据写两遍？

模块作用
    串行处理单个居民的更新。完成情节写回后，用 _PendingRound 保存本轮尚未交付的进度。


一、输入示例

    time = "08:05"
    result = {"person": "Bob", "source": "chat", "content": "花了 18 元，这是收据。"}
    trace = {}  # 可选，查看各模块本轮处理的内容


二、方法与处理流程

    __init__() 接收独立模块及可选的居民资料，建立观察调度器、Situation、联想缓存和整理调度器
        └── _start_clock() 按配置的起点或首轮时间初始化状态与整理计时
    update(time, result, trace=trace) 串行处理本轮
        ├── _begin_or_resume() 核对时间和未完成输入
        │   ├── 新一轮 → _prepare_round() 观察、同步别名、整合并写回情节
        │   └── 已写回 → 仅允许原时间与原输入继续，复用情景和评价材料
        ├── _recall() 用当前及驻留编号联想，无可见事件时清空缓存
        ├── CharacterState.update() 推进时间并评价真正的变化
        ├── render_prompt() 组合情景、记忆、状态
        └── schedule() 检查后台整理，成功交付后清除本轮进度
    离线回放可读取 _job 等待后台完成，正常更新不会在这里等待。


三、输出示例

    返回值为一段文本，当前情景包含「Bob 称点心已买好，发来 18 元收据，预算为 20 元。」
    trace 中可查看 observation、memory、cognition 和 character_state 的分步记录。


四、关键设计说明

    续跑只覆盖已得到 _PendingRound 的阶段。前台输出使用当时已发布的认识，后台不能回头修改已返回的 trace。
"""

from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime
from threading import Lock

from ..character_state import CharacterState
from ..common.clock import parse_time
from ..common.contracts import AppraisalInput, RecallRequest, SituationResult
from ..llm import LLM
from ..memory import Memory
from ..observation import Observation
from ..persona import Persona
from .background import ConsolidationScheduler
from .observe import ObservationCoordinator
from .prompt import render_prompt
from .situation import Situation, visible_event_ids


@dataclass
class _PendingRound:
    """情节已写回。保存这一轮的输入和中间结果，重试时不重复推进驻留和巩固。"""
    time: datetime
    result: object
    situation: SituationResult
    appraisal: AppraisalInput
    log: dict


class Cognition:
    DEFAULT_MEMORY_SECONDS = 30 * 60  # 按宿主传入的模拟时间计时。

    def __init__(self, *, llm: LLM, observation: Observation, memory: Memory,
                 character_state: CharacterState, memory_seconds=DEFAULT_MEMORY_SECONDS, start_time=None,
                 persona: Persona | dict | None = None, legacy_observation=False):
        self.observation = observation
        self._observer = ObservationCoordinator(observation, persona=persona)
        self._legacy_observation = legacy_observation
        self.memory = memory
        self.character_state = character_state
        self.situation = Situation(llm=llm, memory=memory)
        self._association_cache = {}  # 触发事件编号 -> ((事件版本, 认知版本), 已选记忆编号)
        self._scheduler = ConsolidationScheduler(memory, memory_seconds)
        self._time = None
        self._unfinished = None
        self._lock = Lock()
        self._physical_event_ids: set[str] = set()
        self._last_wake_id = None
        if start_time is not None:
            self._start_clock(parse_time(start_time))

    @property
    def _job(self):
        """供离线回放等待当前任务，正常更新无需阻塞。"""
        return self._scheduler.job

    def _start_clock(self, now):
        self.character_state.initialize(now)
        self._time = now
        self._scheduler.last_check = now

    def advance(self, time):
        """忽略迟到的时钟推送。与 update 串行，共用人物状态的时间基准。"""
        now = parse_time(time)
        with self._lock:
            if self._unfinished is not None:
                raise RuntimeError("上一轮尚未完成")
            if self._time is None:
                self._start_clock(now)
            if now <= self._time:
                return self.character_state.snapshot()
            return self._advance_state(now)

    def _advance_state(self, now, *, sleeping=None, satiety_hours=None):
        state = self.character_state.update({
            "current_time": now.isoformat(), "by_counterpart": {}, "previous_events": {},
        }, sleeping=sleeping, satiety_hours=satiety_hours)
        self._time = now
        return state

    def apply_physical_event(self, time, event) -> bool:
        """与时钟和观察共用一把锁。同一时刻可收到多份食物的独立回执。"""
        if not isinstance(event, dict) or not event:
            raise ValueError("生理事件需要对象")
        event_id, kind = event.get("event_id"), event.get("type")
        if not isinstance(event_id, str) or not event_id.strip() or kind not in ("eat", "sleep", "wake"):
            raise ValueError("生理事件需要有效的 event_id 和 type")
        hours = event.get("satiety_hours")
        if kind == "eat":
            if type(hours) not in (int, float) or not 0 < hours < float("inf"):
                raise ValueError("饱食时长必须为有限正数")
        elif "satiety_hours" in event:
            raise ValueError("只有进食事件可以携带饱食时长")

        now = parse_time(time)
        with self._lock:
            if event_id in self._physical_event_ids:
                return False
            if self._unfinished is not None:
                raise RuntimeError("上一轮尚未完成")
            if self._time is None:
                self._start_clock(now)
            sleeping = None if kind == "eat" else kind == "sleep"
            self._advance_state(now, sleeping=sleeping, satiety_hours=hours)
            self.character_state.physical_world = True
            if kind == "wake":
                self._last_wake_id = event_id
            self._physical_event_ids.add(event_id)
            return True

    def _prepare_round(self, now, stamp, result) -> _PendingRound:
        """观察和写回只执行一次。即使重试时才要求 trace，也能回看本轮输入。"""
        log = {}
        if self._legacy_observation:
            observed = self._observer.legacy_events(stamp, result, trace=log)
        else:
            items, feedback, people = self._observer.observe_round(stamp, result, trace=log)
        if self.observation.aliases:
            self.memory.merge_alias_history(self.observation.aliases)
        if self._legacy_observation:
            situation, appraisal = self.situation.integrate(observed, trace=log)
        else:
            situation, appraisal = self.memory.integrate_observations(items, now=stamp, people=people, trace=log)
            self.situation.present(situation, appraisal, feedback, trace=log)
        if self._time is None:
            self._start_clock(now)
        return _PendingRound(now, deepcopy(result), situation, appraisal, log)

    def _recall(self, pending: _PendingRound, *, tracing: bool) -> dict:
        """用已发布的记忆联想。没有可见事件时清空短期缓存。"""
        situation = pending.situation
        memory_log = pending.log["memory"]
        ids = visible_event_ids(situation)
        request: RecallRequest = {"current_time": situation["current_time"], "event_ids": ids}
        memory_log["input"]["recall"] = request
        associations = {}
        memory_log["output"]["associations"] = associations
        if not ids:
            self._association_cache.clear()
            return {}
        return self.memory.associate(request, cache=self._association_cache,
                                     trace=associations if tracing else None)

    def _begin_or_resume(self, time, result):
        now = parse_time(time)
        if self._time is not None and ((now.tzinfo is None) != (self._time.tzinfo is None) or now < self._time):
            raise ValueError("时间不能倒退，时区格式应保持一致")

        if self._unfinished is None:
            stamp = time.isoformat() if isinstance(time, datetime) else time
            self._unfinished = self._prepare_round(now, stamp, result)
        pending = self._unfinished
        if pending.time != now or pending.result != result:
            raise ValueError("上一轮尚未完成，请使用该轮原时间和原结果重试")
        return pending

    def update(self, time, result, *, trace=None) -> str:
        """宿主输入时间和本轮新增信息，得到整段决策参考。

        例如 08:05 收到 Bob 的收据会接续采购，08:06 输入 None 时仍能看到收据，
        但人物状态只随时间演化。写回后若失败，原输入重试从回想阶段继续。
        """
        with self._lock:
            pending = self._begin_or_resume(time, result)
            try:
                memories = self._recall(pending, tracing=trace is not None)
                state = self.character_state.update(pending.appraisal, trace=pending.log if trace is not None else None)
                prompt = render_prompt(pending.situation, memories, state)
                self._scheduler.schedule(pending.time, pending.situation["current_time"],
                                         pending.log["memory"], tracing=trace is not None)
            finally:
                if trace is not None:
                    trace.update(deepcopy(pending.log))
            self._time = pending.time
            self._unfinished = None
            return prompt
