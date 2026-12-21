"""记忆存储（MemoryStore）暂存一批变更，并为实际改变的记录分配版本。

核心问题
    Bob 发来收据后，怎样更新同一个 m1？如果再发一次，版本还会变吗？

模块作用
    Memory.retain() 把记忆单元和显式关系交给这里。updated() 先在副本上检查整批变更，
    成功后把候选库交还 Memory。索引刷新、并发控制和发布由调用方负责。


一、输入示例

    独立例子，从空库演示。为便于看清版本变化，这里直接用 Bob，省去昵称确认那一次写入。

    store = MemoryStore()
    ids = store.reserve("m", 1)
    m1 = MemoryUnit(ids[0], "episodic", "Bob 答应采购点心，预算 20 元。",
                    title="点心采购", entities=(Entity("person", "Bob"),),
                    occurred_at="08:01", updated_at="08:01", importance=0.7)
    before = store.updated([m1])

    from dataclasses import replace
    receipt = replace(m1, content="Bob 称点心已买好，发来 18 元收据，预算为 20 元。",
                      updated_at="08:05", importance=0.6)


二、方法与处理流程

    MemoryStore.__init__() 建空库，reserve() 预留一个编号，得到 ["m1"]
        ↓
    after = before.updated([receipt])
        ├── _copy_for_write() 复制记录表、关系表、版本和编号计数器
        ├── _update_units() 跳过相同记录，为变化项增加版本，核对整批情节引用
        └── _update_links() 检查显式边的类别与端点，登记关系变化
        ↓
    返回内存中的库 → 调用方确认索引可更新后才发布

    独立的文件路径
        ├── dump() 导出可存档的字典，load() 从字典恢复记录与计数器
        ├── save_json() 通过 staged_json() 写临时文件，成功后替换目标文件
        └── from_event_snapshot() 读取早期实验中的事件与人物档案


三、输出示例

    before.units["m1"].content → "Bob 答应采购点心，预算 20 元。"
    after.units["m1"] == receipt
    before.versions == {"m1": 1}
    after.versions == {"m1": 2}
    after.counters == {"m": 1, "s": 0}
    after.updated([receipt]) is after  # 原样重放，版本仍为 2


四、关键设计说明

    什么会变？
        预留编号直接推进 counters，不写记录。updated() 返回新库，旧库仍可读。
        m1 标识同一件事，versions["m1"] 标识这件事最后改动时的全库版本。
        校验失败时调用方拿不到这批变更，已预留的编号仍然保留。
"""

import json
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path
from uuid import uuid4

from .models import Entity, Link, MemoryUnit


@contextmanager
def staged_json(path, data):
    """先在锁外写临时文件。调用方核对记忆版本后再发布。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(f".{uuid4().hex}.tmp")
    try:
        temp.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2), encoding="utf-8")
        yield temp
    finally:
        temp.unlink(missing_ok=True)


def save_json(path, data):
    with staged_json(path, data) as temp:
        temp.replace(path)


class MemoryStore:
    def __init__(self):
        self.units = {}
        self.links = {}
        self.versions = {}
        self.revision = 0
        self.counters = {"m": 0, "s": 0}

    def reserve(self, prefix, count):
        """从指定序列预留连续编号，立即推进计数器，不创建记忆单元。"""
        if type(count) is not int or count < 0:
            raise ValueError("数量必须是非负整数")
        first = self.counters[prefix] + 1
        self.counters[prefix] += count
        return [f"{prefix}{i}" for i in range(first, first + count)]

    def updated(self, units, links=()):
        """复制索引表，复用未改变的不可变单元。证据和共享实体关系从单元派生。"""
        result = self._copy_for_write()
        result._update_units(units)
        result._update_links(links, self.links)
        return self if self.revision == result.revision else result

    def _copy_for_write(self):
        result = MemoryStore()
        result.units = self.units.copy()
        result.links = self.links.copy()
        result.versions = self.versions.copy()
        result.revision = self.revision
        result.counters = self.counters.copy()
        return result

    def _update_units(self, units):
        seen = set()
        for unit in units:
            if not isinstance(unit, MemoryUnit) or unit.id in seen:
                raise ValueError("无效记忆或同一批次编号重复")
            key = unit.id
            seen.add(key)
            if self.units.get(key) == unit:
                continue
            self.revision += 1
            self.units[key] = unit
            self.versions[key] = self.revision
            self.counters[key[0]] = max(self.counters[key[0]], int(key[1:]))
        for key in seen:
            for ref in self.units[key].evidence_ids:
                if ref not in self.units or self.units[ref].type != "episodic":
                    raise ValueError(f"{key} 引用了不存在的情节证据 {ref}")

    def _update_links(self, links, prior_links):
        for link in links:
            if not isinstance(link, Link) or link.kind in ("entity", "evidence"):
                raise ValueError("请通过 entities 和 evidence_ids 建立实体与证据关系")
            if link.source not in self.units or link.target not in self.units:
                raise ValueError("关系端点不存在")
            key = (link.source, link.target, link.kind)
            if prior_links.get(key) != link:
                self.links[key] = link
                self.revision += 1

    def dump(self):
        records = []
        for unit in self.units.values():
            fields = asdict(unit)
            fields["entities"] = list(fields["entities"])
            fields["evidence_ids"] = list(fields["evidence_ids"])
            fields["opposing_ids"] = list(fields["opposing_ids"])
            records.append(fields)
        return {"format": 1, "revision": self.revision, "versions": self.versions.copy(),
                "counters": self.counters.copy(), "links": [asdict(link) for link in self.links.values()],
                "units": records}

    @classmethod
    def from_event_snapshot(cls, data):
        """仅在读入早期实验的 episodic / semantic 文件时转换一次，不补造证据。"""
        units = [MemoryUnit(key, "episodic", row["description"], title=row["event"],
                            entities=tuple(Entity("person", p) for p in row["persons"]))
                 for key, row in data["episodic"].items()]
        number = 0
        for person, profile in data["semantic"].items():
            for field, nature, category in (("background", "fact", "facts"),
                                            ("impression", "opinion", "impressions")):
                if profile[field]:
                    number += 1
                    units.append(MemoryUnit(f"s{number}", "semantic", profile[field],
                                            entities=(Entity("person", person),),
                                            nature=nature, category=category))
        return cls().updated(units)

    @classmethod
    def load(cls, data):
        if data["format"] != 1:
            raise ValueError("不支持的记忆快照格式")
        units = []
        for record in data["units"]:
            fields = dict(record)
            fields["entities"] = tuple(Entity(**e) for e in fields["entities"])
            units.append(MemoryUnit(**fields))
        store = cls().updated(units, (Link(**item) for item in data["links"]))
        counters, versions, revision = data["counters"], data["versions"], data["revision"]
        if (type(revision) is not int or revision < store.revision
                or set(versions) != set(store.units)
                or any(type(v) is not int or not 0 < v <= revision for v in versions.values())
                or set(counters) != {"m", "s"}
                or any(type(counters[p]) is not int or counters[p] < n for p, n in store.counters.items())):
            raise ValueError("快照中的编号或版本不一致")
        store.counters, store.versions, store.revision = counters.copy(), versions.copy(), revision
        return store
