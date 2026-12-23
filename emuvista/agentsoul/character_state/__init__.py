"""人物状态（CharacterState）维护一位居民的情绪与需求。

核心问题
    事件有进展或只是时间过去时，哪些感受会发生变化？

模块作用
    提供人物状态入口、配置与评分标准。情绪和需求分别维护，最后一起筛选。


一、输入示例

    state = CharacterState(llm=llm)
    state.initialize("08:00")
    situation = {"current_time": "08:01", "by_counterpart": {}, "previous_events": {}}


二、方法与处理流程

    initialize() 建立情绪和需求
        ↓
    update(situation) 先推进时间，有事件变化时才评价
        └── snapshot() 可在更新后读取当前强度、原因与入选状态


三、输出示例

    上述空轮返回的 StateSnapshot 中 selected 为 []，各维度仍保留连续数值。


四、关键设计说明

    状态层只提供结构化结果。由认知层把主次状态渲染成第一人称文本。
"""

from .appraisal import GROUPS, RATINGS
from .character_state import CharacterState
from .config import StateConfig

__all__ = ["CharacterState", "StateConfig", "GROUPS", "RATINGS"]
