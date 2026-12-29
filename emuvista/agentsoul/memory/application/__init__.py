"""记忆应用层（Application）把读写、整理和联想组织成可单独调用的操作。

核心问题
    收据到达、后台整理、下一次回忆，各自会改变哪些数据？

模块作用
    这是应用层的阅读索引。对外从 AgentSoul.memory 导入 Memory。
    认知层决定何时调用，application/memory.py 负责把数据交给相应机制。


一、输入示例

    接续时 Alice 已有 m1，内容是 Bob 同意在 20 元预算内采购。
    认知层交来 ["Bob 发来 18 元收据。"]，记忆应用层确认属于 m1，构造以下写入内容。

    events_to_save = {"Bob": [{
        "id": "m1", "event": "点心采购", "importance": 0.6,
        "description": "Bob 称点心已买好，发来 18 元收据，预算为 20 元。"
    }]}


二、方法与处理流程

    接收 · Memory.integrate_observations(items, now="08:05")
        ├── observations.py 组织检索、写回和进展判断
        └── continuity.py 判断历史接续并按需更新摘要

    写入 · Memory.upsert_events(events_to_save, now="08:05", expected_versions={"m1": 2})
        └── episodes.py 检查人物和版本，构造更新后的 m1

    按需整理 · Memory.consolidate()
        ├── consolidation.py 准备变化事件和旧认识，请模型提出变化
        └── evidence.py 检查引用，核对支持与反例，形成待发布的 s1

    按需读取 · Memory.associate()
        ├── associations.py 围绕可见事件挑选回忆
        └── selection.py 只在 plan_c 模式下用模型再筛一遍

    单独存取 · Memory.save() / restore() 通过 snapshots.py 保存或恢复记忆库与进度


三、输出示例

    写入返回以编号为键的字典。对结果 written 取值可见
    written["m1"].updated_at → "08:05"
    written["m1"].content → "Bob 称点心已买好，发来 18 元收据，预算为 20 元。"
    若按最新版本再写同一条，返回 {}。


四、关键设计说明

    一次写入会同时产生印象吗？
        写入只更新情节。后台整理安排在另一个时点，模型可以判断本次没有值得提炼的新认识。
"""
