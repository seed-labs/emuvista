"""组件入口（AgentSoul）初始化一名居民并转交每轮输入。

核心问题
    宿主最少要提供什么，才能拿到一段可供行动前参考的文本？

模块作用
    创建并连接三个模块和认知层，管理实例边界。llm 由宿主提供。


一、输入示例

    soul = AgentSoul(llm=llm, start_time="08:00", persona={"name": "Alice"})
    result = {"person": "Bob", "source": "chat", "content": "预算 20 元，我来买。"}
    prompt = soul.update("08:01", result)


二、方法与处理流程

    AgentSoul.__init__() 检查模型接口和整理间隔
        ├── 创建 Memory，可从 memory_path 恢复记忆
        ├── 把已知别名交给 Observation，创建独立 CharacterState
        └── 把三个实例、起点和整理间隔交给 Cognition
    update(time, result) 交给 Cognition.update() 跑一轮
        └── 可传 trace={} 收集诊断数据，返回类型不变


三、输出示例

    V0.2 兼容回放首轮返回的字符串为
    【当前时间】08:01

    【当前情景】
    点心采购：Bob 答应采购点心，预算 20 元。

    【人物状态】
    因为采购有进展，我挺高兴的，总会想到事情顺利的一面，想把这份快乐分享出去。


四、关键设计说明

    每轮只传新增结果，空轮传 None。宿主负责行动。默认按传入时间每半小时检查一次记忆整理。
"""

from datetime import timedelta

from . import checkpoint
from .character_state import CharacterState, StateConfig
from .cognition import Cognition
from .llm import LLM
from .memory import Memory
from .observation import Observation
from .persona import Persona


class AgentSoul:
    """每位居民初始化一次，空闲时推进状态，决策前交付新信息。"""

    def __init__(self, llm: LLM, *, start_time=None, aliases=None, snapshot_dir=None,
                 memory_seconds=Cognition.DEFAULT_MEMORY_SECONDS, embed=None, rerank=None, memory_path=None,
                 min_similarity=0.6, min_keyword=0.0, consolidation_chars=24000,
                 association_mode="standard", persona: Persona | dict | None = None, legacy_observation=False,
                 physical_world=False, initial_hunger=0):
        """默认使用自然语言观察。legacy_observation=True 供旧版信念、事件流程回放。"""
        if type(legacy_observation) is not bool:
            raise TypeError("legacy_observation 应为布尔值")
        if not callable(getattr(llm, "generate_json", None)):
            raise TypeError("需要提供支持 generate_json 的 llm")
        if (type(memory_seconds) not in (int, float)
                or not 0.000001 <= memory_seconds < timedelta.max.total_seconds()):
            raise ValueError("记忆整理间隔必须为正秒数")
        memory = Memory(llm=llm, snapshot_dir=snapshot_dir, embed=embed, rerank=rerank,
                        min_similarity=min_similarity, min_keyword=min_keyword,
                        consolidation_chars=consolidation_chars, association_mode=association_mode)
        if memory_path is not None:
            memory.restore(memory_path)
        observation = Observation(llm=llm, aliases={**memory.aliases, **(aliases or {})})
        character_state = CharacterState(llm=llm, physical_world=physical_world,
                                         config=StateConfig(initial_hunger=initial_hunger))
        self._cognition = Cognition(
            llm=llm, observation=observation, memory=memory, persona=persona, legacy_observation=legacy_observation,
            character_state=character_state, start_time=start_time, memory_seconds=memory_seconds,
        )

    def load(self, settings):
        """新实例加载已保存的状态，返回宿主保存的进度。"""
        return checkpoint.load(self, settings)

    def save(self, settings, metadata):
        """把居民记忆、需求提醒时间和宿主进度一起保存。"""
        checkpoint.save(self, settings, metadata)

    def apply_physical_event(self, time: str, event: dict) -> bool:
        """按模拟时间应用本居民的进食、入睡或起床回执。已处理过的事件返回 False。"""
        return self._cognition.apply_physical_event(time, event)

    @property
    def sleeping(self):
        return self._cognition.character_state._sleeping

    def advance(self, time, idle=None):
        """时钟推送只更新情绪和需求，不进行观察、联想或记忆整理。"""
        previous = self._cognition._time
        state = self._cognition.advance(time)
        if idle is None:
            return state
        now = self._cognition._time
        if now == previous:
            return {}
        character = self._cognition.character_state
        if (character.physical_world and self.sleeping
                and state["scores"]["needs"]["fatigue"] <= character.config.natural_wake_fatigue):
            # The game must confirm that the bed was released before fatigue can grow again.
            return {"natural_wake": True, "needs": [], "stimulus": "", "first": False}
        signals = character.signals
        due = signals.check(now, state["scores"]["needs"], idle)
        return {"needs": due, "stimulus": "".join(signals.messages[key] for key in due),
                "first": previous is None}

    def update(self, time, result, *, trace=None) -> str:
        """交付本轮时间和新增信息，返回可直接提供给宿主的决策参考。

        trace 仅供本地调试，不影响返回类型。
        例如 soul.update("09:00", {"tool": "payment.status", "result": {"status": "已付款"}})。
        空轮传 None。已写回后出错时，使用原时间和原输入重试。
        """
        return self._cognition.update(time, result, trace=trace)
