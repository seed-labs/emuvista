"""Observation 包入口，提供 Observation 类，供认知层和独立测试调用。

核心问题
    从哪里开始观察？交给它一条消息，能拿回什么？

模块作用
    本文件从 observation.py 导出 Observation 类，方便调用方直接从包中导入。
    下面用一条已知发件人的通知展示最短调用方式。完整的双向问答见 observation.py。


一、输入示例

    假设调用方已提供共享模型 llm，Alice 刚收到 Bob 的回复。

    from emuvista.agentsoul.observation import Observation

    observer = Observation(llm=llm)
    result = {
        "source": "chat",
        "person": "Bob",
        "time": "08:10",
        "text": "点心我来买，预算 20 元。"
    }
    observed = observer.observe("08:12", result)


二、方法与处理流程

    本文件导出 Observation 类。下面两个方法都在 observation.py 中实现。

    Observation.__init__(llm=llm)
    为 Alice 保存共享模型和初始身份表，后续各轮复用同一个实例。
        ↓
    Observation.observe("08:12", result)
    接收本轮时间和新增信息，组织以下处理。
        │
        ├── perception.collect_records() 将 Bob 的通知整理成一条来信
        ├── identity.update_aliases() 用本轮身份线索补全身份表
        ├── identity.resolve_aliases() 解析交互对象，本例保留已知的 Bob
        ├── perception.prepare_observations() 分离临时反馈，标明方向并按时间排序
        ├── belief.create_beliefs() 从来信提炼出判断 b1
        └── event.create_events_by_counterpart() 将 b1 整理为 Bob 名下的“点心采购”
        ↓
    返回 observed → 交给认知层


三、输出示例

    observed = {
        "current_time": "08:12",
        "by_counterpart": {
            "Bob": [
                {
                    "event": "点心采购",
                    "description": "Bob 答应购买点心，预算 20 元。",
                    "importance": 0.5,
                    "source": ["b1"]
                }
            ]
        }
    }

    本例只传入一条回复，因此事件只引用本轮的一条信念 b1。


四、关键设计说明

    为什么每位居民都要有自己的 Observation 实例？
        同一个账号，Alice 可能已经知道对方是 Bob，另一位居民可能还不认识他。
        每位居民跨轮复用自己的实例，就能保留各自的认识。
"""

from .observation import Observation

__all__ = ["Observation"]
