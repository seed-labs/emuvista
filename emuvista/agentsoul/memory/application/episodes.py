"""情节维护（Episodes）对照旧记录，把真正发生的变化转换为可写入的记忆单元。

核心问题
    同一笔采购先有承诺，后有收据，又重发一次收据，哪些内容要保存？

模块作用
    认知层已决定新消息属于哪件事，Memory.upsert_events() 将带编号的事件交给这里。
    本文件准备待写列表，Memory.retain() 负责提交。


一、输入示例

    库内已有 m1，08:01 的描述为“Bob 答应采购点心，预算 20 元。”，参与人是 Bob，版本为 2。

    events_to_save = {"Bob": [{
        "id": "m1", "event": "点心采购", "importance": 0.6,
        "description": "Bob 称点心已买好，发来 18 元收据，预算为 20 元。"
    }]}
    now = "08:05"
    expected_versions = {"m1": 2}


二、方法与处理流程

    updates = validate_events(events_to_save)
        ├── check_person() 核对交互对象和参与人，检查编号、正文和重要性
        └── 按编号重新组织，未传 persons 时补为 ["Bob"]
        ↓
    batch = prepare_event_updates(store, updates, now, expected_versions)
        ├── 校验版本、有效性与原参与人。当前版本不符时中止
        ├── 描述与参与人都未变 → 跳过这条
        └── 有变化 → _build_episode() 生成新单元，保留首次时间和原有非人物实体
            └── 若只补充参与人，保留旧标题、正文与重要性
        ↓
    返回 batch → Memory.upsert_events() 在列表非空时调用 retain()

    其他入口
        ├── resolve_aliases() 检查别名映射，返回替换了相关人物实体的库和合并后的别名表
        └── read_import_file() 读入无编号事件，交给 Memory.import_events() 分配编号


三、输出示例

    08:05 的 batch 为
    [MemoryUnit("m1", "episodic", "Bob 称点心已买好，发来 18 元收据，预算为 20 元。",
                title="点心采购", entities=(Entity("person", "Bob"),),
                occurred_at="08:01", updated_at="08:05", importance=0.6)]

    08:06 对最新版本重放相同内容，batch 为 []，Memory.upsert_events() 最终返回 {}。


四、关键设计说明

    为什么有时多了一位参与人也写回？
        要让以后按这个人查找时能找到该经历。是否构成让人物状态重新评价的新进展，
        由 cognition/residency.py 的 collect_progress() 另行判断。
"""

import json
import re
from dataclasses import replace
from pathlib import Path

from ...common.events import importance, same_description
from ..infrastructure import Entity, MemoryUnit
from ..infrastructure.models import timestamp


def check_person(person):
    if not isinstance(person, str) or not person.strip() or person != person.strip():
        raise ValueError("交互对象应为非空标识，首尾不能有空格")


def resolve_aliases(store, aliases, moves):
    combined = {**aliases, **moves}
    for alias, name in combined.items():
        check_person(alias)
        check_person(name)
        if name in combined:
            raise ValueError("昵称必须直接映射到姓名")
    updates = []
    for unit in store.units.values():
        if any(name in moves for name in unit.persons):
            entities = tuple(Entity("person", moves[e.key]) if e.kind == "person" and e.key in moves
                             else e for e in unit.entities)
            updates.append(replace(unit, entities=entities))
    return store.updated(updates), combined


def validate_events(events_to_save):
    """将按交互对象分组的输入转成按 m 编号索引的字典，保留全部参与人。"""
    updates = {}
    for person, items in events_to_save.items():
        check_person(person)
        for item in items:
            if (not isinstance(item, dict) or set(item) - {"id", "event", "description", "persons", "importance"}
                    or not all(isinstance(item.get(k), str) and item[k].strip()
                               for k in ("id", "event", "description"))
                    or not re.fullmatch(r"m[1-9][0-9]*", item["id"])):
                raise ValueError("事件需要 m 编号、非空 event 和 description")
            people = item.get("persons", [person])
            if not isinstance(people, list) or person not in people:
                raise ValueError("事件参与人必须包含当前交互对象")
            for participant in people:
                check_person(participant)
            key = item["id"]
            if key in updates:
                raise ValueError(f"同一批记录重复使用事件编号 {key}")
            importance(item)
            updates[key] = dict(item, persons=list(dict.fromkeys(people)))
    return updates


def prepare_event_updates(store, updates, now, expected_versions):
    """只生成待写入的 MemoryUnit 列表。版本冲突时整批终止，不在这里修改库。"""
    batch = []
    for key, item in updates.items():
        old = store.units.get(key)
        if expected_versions is not None and store.versions.get(key) != expected_versions.get(key):
            raise ValueError(f"{key} 的前情已变，请重新检索")
        if old and not old.active:
            raise ValueError(f"{key} 已失效，不能接续")
        if old and not set(old.persons).issubset(item["persons"]):
            raise ValueError(f"{key} 缺少原参与人")
        repeated = old and same_description(old.content, item["description"])
        if repeated and set(old.persons) == set(item["persons"]):
            continue
        if old and now and old.updated_at and timestamp(now) < timestamp(old.updated_at):
            raise ValueError(f"{key} 不能用更早的观察覆盖最新进展")
        batch.append(_build_episode(item, old, repeated, now))
    return batch


def _build_episode(item, old, repeated, now):
    people = item["persons"]
    key = item["id"]
    title = old.title if repeated else item["event"]
    content = old.content if repeated else item["description"]
    score = importance(item, old.importance if old else None)
    if repeated:
        score = old.importance
    entities = [Entity("person", p) for p in people]
    if old:
        entities.extend(e for e in old.entities if e.kind != "person")
    return MemoryUnit(key, "episodic", content, title=title, entities=entities,
                      occurred_at=(old.occurred_at if old else None) or now,
                      updated_at=now or (old.updated_at if old else None),
                      importance=score if score is not None else .5)


def read_import_file(path):
    data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError("导入文件应按人物组织事件列表")
    for person, items in data.items():
        check_person(person)
        if not isinstance(items, list) or any(
            not isinstance(item, dict) or set(item) != {"event", "description"}
            or not all(isinstance(v, str) and v.strip() for v in item.values())
            for item in items
        ):
            raise ValueError("导入事件只接受非空 event、description，不能自带 id")
    return data
