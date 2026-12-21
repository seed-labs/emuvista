"""关系检索（MemoryGraph）从已知记忆出发，沿关系找到其他记录。

核心问题
    Alice 想起点心采购，为什么还会想起前台要核对的清单？

模块作用
    MemorySearch.graph_for() 用有效记忆、显式关系和可选向量构建图。
    neighbors() 解释两条记忆怎么联系，spread() 算出邻居的关联强度供检索排序。


一、输入示例

    为了单独看清一条因果边，这里只传两条记录，不提供时间、向量和人物。

    units = {
        "m1": MemoryUnit("m1", "episodic", "Bob 答应买点心。", title="点心采购"),
        "m2": MemoryUnit("m2", "episodic", "前台要核对点心采购数量。", title="采购清单"),
    }
    links = [Link("m1", "m2", "causal")]
    graph = MemoryGraph(units, links)
    seeds = {"m1": 1.0}
    allowed = {"m1", "m2"}


二、方法与处理流程

    MemoryGraph.__init__() 登记时间、实体和向量位置
        └── _add_link() 登记由 evidence_ids 生成的证据边和外部传入的显式边

    查看直接关系 · graph.neighbors("m1")
        ├── _shared_entities() 用 members() 查共同人物、地点等实体
        └── _neighbor_links() 合并已登记的边、共享实体边和 _nearby_units() 找到的时间和语义线索

    计算关联强度 · graph.spread(seeds, allowed, hops=1)
        ├── _connections() 只保留允许访问的邻居，归并每对记录的关系
        │   └── _entity_weight() 按共同实体的种类数计算实体权重
        ├── _connection_strength() 用 _combine() 合并不同关系的强度
        └── 起点强度 × 每跳衰减 × 关系强度，本例为 1.0 × 0.8 × 1.0
            ↓
    返回 {目标编号: 关联强度} → MemorySearch.recall() 形成图检索排名


三、输出示例

    graph.neighbors("m1") → (Link("m1", "m2", "causal", 1.0),)
    graph.spread(seeds, allowed, hops=1) → {"m2": 0.8}


四、关键设计说明

    谁认定因果？
        本例由调用方明确给出。图可以推导时间临近、向量相似、实体关联和证据关系。
        已登记的显式边可从两端查询。从 m2 想起 m1 不代表因果方向反转。
    为什么其他查询可能得到不同分数？
        有查询相关度时还会按相关度衰减，证据边和因果边有保底强度。默认最多传播两跳。
"""

from collections import defaultdict
from heapq import nlargest
from math import exp, prod

from .models import Link, timestamp


WEIGHTS = {"temporal": 0.2, "semantic": 0.8, "entity": 0.4, "causal": 1.0, "evidence": 1.0}
DECAY = 0.8
MIN_ACTIVATION = 0.3
STRONG_RELEVANCE_FLOOR = 0.5


def _combine(weights):
    return 1.0 - prod(1.0 - w for w in weights)


def _entity_weight(kinds):
    return 1.0 - (1.0 - WEIGHTS["entity"]) ** len(kinds)


