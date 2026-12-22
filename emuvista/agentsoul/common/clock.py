"""时间解析（Clock）把不同写法的时间转成可计算的 datetime。

核心问题
    单日测试只写 08:05，正式运行又有日期和时区，两者分别会得到什么时间？

模块作用
    认知层和人物状态用 parse_time() 读取宿主时间，记忆层的 timestamp() 也复用它。
    这里负责解析和时区转换。当前时间由宿主给出，是否允许推进由调用方判断。


一、输入示例

    单日回放和跨天运行分别使用下面两种输入，示例来自两条独立的时间线。

    clock_only = "08:05"
    with_offset = "2026-01-02T08:05:00+08:00"
    same_in_utc = "2026-01-02T00:05:00Z"


二、方法与处理流程

    parse_time(value)
        ├── 已经是 datetime → 保留该对象表示的时刻，继续检查时区
        ├── 字符串 → 将 Z 换为 +00:00，先用 datetime.fromisoformat() 解析
        │   └── 解析失败 → 尝试 time.fromisoformat()，成功时补上 2000-01-01
        └── 其他输入，或两次解析均失败 → 抛出 ValueError
        ↓
    解析成功后检查时区
        ├── 有时区 → 转成带 UTC 时区的 datetime
        └── 无时区 → 保持无时区，不假定本地时间或 UTC


三、输出示例

    parse_time(clock_only) → datetime(2000, 1, 1, 8, 5)
    parse_time(with_offset) → datetime(2026, 1, 2, 0, 5, tzinfo=timezone.utc)
    parse_time(same_in_utc) == parse_time(with_offset) → True


四、关键设计说明

    为什么跨天必须写日期？
        单独传 "23:59" 和 "00:01" 都会补上同一天，后者会比前者早。
        同一居民的连续更新也要保持时区信息一致。认知层会拒绝混用有时区和无时区的时间。
        记忆层的 timestamp() 在此函数返回后另行去掉时区标记，方便在库内比较。
"""

from datetime import datetime, time, timezone


def parse_time(value):
    """实验用 ISO 日期时间。单日回放也接受 HH:MM，跨天请提供日期。"""
    if isinstance(value, datetime):
        stamp = value
    elif isinstance(value, str):
        try:
            stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            stamp = datetime.combine(datetime(2000, 1, 1).date(), time.fromisoformat(value))
    else:
        raise ValueError("需要提供当前时间")
    return stamp.astimezone(timezone.utc) if stamp.tzinfo else stamp
