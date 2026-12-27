"""认知层（Cognition）把三个认知模块的结果组织成一轮决策参考。

V0.3 单独调度观察时使用 ObservationCoordinator(observer, persona=me).comprehend(time, result)。
完整更新默认把自然语言列表直接交给记忆应用层。

核心问题
    一次新观察怎样影响记忆、当前感受和最后看到的情景？

模块作用
    由 AgentSoul 持有，负责跨模块的顺序、短期上下文和失败续跑。


一、输入示例

    time = "08:05"
    result = {"person": "Bob", "source": "chat", "content": "花了 18 元，这是收据。"}


二、方法与处理流程

    Cognition.update() 调用观察模块理解本轮输入
        ├── Memory.integrate_observations() 接续与写回，区分可见事项和新进展
        ├── Situation.present() 调度当轮反馈与短期驻留
        ├── Memory.associate() 围绕可见事项联想
        ├── CharacterState.update() 按时间和新进展更新人物状态
        ├── prompt.render_prompt() 拼成决策参考
        └── ConsolidationScheduler.schedule() 检查本轮是否该提交后台整理


三、输出示例

    返回中文字符串。其中的当前情景为
    点心采购：Bob 称点心已买好，发来 18 元收据，预算为 20 元。


四、关键设计说明

    观察负责当前理解，记忆负责跨轮记录，人物状态负责情绪和需求。认知层决定何时调用它们。
"""

from .cognition import Cognition
from .observe import ObservationCoordinator

__all__ = ["Cognition", "ObservationCoordinator"]
