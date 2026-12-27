"""记忆入口（Memory）协调一位居民的情节写入、历史检索、语义整理和联想。

核心问题
    Alice 怎样把 18 元收据接到 20 元预算承诺上，又避免重复消息或过期结果覆盖新进展？

模块作用
    认知层通过这个类访问记忆。先看下方的单轮路径，再按需要读后台整理和维护入口。
    本类控制版本、并发和提交时机，具体规则分别由同目录文件及基础层提供。


一、输入示例

    08:01 写入 m1 时对方的账号是 usr7，随后确认他是 Bob。此时 m1 版本为 2。
    08:05 记忆接收本轮文字，内部完成检索与写回。模型和编码器由外部提供。

    situation, appraisal = memory.integrate_observations(
        ["Bob 称买了点心，发来 18 元收据。"], now="08:05", people=["Bob"])

    以下结构用于解释内部的检索与写入，调用方无需构造。

    current_events = {"Bob": [{
        "event": "点心采购", "description": "Bob 称买了点心，发来 18 元收据。",
        "importance": 0.6, "source": ["b1"]
    }]}
    events_to_save = {"Bob": [{
        "id": "m1", "event": "点心采购", "importance": 0.6,
        "description": "Bob 称点心已买好，发来 18 元收据，预算为 20 元。"
    }]}
    expected_versions = {"m1": 2}


二、方法与处理流程

    初始化 · Memory(llm=llm, embed=embed)
        └── __init__() 建空库、检索器、联想器和锁。_embed() 使用注入函数或 _local_model()

    前台 · integrate_observations() 先查再写
        ├── _search_event_inputs() 查接续候选并补上重要性和版本
        │   └── 第一条线索的首个候选为 rows[0][0]，其中 id 为 m1，version 为 2
        ├── observations.py 组织历史匹配、接续与版本检查
        └── upsert_events(events_to_save, now="08:05", expected_versions=expected_versions)
            ├── episodes.validate_events() 检查格式与编号
            ├── episodes.prepare_event_updates() 拒绝过期写入，跳过重复记录
            └── retain() 准备新库和索引，成功后发布
            ↓
    前台 · cognition/cognition.py 再按可见编号调用 associate()
        ├── Associations.plan() 复用缓存或通过 recall() 查相关经历与认识
        └── AssociationPlan.resolve() 核对版本，读取最新内容，返回分组结果

    后台 · cognition/background.py 在到期时调用
        ├── prepare_consolidation() 固定当时的库、整理游标和变化记录
        └── consolidate() 分批提炼，准备向量和快照
            └── _publish_consolidation() 在发布前用 ConsolidationBatch.validate_commit() 复核版本

    单独维护与检查
        ├── aliases 和 merge_alias_history() 读写已确认的别名
        ├── reserve_event_ids()、reserve_semantic_ids() 预留编号，import_events() 导入无编号事件
        ├── read() 按编号读，filter_events_by_person() 按人查经历，impressions_for() 汇总人物档案
        ├── neighbors() 查直接关系，invalidate() 停用记录并处理失效证据
        ├── revision 和 changed_since() 查看全库版本与增量
        └── save() 保存完整记忆，restore() 向空库恢复


三、输出示例

    本例的 upsert_events() 返回
    {
        "m1": MemoryUnit(
            id="m1", type="episodic", title="点心采购",
            content="Bob 称点心已买好，发来 18 元收据，预算为 20 元。",
            entities=(Entity("person", "Bob"),), occurred_at="08:01",
            updated_at="08:05", importance=0.6
        )
    }

    库中仍只有一个 m1，版本升到 3。应用层用返回值确定本轮实际写入了哪些事件。
    08:06 用最新版本重复提交，返回 {}。继续带版本 2 提交，会抛出 ValueError。


四、关键设计说明

    整理期间又收到消息怎么办？
        模型生成期间允许前台继续读写。新增的 m2 留给后续整理。
        如果后台用来形成印象的 m1 已经被更正，该批旧结论会被拒绝，整理游标保持原位。

    该从哪里看完整数据？
        tests/memory/V0.2/result/02_candidates.json 是查询结果，03_write.json 是本例写入前后。
"""

from contextlib import nullcontext
from copy import copy
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from threading import Lock, RLock
from typing import Optional