class MemoryGraph:
    def __init__(self, units, links, vector_index=None, *, threshold=0.85, window_seconds=3600):
        self.threshold = threshold
        self.window_seconds = window_seconds
        self._times = {}
        self._vectors = vector_index
        self._positions = {k: i for i, k in enumerate(vector_index[0])} if vector_index else {}
        self._entities = defaultdict(dict)
        self._edges = defaultdict(list)
        self._units = units
        for unit in units.values():
            if not unit.active:
                continue
            if unit.occurred_at:
                self._times[unit.id] = timestamp(unit.occurred_at)
            for entity in unit.entities:
                if entity.kind == "person" and entity.key in ("self", "未知联系人"):
                    continue
                self._entities[entity][unit.id] = None
            for ref in unit.evidence_ids:
                self._add_link(Link(unit.id, ref, "evidence"))
        for link in links:
            self._add_link(link)

    def _add_link(self, link):
        if self._units[link.source].active and self._units[link.target].active:
            self._edges[link.source].append(link)
            self._edges[link.target].append(link)

    def members(self, entity):
        return tuple(self._entities.get(entity, ()))

    def _shared_entities(self, entities, origin=None):
        # 相同类型的线索只计一次，避免多名共同参与者淹没其他关系。
        shared = defaultdict(set)
        for entity in entities:
            for target in self.members(entity):
                if target != origin:
                    shared[target].add(entity.kind)
        return shared

    def neighbors(self, key):
        """返回这个编号的直接关系，包括按需推导的邻居。同一对记忆只列一条实体边。"""
        unit = self._units.get(key)
        if unit is None or not unit.active:
            return ()
        return tuple(self._neighbor_links(key, self._shared_entities(unit.entities, key)))

    def _neighbor_links(self, key, shared):
        edges = list(self._edges.get(key, ()))
        edges.extend(Link(key, target, "entity") for target in shared)
        # 只在查询时计算时间接近和语义相似的邻居，避免为库中每一对记忆预先建边。
        explicit = {(e.target if e.source == key else e.source, e.kind) for e in edges}
        for kind, scores in self._nearby_units(key):
            for target, weight in nlargest(8, scores, key=lambda pair: pair[1]):
                if (target, kind) not in explicit:
                    edges.append(Link(key, target, kind, weight))
        return edges

    def _nearby_units(self, key):
        if key in self._times:
            when = self._times[key]
            gaps = ((k, abs((stamp - when).total_seconds())) for k, stamp in self._times.items() if k != key)
            yield "temporal", ((k, exp(-gap / self.window_seconds)) for k, gap in gaps
                               if gap <= self.window_seconds)
        if key in self._positions:
            ids, matrix = self._vectors
            sims = matrix @ matrix[self._positions[key]]
            yield "semantic", ((k, min(1.0, float(s))) for k, s in zip(ids, sims)
                               if k != key and s >= self.threshold)

    def _connections(self, key, allowed):
        """合并同一对记忆之间的不同线索。重复边和反向边只保留最强值。"""
        unit = self._units.get(key)
        if unit is None or not unit.active:
            return
        shared = self._shared_entities(unit.entities, key)
        grouped = defaultdict(dict)
        for edge in self._neighbor_links(key, shared):
            other = edge.target if key == edge.source else edge.source
            if other not in allowed:
                continue
            weights = grouped[other]
            value = WEIGHTS[edge.kind] * edge.weight
            weights[edge.kind] = max(weights.get(edge.kind, 0.0), value)
        for other, weights in grouped.items():
            if other in shared:
                weights["entity"] = _entity_weight(shared[other])
            yield other, weights

    @staticmethod
    def _connection_strength(weights, relevance, other):
        strength = _combine(weights.values())
        if relevance is None:
            return strength
        strong = _combine(weights.get(kind, 0.0) for kind in ("evidence", "causal"))
        return max(strength * relevance.get(other, 0.0), strong * STRONG_RELEVANCE_FLOOR)

    def spread(self, seeds, allowed, hops=2, *, relevance=None, entities=(), include_evidence=False):
        """有查询时逐跳按当前情境衰减。无查询时允许从指定记忆或实体浏览关系。"""
        frontier = dict(nlargest(32, seeds.items(), key=lambda pair: pair[1]))
        best = dict(seeds)
        minimum = MIN_ACTIVATION if relevance is not None else 0.0
        for depth in range(hops):
            if not frontier:
                break
            following = {}
            for key, activation in frontier.items():
                for other, weights in self._connections(key, allowed):
                    if other in seeds:
                        continue
                    strength = self._connection_strength(weights, relevance, other)
                    value = activation * DECAY * strength
                    # 直接证据可交给后续模型判断，保留真实激活值，不给弱边额外传播机会。
                    if include_evidence and depth == 0 and "evidence" in weights and 0 < value < minimum:
                        best[other] = max(value, best.get(other, 0))
                    if value >= minimum and value > best.get(other, 0):
                        best[other] = following[other] = value
            frontier = dict(nlargest(32, following.items(), key=lambda pair: pair[1]))

        related = {k: v for k, v in best.items() if k not in seeds}
        # 当前事件中明确指定的实体也须通过相关性判断。纯实体查询直接返回成员。
        for key, kinds in self._shared_entities(entities).items():
            if key not in allowed:
                continue
            value = 1.0 if relevance is None else DECAY * _entity_weight(kinds) * relevance.get(key, 0.0)
            if value >= minimum:
                related[key] = max(value, related.get(key, 0.0))
        return related
