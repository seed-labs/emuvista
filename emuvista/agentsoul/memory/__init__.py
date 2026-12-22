"""记忆模块（Memory）保存发生过的事，提炼认识，并在需要时把相关记忆交回认知层。

核心问题
    Bob 发来收据，Alice 怎么知道这和上次的承诺有关？之后想起这件事，她对 Bob 又有什么印象？

模块作用
    这里导出 Memory。要了解一轮中的调用顺序，先看下方流程。
    要看具体实现，从 application/memory.py 进入。数据模型和检索算法在 infrastructure/。


一、输入示例

    Alice 的记忆里已有 m1「Bob 答应采购点心，预算 20 元。」。
    08:05，观察模块把来信概括为一条当前事件。认知层用它查前情。

    current_events = {"Bob": [{
        "event": "点心采购", "description": "Bob 称买了点心，发来 18 元收据。",
        "importance": 0.6, "source": ["b1"]
    }]}


二、方法与处理流程

    前台 · 认知层每轮按需调用，记忆模块只处理其中的记忆操作
        ├── search_events(current_events, now="08:05") 找到接续候选 m1
        ├── 认知层判断是同一次采购，生成保留预算与收据的新摘要
        ├── upsert_events() 按检索时读到的版本更新 m1
        └── associate() 用当前与驻留事件的编号，查还能想起哪些经历和认识

    后台 · 本轮提示词生成后，认知层按模拟时间检查是否到期
        ├── prepare_consolidation() 取自上次整理以来有变化的情节
        └── consolidate() 提炼、审核并发布认识。本例得到一条新印象 s1
            ↓
    以后若 m1 再次可见，associate() 就有机会选中 s1。


三、输出示例

    假设 08:30 已完成整理，08:31 再用 m1 触发联想。

    request = {"current_time": "08:31", "event_ids": ["m1"]}
    groups = memory.associate(request)

    本例返回
    {"m1": {"event": "点心采购", "episodes": [], "knowledge": [s1]}}

    这里 s1 是记忆对象，读取 groups["m1"]["knowledge"][0].content 得到
    “Bob 采购点心时挺留意预算。”


四、关键设计说明

    为什么 episodes 为空？
        m1 已在当前情景中，联想会排除当前可见的事件，避免把同一笔采购重复写进提示词。
        s1 是从经历得出的认识，仍可作为补充。最终文本由认知层生成。

    怎样核对例子？
        tests/memory/V0.2/result/ 下的 01 至 09 分别记录各机制的输入输出。
        测试采用固定模型回复，示例中的印象措辞随实际模型和材料而变。
"""

from .application.memory import Memory

__all__ = ["Memory"]
