"""记忆快照（Snapshots）保存记录、别名和整理进度，并生成人可读的摘要。

核心问题
    Alice 重启以后还能认出 Bob 吗？之前预留但尚未写入的 m2 会被重复分配吗？

模块作用
    Memory.save() 和后台整理都使用本文件构造字典。load_snapshot() 将文件还原为可接续的库，
    Memory.restore() 负责确认目标库为空、重建索引并接管进度。


一、输入示例

    沿用采购测试。store 中有 m1 和 s1，全库版本为 4，m2 已预留。
    cursor = 3       # 已整理完第 3 版时可见的情节
    aliases = {"usr7": "Bob"}
    from datetime import datetime, timezone
    captured_at = datetime(2026, 1, 1, 8, 30, tzinfo=timezone.utc)
    path = "alice.json"
    这里用固定 UTC 时刻说明文件格式。实际采集时间由 Memory 传入。


二、方法与处理流程

    主动保存 · memory.save(path)
        ├── build_snapshot(store, cursor, captured_at, aliases) 组装完整快照
        │   └── store.dump() 保存单元、关系、版本和预留编号
        └── 由 store.py 的 save_json() 写入文件

    周期整理 · build_consolidation_snapshot(working, batch)
        ├── 在完整快照上补充 episodic，便于阅读当前有效情节
        └── profiles_for_people() 汇总有效的单人事实与印象，放在 semantic 下

    恢复 · restored, progress, names = load_snapshot(path)
        ├── 检查别名，MemoryStore.load() 还原 bank，核对整理游标
        └── 早期实验文件没有 bank 时，从旧的情节和人物档案重建


三、输出示例

    主动保存构造的字典为
    {"captured_at": "2026-01-01T08:30:00+00:00", "bank": store.dump(),
     "aliases": {"usr7": "Bob"}, "consolidated_revision": 3}

    文件恢复后的三个值为 (restored, 3, {"usr7": "Bob"})，其中 restored 是 MemoryStore。
    restored.revision == 4
    restored.reserve("m", 1) → ["m3"]
    profiles_for_people(restored) → {"Bob": {"background": "", "impression": "Bob 采购点心时挺留意预算。"}}


四、关键设计说明

    为什么游标是 3，版本却是 4？
        被整理的情节截至第 3 版，提炼出的 s1 让库升到第 4 版。游标只说明已经处理到哪里。
        完整恢复依赖 bank。人物摘要只收录单人事实和印象，经验、方法等仍保存在 bank 中。
"""

import json
from pathlib import Path

from ..infrastructure import MemoryStore
from .episodes import check_person


def profiles_for_people(store, people=None):
    """按人投影事实和印象，仅供快照和单独回放，不参与生成或决策。"""
    out = {}
    for unit in store.units.values():
        if not unit.active or unit.category not in ("facts", "impressions") or len(unit.persons) != 1:
            continue
        person, = unit.persons
        if people is not None and person not in people:
            continue
        field = "impression" if unit.category == "impressions" else "background"
        profile = out.setdefault(person, {"background": "", "impression": ""})
        profile[field] = " ".join(filter(None, (profile[field], unit.content)))
    return out


def build_snapshot(store, cursor, captured_at, aliases):
    return {"captured_at": captured_at.isoformat(), "bank": store.dump(),
            "aliases": aliases.copy(), "consolidated_revision": cursor}


def load_snapshot(path):
    """返回 (记忆库, 已整理到的版本, 别名表)。恢复检索索引由 Memory.restore() 完成。"""
    data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    return parse_snapshot(data)


def parse_snapshot(data):
    aliases = data.get("aliases", {})
    for alias, name in aliases.items():
        check_person(alias)
        check_person(name)
        if "self" in (alias, name) or name in aliases:
            raise ValueError("无效的人物别名")
    if "bank" in data:
        store = MemoryStore.load(data["bank"])
        cursor = data["consolidated_revision"]
        if type(cursor) is not int or not 0 <= cursor <= store.revision:
            raise ValueError("无效的整理游标")
    else:
        store = MemoryStore.from_event_snapshot(data)
        cursor = store.revision
    return store, cursor, aliases


def build_consolidation_snapshot(working, batch):
    base = batch.store
    snapshot = build_snapshot(working, base.revision, batch.captured_at, batch.aliases)
    snapshot["episodic"] = {k: u.as_event() for k, u in base.units.items() if u.active and u.type == "episodic"}
    snapshot["semantic"] = profiles_for_people(working)
    return snapshot
