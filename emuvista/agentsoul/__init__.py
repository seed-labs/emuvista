"""AgentSoul 包入口。

核心问题
    宿主怎样使用认知组件？

模块作用
    导出 AgentSoul 和宿主使用的 create 工厂。


一、输入示例

    from emuvista.agentsoul import AgentSoul


二、方法与处理流程

    AgentSoul(llm=llm) 为一个居民创建实例
        └── soul.update(time, result) 交付本轮新增信息


三、输出示例

    宿主得到一段中文决策参考。没有新信息时也能用 None 推进时间。


四、关键设计说明

    同一个居民跨轮复用同一个实例。对外接入示例见 agent_soul.py。
"""

from .agent_soul import AgentSoul
from .llm import resident_llm


def create(persona=None, initial_hunger=0, *, physical_world=False):
    """使用当前模型配置创建 AgentSoul。"""
    # Existing DSH hosts pass (physical_world, initial_hunger) positionally.
    if isinstance(persona, bool):
        physical_world, persona = persona, None
    return AgentSoul(resident_llm(), persona=persona, physical_world=physical_world,
                     initial_hunger=initial_hunger)


__all__ = ["AgentSoul", "create"]
