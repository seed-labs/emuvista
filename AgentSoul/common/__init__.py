"""公共约定（Common）供观察、记忆、人物状态和认知层分别使用。

核心问题
    一张收据经过多个模块，怎样让大家用相同的方式读时间、认事件、核对数字？

模块作用
    这里是阅读索引。各模块按需从下面四个文件导入类型或函数。
    Common 没有统一的执行入口，也不保存某位居民的记忆、状态或模型连接。


一、输入示例

    Alice 在 08:05 收到 Bob 的收据。观察模块已把来信整理成一个事件。

    current_time = "08:05"
    event = {
        "event": "点心采购", "description": "Bob 称买了点心，发来 18 元收据。",
        "importance": 0.6, "source": ["b1"]
    }


二、方法与处理流程

    按要解决的问题选择文件。以下是四种用法，可以独立查看。

        ├── contracts.py · 当前事件交给谁？看 ObservationResult、SituationResult 等字段约定
        ├── clock.py · 时间怎样比较？parse_time() 把字符串转为 datetime
        ├── events.py · 摘要漏了什么？verify_summary() 检查格式，核对编号与金额
        │   └── 发现可修复的细节问题时，才通过调用方提供的模型请求一次修复
        └── text.py · 怎样匹配字词与编号？keywords()、identifiers() 为校验和检索提取线索


三、输出示例

    观察模块交给认知层的字典符合 ObservationResult
    {"current_time": current_time, "by_counterpart": {"Bob": [event]}}

    同一份数据还能分别得到
    parse_time(current_time) → datetime(2000, 1, 1, 8, 5)
    keywords(event["event"]) → ["点心", "心采", "采购"]
    importance(event) → 0.6


四、关键设计说明

    想看“谁决定接续哪一件事”时去哪里？
        cognition/continuity.py 负责接续。这里提供字段约定和可复用的检查规则。
        想对照接续前后交给不同模块的字典，可以先读 contracts.py。
"""
