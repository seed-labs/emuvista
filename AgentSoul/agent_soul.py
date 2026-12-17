"""单个智能体的认知入口。外部框架负责时间、通知、决策和执行。"""
from copy import deepcopy
from datetime import datetime, timedelta
from threading import Lock

from .character_state import CharacterState, _parse_time
from .llm import LLM
from .memory import Memory
from .observation import Observation


class AgentSoul:
    def __init__(self, llm: LLM, *, start_time=None, aliases=None, snapshot_dir=None,
                 memory_seconds=300, embed=None):
        """每个实例拥有独立的记忆、昵称表和人物状态。省略起始时间时，以第一次更新为零点。"""
        if not callable(getattr(llm, "generate_json", None)):
            raise TypeError("需要提供支持 generate_json 的 llm")
        if (type(memory_seconds) not in (int, float)
                or not 0.000001 <= memory_seconds < timedelta.max.total_seconds()):
            raise ValueError("记忆整理间隔必须为正秒数")
        self.memory = Memory(llm=llm, snapshot_dir=snapshot_dir, embed=embed)
        self.observation = Observation(llm=llm, memory=self.memory, aliases=aliases)
        self.character_state = CharacterState(llm=llm)
        self._interval = timedelta(seconds=memory_seconds)
        self._time = None
        self._unfinished = None
        self._lock = Lock()
        if start_time is not None:
            self._start_clock(_parse_time(start_time))

    def _start_clock(self, now):
        self.character_state.initialize(now)
        self._time = now
        self._last_memory = now

    def update(self, time, result, *, trace=None) -> str:
        """接收宿主时间和本轮新增结果，返回情景、人物印象与情绪需求组成的文本。

        result 可传单条工具返回、通知或它们组成的列表。没有新信息时传 None。
        例如 soul.update("09:00", {"tool": "payment.status", "result": {"status": "已付款"}})。
        """
        with self._lock:
            now = _parse_time(time)
            stamp = time.isoformat() if isinstance(time, datetime) else time
            if self._time is not None and ((now.tzinfo is None) != (self._time.tzinfo is None) or now < self._time):
                raise ValueError("时间不能倒退，时区格式应保持一致")

            # 观察成功时已写入情节记忆。后续步骤失败就接着处理，不重复生成事件。
            if self._unfinished is None:
                actions, pending = self.observation.parse_results(result)
                log = {}
                situation, scene = self.observation.observe(stamp, actions, pending=pending, trace=log)
                if self._time is None:
                    self._start_clock(now)
                self._unfinished = (now, deepcopy(result), situation, scene, log)
            saved_time, saved_result, situation, scene, log = self._unfinished
            if saved_time != now or saved_result != result:
                raise ValueError("上一轮尚未完成，请使用该轮原时间和原结果重试")
            if trace is not None:
                trace.update(deepcopy(log))

            consolidation = {}
            if now - self._last_memory >= self._interval:
                if trace is not None:
                    trace.setdefault("memory", {})["consolidation"] = consolidation
                self.memory.consolidate(trace=consolidation if trace is not None else None)
                self._last_memory = now
            impressions = {}
            people = self.memory.get_prompt(situation, trace=impressions if trace is not None else None)
            if trace is not None:
                memory_log = trace.setdefault("memory", {})
                memory_log.setdefault("consolidation", None)
                memory_log.setdefault("output", {}).update(impressions)
            _, state = self.character_state.update(situation, trace=trace)
            prompt = "\n\n".join(part for part in (scene, people, state) if part)
            self._time = now
            self._unfinished = None
            return prompt