from . import consolidation, episodes, observations, snapshots
from .evidence import remove_evidence
from .associations import Associations
from .selection import ModelSelector
from ...common.contracts import AppraisalInput, ObservedEvent, RecallRequest, SituationResult
from ...common.events import require_text
from ...llm import LLM
from ..infrastructure import MemorySearch, MemoryStore, MemoryUnit
from ..infrastructure.models import timestamp
from ..infrastructure.store import save_json, staged_json


@dataclass(frozen=True)
class ConsolidationBatch:
    """触发时的记忆视图，后台只读取这个时点以前的信息。"""
    store: MemoryStore
    cursor: int
    aliases: dict
    captured_at: datetime
    changes: tuple[MemoryUnit, ...]

    def validate_commit(self, current, cursor, cited):
        if any(not current.units[u.id].active for u in self.changes):
            raise ValueError("整理期间证据已失效，请重试")
        if any(current.versions[k] != self.store.versions[k] for k in cited):
            raise ValueError("整理期间引用的事件已更正，请重试")
        if cursor != self.cursor or current.counters["s"] != self.store.counters["s"] or any(
                u.type == "semantic" and current.versions[k] > self.store.revision
                for k, u in current.units.items()):
            raise ValueError("整理期间已有认知变更，请重试")


@lru_cache(maxsize=2)
def _local_model(offline=False):
    """同一进程的居民共用编码器，各自维护记忆和索引。"""
    from fastembed import TextEmbedding
    return TextEmbedding("BAAI/bge-small-zh-v1.5", threads=2, local_files_only=offline)


