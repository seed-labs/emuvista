"""记忆联想（Associations）为当前可见的每件事挑选能补充理解的记忆。

核心问题
    收据已经出现在 Alice 眼前，除了这件事本身，她还能想起什么？下一轮需要重查吗？

模块作用
    认知层把可见的情节编号交给 Memory.associate()。这里先筛选编号，随后核对版本并装入实际记录。
    认知层保存跨轮缓存，prompt.py 使用返回的分组。


一、输入示例

    08:31，m1 是点心采购，版本 3。08:30 刚发布 s1「Bob 采购点心时挺留意预算。」，
    语义整理版本为 4。s1 是 evidence.py 示例中的 MemoryUnit。

    request = {"current_time": "08:31", "event_ids": ["m1"]}
    cache = {}
    trace = {}


二、方法与处理流程

    在创建 Memory 时，Associations.__init__() 接收可选筛选器。

    groups = memory.associate(request, cache=cache, trace=trace)
        ├── plan() 只取有效且此时可见的情节，比较事件版本和语义整理版本
        │   ├── 两个版本都相同 → 复用上轮选中的编号
        │   └── 首次或版本变化 → _select_for_event() 调用 recall()，排除所有可见事件
        │       ├── _is_relevant_to_event() 过滤未来版本、依据已全变更的旧事实和无关人物印象
        │       ├── plan_c 模式另由 ModelSelector.choose() 挑选候选
        │       └── _rank_candidates() 用 _relevance()、重要性和 _recency() 综合排序
        │           └── 每个触发事件最多保留两条情节和两条语义记忆
        ├── AssociationPlan.resolve() 核对版本，取最新有效内容，按事件轮流分配全轮八个名额
        └── 更新调用方的 cache，写入新版本和选中的编号
        ↓
    返回 groups → 认知层生成决策参考


三、输出示例

    groups = {"m1": {"event": "点心采购", "episodes": [], "knowledge": [s1]}}
    cache = {"m1": ((3, 4), ("s1",))}
    trace["m1"]["selected"] == ["s1"]

    m1 已经可见，因此 episodes 为空。再次使用同一缓存且版本未变时，
    trace["m1"]["cached"] 为 True。交给提示词的是最新的记忆对象，缓存里保存版本和编号。


四、关键设计说明

    为什么 s1 入选？
        默认先过滤相关性低于 0.4 的项。剩余项按 0.7 × 相关性 + 0.2 × 重要性 + 0.1 × 新近性排序。
        本例固定向量使相关性为 1，重要性缺省取 0.5，刚形成的印象新近性接近 1，总分约 0.9。
        新近性按七天半衰期计算。缓存命中时不因时间单独重排，仍会检查有效性和可见性。
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from itertools import zip_longest
from math import exp, log

from ..infrastructure.lexical import unrelated
from ..infrastructure.models import timestamp


PER_KIND = 2
TOTAL = 8
WEEK = 7 * 86400


def _recency(unit, now):
    stamp = unit.updated_at or unit.occurred_at
    if not stamp:
        return .5
    age = (now - timestamp(stamp)).total_seconds()
    return 0 if age < 0 else exp(-log(2) * age / WEEK)


def _relevance(hit, position):
    # BM25 无固定上限，先饱和化。RRF 或外部重排器的次序贡献小部分权重。
    lexical = hit.bm25 / (hit.bm25 + 1.5) if hit.bm25 else 0
    raw = max(hit.similarity or 0, lexical, min(1, (hit.graph_score or 0) * 1.5))
    return .85 * raw + .15 / position


def _is_relevant_to_event(store, event, unit, now):
    if not unit.known_at(now):
        return False
    # 海报已印好时，如果“尚未付印”的全部依据都已改版，就不再展示该旧事实。
    # 只影响联想，不删除历史；有独立依据的事实和人物印象仍可被选中。
    if unit.id not in store.versions:
        return False
    if unit.category == "facts" and unit.evidence_ids and all(
        store.versions[key] > store.versions[unit.id] for key in unit.evidence_ids
    ):
        return False
    if unit.category == "impressions" and not set(event.persons).intersection(unit.persons):
        return False
    return not unrelated(event.text, unit.text)


def _rank_candidates(candidates, now, debug, *, apply_threshold):
    ranked = []
    for rank, hit in candidates:
        unit = hit.unit
        relevance = _relevance(hit, rank)
        if apply_threshold and relevance < .4:
            continue
        importance = .5 if unit.importance is None else unit.importance
        recency = _recency(unit, now)
        score = .7 * relevance + .2 * importance + .1 * recency
        ranked.append((score, unit))
        if debug is not None:
            debug[unit.id] = dict(relevance=relevance, importance=importance,
                                  recency=recency, score=score, ranks=hit.ranks)
    counts = defaultdict(int)
    selected = []
    for _, unit in sorted(ranked, key=lambda pair: pair[0], reverse=True):
        if counts[unit.type] < PER_KIND:
            selected.append(unit.id)
            counts[unit.type] += 1
    return tuple(selected)


@dataclass
class AssociationPlan:
    now: datetime
    visible: set[str]
    events: dict
    pending: dict
    versions: dict

    def resolve(self, store, trace):
        """用最新库核对本轮筛选结果。共享回忆只占一个名额，但保留所有触发事件。"""
        if any(store.versions.get(k) != v for k, v in self.versions.items()):
            raise ValueError("联想筛选期间事件或候选已更正，请重试")
        groups = {k: {"event": event.title, "episodes": [], "knowledge": []}
                  for k, event in self.events.items()}
        requested = dict.fromkeys(k for _, ids in self.pending.values() for k in ids if k not in self.visible)
        latest = {k: u for k in requested if (u := store.units.get(k)) and u.active}
        valid = {key: [k for k in ids if k in latest and _is_relevant_to_event(store, self.events[key], latest[k], self.now)]
                 for key, (_, ids) in self.pending.items()}
        selected = set()
        for row in zip_longest(*valid.values()):
            for target in row:
                if target and len(selected) < TOTAL:
                    selected.add(target)
        for key, ids in valid.items():
            for target in ids:
                if target not in selected:
                    continue
                unit = latest[target]
                section = "episodes" if unit.type == "episodic" else "knowledge"
                groups[key][section].append(unit)
                if trace is not None:
                    trace[key]["selected"].append(target)
        return groups


class Associations:
    def __init__(self, selector=None):
        self._selector = selector

    def _select_for_event(self, recall, store, event, visible, now, debug, selection_trace):
        selector = self._selector
        hits = recall(
            event.text, entities=event.entities, exclude_ids=visible, match_identifiers=False,
            top_k=32, limit=selector.pool if selector else 32, apply_rerank=selector is None,
            include_evidence=selector is not None,
            candidate_filter=lambda unit: _is_relevant_to_event(store, event, unit, now),
        )
        # 只重排一次。选择器已按语义筛过时，无须再按默认相关度截断。
        candidates = selector.choose(event, hits, selection_trace) if selector else enumerate(hits, 1)
        return _rank_candidates(candidates, now, debug, apply_threshold=selector is None)

    def plan(self, recall, store, request, cache, semantic_revision, trace):
        """先选编号并记录所依据的版本。由调用方在锁内通过 resolve() 装入实际内容。"""
        previous = cache if cache is not None else {}
        now = timestamp(request["current_time"])
        visible = dict.fromkeys(request["event_ids"])
        events = {k: u for k in visible if (u := store.units.get(k)) and u.active
                  and u.type == "episodic" and u.known_at(now)}
        pending = {}
        for key, event in events.items():
            # 后台提炼出新认知后，驻留事件即使没改过也要重新筛选一次。
            version = (store.versions[key], semantic_revision)
            prior = previous.get(key)
            reuse = prior is not None and prior[0] == version
            debug = {} if trace is not None else None
            selection = {} if trace is not None and self._selector and not reuse else None
            ids = prior[1] if reuse else self._select_for_event(
                recall, store, event, visible, now, debug, selection)
            pending[key] = (version, ids)
            if trace is not None:
                trace[key] = {"cached": reuse, "candidates": debug, "selected": []}
                if selection is not None:
                    trace[key]["selection"] = selection

        # 只有本轮新筛选的编号需要核对版本。驻留缓存继续读取最新内容。
        checked = set(events)
        for key, (version, ids) in pending.items():
            if key not in previous or previous[key][0] != version:
                checked.update(ids)
        versions = {key: store.versions.get(key) for key in checked}
        return AssociationPlan(now, set(visible), events, pending, versions)