class Memory:
    def __init__(self, *, llm: Optional[LLM] = None,
                 snapshot_dir=None, embed=None, top_k=5, rerank=None,
                 min_similarity=0.6, min_keyword=0.0, consolidation_chars=24000,
                 association_mode="standard"):
        """snapshot_dir 是该居民自己的目录。整理周期由认知层根据模拟时间调度。"""
        self.llm = llm
        self._lock = RLock()
        self._cycle_lock = Lock()
        if type(top_k) is not int or top_k <= 0:
            raise ValueError("top_k 必须为正整数")
        self.top_k = top_k
        self.embed = embed
        self._store = MemoryStore()
        self._search = MemorySearch(self._embed, rerank, min_similarity=min_similarity,
                                    min_keyword=min_keyword)
        if type(consolidation_chars) is not int or consolidation_chars <= 0:
            raise ValueError("整理输入容量必须是正整数")
        self.consolidation_chars = consolidation_chars
        if association_mode not in ("standard", "plan_c"):
            raise ValueError("association_mode 应为 standard 或 plan_c")
        self.association_mode = association_mode
        selector = ModelSelector(llm, rerank) if association_mode == "plan_c" else None
        self._association_lock = Lock()
        self._associations = Associations(selector)
        self._aliases = {}
        self._cursor = 0
        self._semantic_revision = 0
        self.snapshot_dir = Path(snapshot_dir) if snapshot_dir is not None else None

    def _embed(self, texts):
        if self.embed is not None:
            return self.embed(texts)
        return _local_model(self.association_mode == "plan_c").embed(texts)

    @property
    def revision(self):
        with self._lock:
            return self._store.revision

    def changed_since(self, revision=0, *, memory_type=None):
        """返回当前全库版本和指定版本之后有变化的单元最新版，包含失效记录。"""
        with self._lock:
            store = self._store
            if memory_type not in (None, "episodic", "semantic"):
                raise ValueError("未知记忆类型")
            if type(revision) is not int or not 0 <= revision <= store.revision:
                raise ValueError("无效的记忆版本")
            return store.revision, [u for k, u in store.units.items()
                                    if store.versions[k] > revision and
                                    (not memory_type or u.type == memory_type)]

    def retain(self, units, *, links=()):
        """原子写入整批独立记忆及显式边。相同编号更新原记录，失效的情节会触发证据清理。"""
        with self._lock:
            units = list(units)
            staged = self._store.updated(units, links)
            removed = {u.id for u in units if u.type == "episodic" and not u.active}
            if removed:
                staged = staged.updated(remove_evidence(u, removed)
                                        for u in staged.units.values() if u.active and u.type == "semantic"
                                        and not removed.isdisjoint(u.evidence_ids))
            self._search.refresh(self._store, staged)
            self._store = staged
            return staged.revision

    def read(self, ids, *, include_inactive=False):
        """按编号顺序读取，默认跳过缺失和失效的记忆，适用于驻留缓存。"""
        with self._lock:
            if isinstance(ids, str):
                ids = [ids]
            return [u for key in ids if (u := self._store.units.get(key)) and
                    (include_inactive or u.active)]

    def invalidate(self, key):
        """将指定记录标为失效，保留原编号。若失效的是情节，同步处理它支持的认知。"""
        with self._lock:
            return self.retain([replace(self._store.units[key], active=False)])

    def neighbors(self, key):
        with self._lock:
            return self._search.graph_for(self._store).neighbors(key)

    def recall(self, query="", **filters):
        """见 MemorySearch.recall。检索返回按技术相关性排序的 SearchHit。"""
        with self._lock:
            return self._search.recall(self._store, query, **filters)

    def associate(self, request: RecallRequest, *, cache=None, trace=None):
        """按可见编号联想，传入缓存时跨轮复用筛选结果。

        例如 {"current_time": "08:05", "event_ids": ["m1"]} 返回 m1 对应的
        episodes 和 knowledge。m1 本身不作为回忆再出现。
        """
        # 同一居民按轮更新缓存。跨模型调用期间允许其他线程读写记忆。
        with self._association_lock:
            with self._lock:
                snapshot = self._store
                semantic_revision = self._semantic_revision
            plan = self._associations.plan(self.recall, snapshot, request, cache, semantic_revision, trace)
            with self._lock:
                groups = plan.resolve(self._store, trace)
                if cache is not None:
                    cache.clear()
                    cache.update(plan.pending)
                return groups

    def reserve_event_ids(self, count):
        with self._lock:
            return self._store.reserve("m", count)

    def reserve_semantic_ids(self, count):
        with self._lock:
            return self._store.reserve("s", count)

    @property
    def aliases(self):
        with self._lock:
            return self._aliases.copy()

    def merge_alias_history(self, aliases):
        """只合并观察模块明确确认的人物别名，不合并同名地点、组织等实体。"""
        moves = {a: n for a, n in aliases.items() if n and a != n and "self" not in (a, n)}
        if not moves:
            return
        with self._lock:
            if all(self._aliases.get(a) == n for a, n in moves.items()):
                return
            staged, combined = episodes.resolve_aliases(self._store, self._aliases, moves)
            self._search.refresh(self._store, staged)
            self._store = staged
            self._aliases = combined

    def filter_events_by_person(self, people):
        """按给定人物查有效情节。同一件事可以出现在多个参与人名下。"""
        if isinstance(people, str):
            people = [people]
        result = {}
        with self._lock:
            for person in people:
                episodes.check_person(person)
                for unit in self._store.units.values():
                    if unit.active and unit.type == "episodic" and person in (unit.persons or ["self"]):
                        result.setdefault(person, []).append(
                            dict(id=unit.id, event=unit.title, description=unit.content))
        return result

    def integrate_observations(self, items: list[str], *, now: str, people=None, trace=None
                               ) -> tuple[SituationResult, AppraisalInput]:
        """直接接收本轮自然语言。返回当前情景和本次实质进展，空轮不写库。

        people 可省略，只提供已知人物的候选标识。没有配置模型时保留独立事项，
        不自动覆盖相似历史。检索、编号、摘要与版本保护由记忆负责。
        """
        now = require_text(now)
        timestamp(now)
        inputs = observations.observation_inputs(items, people, self.aliases)
        return observations.integrate(self, self.llm, now, inputs, trace=trace)

    def search_events(self, current_events: dict[str, list[ObservedEvent]] | list[str], *, now=None, people=None):
        """按输入次序查找接续候选。兼容按人物组织的旧事件。"""
        if isinstance(current_events, list):
            queries = observations.observation_inputs(current_events, people, self.aliases)
        else:
            queries = [(person, item) for person, items in current_events.items() for item in items]
        return self._search_event_inputs(queries, now=now)

    def _search_event_inputs(self, queries, *, now):
        if not queries:
            return []
        with self._lock:
            rows = self._search.event_candidates(self._store, queries, self.top_k, now=now)
            for row in rows:
                for candidate in row:
                    key = candidate["id"]
                    candidate["importance"] = self._store.units[key].importance
                    candidate["version"] = self._store.versions[key]
            return rows

    def upsert_events(self, events_to_save, *, now=None, expected_versions=None):
        """整批写入最新版，返回实际改变的编号和记忆单元。

        例如 {"Bob": [{"id": "m1", "event": "采购", "description": "Bob 称已买好。"}]}
        覆盖原来的采购承诺并返回 {"m1": MemoryUnit(...)}。原样重放返回 {}。
        """
        updates = episodes.validate_events(events_to_save)
        with self._lock:
            batch = episodes.prepare_event_updates(self._store, updates, now, expected_versions)
            if batch:
                self.retain(batch)
            return {unit.id: unit for unit in batch}

    def import_events(self, path):
        """运行中导入 {"Bob": [{"event": "点心采购", "description": "Bob 答应采购。"}]}，统一分配新 ID。"""
        data = episodes.read_import_file(path)
        with self._lock:
            ids = iter(self.reserve_event_ids(sum(map(len, data.values()))))
            events_to_save = {person: [{"id": next(ids), **item} for item in items]
                              for person, items in data.items()}
            self.upsert_events(events_to_save)
            return events_to_save

    def snapshot(self):
        with self._lock:
            return snapshots.build_snapshot(self._store, self._cursor, datetime.now(timezone.utc), self._aliases)

    def save(self, path):
        """保存预留编号和整理进度。恢复时重建向量，倒排表在首次查询时重建。"""
        save_json(path, self.snapshot())

    def restore(self, path):
        """在新实例中恢复快照。旧版快照没有编号游标，按最大事件编号续写。"""
        store, cursor, aliases = (snapshots.parse_snapshot(path) if isinstance(path, dict)
                                  else snapshots.load_snapshot(path))
        with self._cycle_lock, self._lock:
            if self._store.units or any(self._store.counters.values()):
                raise ValueError("只能向空记忆库加载快照")
            self._search.refresh(self._store, store)
            self._aliases = aliases
            self._store, self._cursor = store, cursor

    def prepare_consolidation(self) -> ConsolidationBatch:
        """按本轮边界截取变化。单元不可变，只有预留编号会原地改变计数器。"""
        with self._lock:
            base = copy(self._store)
            base.counters = base.counters.copy()
            changes = tuple(u for u in base.units.values() if u.type == "episodic" and
                            u.active and base.versions[u.id] > self._cursor)
            return ConsolidationBatch(base, self._cursor, self._aliases.copy(),
                                      datetime.now(timezone.utc), changes)

    def consolidate(self, *, now=None, trace=None, batch=None):
        """整理指定快照，独立调用时取当前快照。失败不移动游标。

        若提炼 m1 时又新增 m2，提交后 m2 仍等下一次整理。
        若 m1 本身被更正，用旧版 m1 得出的结论不能提交。
        """
        if now is not None:
            timestamp(now)
        with self._cycle_lock:
            batch = batch or self.prepare_consolidation()
            base = batch.store
            working, cited = consolidation.consolidate_batches(
                self.llm, base, batch.changes, self.consolidation_chars, now, trace)
            new = [u for k, u in working.units.items()
                   if u.type == "semantic" and u != base.units.get(k)]
            vectors = self._search.prepare_vectors(base, new)
            snapshot = snapshots.build_consolidation_snapshot(working, batch)
            self._publish_consolidation(batch, cited, new, vectors, snapshot)
            if trace is not None:
                trace["written_ids"] = [u.id for u in new]
            return snapshot

    def _publish_consolidation(self, batch, cited, new, vectors, snapshot):
        staging = nullcontext()
        path = None
        if self.snapshot_dir is not None:
            path = self.snapshot_dir / batch.captured_at.strftime("%Y%m%dT%H%M%S_%fZ.json")
            staging = staged_json(path, snapshot)

        # 模型、编码和临时文件写入都在读写锁外。避开正在进行的候选筛选，原子发布。
        with staging as temp, self._association_lock, self._lock:
            current = self._store
            batch.validate_commit(current, self._cursor, cited)
            staged = current.updated(new)
            if temp is not None:
                temp.replace(path)
            if new:
                self._search.publish_vectors(new, vectors)
                self._semantic_revision = staged.revision
            self._store, self._cursor = staged, batch.store.revision

    def impressions_for(self, people=(), *, event_ids=()):
        """单独回放时按姓名或事件参与人查档。例如 m1 只登记 Bob 时，按 m1 查到的是 Bob 的档案。"""
        with self._lock:
            names = {people} if isinstance(people, str) else set(people)
            for unit in self.read(event_ids):
                if unit.type == "episodic":
                    names.update(unit.persons)
            return snapshots.profiles_for_people(self._store, {self._aliases.get(name, name) for name in names})
