"""记忆检索（MemorySearch）为每条新线索找前情，或为一次查询找相关回忆。

核心问题
    Bob 发来 18 元收据，Alice 怎样找回之前的预算承诺？如果只想回忆早上的采购，又该查什么？

模块作用
    Memory.search_events() 调用 event_candidates()，只查情节，按输入逐条返回候选。
    Memory.recall() 调用 recall()，默认同时查情节和语义记忆，返回一个带排名的列表。


一、输入示例

    库中只有下面的 m1。示例给两段都含“点心”的文字相同测试向量，复用 V0.2 的采购样本。

    m1 = MemoryUnit("m1", "episodic", "Bob 答应采购点心，预算 20 元。",
                    title="点心采购", entities=(Entity("person", "Bob"),),
                    occurred_at="08:01", updated_at="08:01", importance=0.7)
    empty = MemoryStore()
    store = empty.updated([m1])
    search = MemorySearch(embed=lambda texts: [[1.0, 0.0] for _ in texts])
    search.refresh(empty, store)
    queries = [("Bob", {"event": "点心采购", "description": "Bob 称买了点心，发来 18 元收据。",
                        "source": ["b1"], "importance": 0.6})]


二、方法与处理流程

    准备 · __init__() 设置阈值，refresh() 刷新变化记录
        ├── prepare_vectors() 只让 _encode() 编码新增或文本有变的有效单元，并归一化
        └── publish_vectors() 更新向量，清空旧索引和图，后续由 _index() 按需建索引

    路径一 · search.event_candidates(store, queries, top_k=5, now="08:05")
        ├── 只取当前已知的情节，_text_scores() 计算余弦相似度和 BM25 分
        ├── _eligible_events() 排除编号、方向、明确无关的冲突项
        ├── _rank_text() 排列向量和关键词结果，_rank_entities() 另排实体命中
        └── ranking.rank_event_candidates() 融合名次 → Memory.search_events() 补重要性和版本

    路径二 · search.recall(store, "点心采购", start="08:00", end="08:05")
        ├── _recall_scope() 限定编号、排除项、时间窗和调用方的筛选条件
        ├── _recall_text() 复用两路文本检索，graph_for().spread() 查关联项
        └── ranking.rank_recalled_units() 汇合可用通道，按需重排 → 返回命中列表


三、输出示例

    路径一返回二维列表。每条输入占一行，没有候选时该行是 []。

    [[{"id": "m1", "persons": ["Bob"], "event": "点心采购",
       "description": "Bob 答应采购点心，预算 20 元。",
       "similarity": 1.0, "bm25": 2.67357,
       "vector_rank": 1, "keyword_rank": 1, "entity_rank": 1}]]

    路径二返回一维列表。下列浮点数显示至五位小数。
    [SearchHit(unit=m1, ranks={"vector": 1, "keyword": 1, "temporal": 1},
               rrf_score=0.03770, similarity=1.0, bm25=2.67357)]


四、关键设计说明

    为什么第二条结果里没有 graph？
        这里只有一条记忆，没有查到其他相邻记录。ranks 只列实际命中的通道。
        时间窗也需要明确传入。标准联想中的“新近性”由 associations.py 另行计算。
"""

import math

import numpy as np

from ...common.text import keywords
from .graph import MemoryGraph
from .lexical import LexicalIndex, unrelated
from .models import Entity, episode_text, timestamp
from .ranking import (rank_event_candidates, rank_recalled_units, rank_text_matches,
                      reciprocal_rank_fusion, time_score, time_window)

__all__ = ["MemorySearch", "reciprocal_rank_fusion"]


class MemorySearch:
    def __init__(self, embed, rerank=None, *, min_similarity=0.6, min_keyword=0.0):
        for score in (min_similarity, min_keyword):
            if type(score) not in (int, float) or not math.isfinite(score) or score < 0:
                raise ValueError("检索阈值必须是有限的非负数")
        if min_similarity > 1:
            raise ValueError("最低余弦相似度不能超过 1")
        self.min_similarity = min_similarity
        self.min_keyword = min_keyword
        self.embed = embed
        self.rerank = rerank
        self._vectors = {}
        self._indexes = {}
        self._graph = None

    def _encode(self, texts):
        matrix = np.asarray(list(self.embed(texts)), dtype=np.float32)
        if matrix.ndim != 2 or len(matrix) != len(texts) or not np.isfinite(matrix).all():
            raise ValueError("每条记忆需要一个有效向量")
        norms = np.linalg.norm(matrix, axis=1, keepdims=True)
        if not np.isfinite(norms).all() or (norms == 0).any():
            raise ValueError("编码器返回了无效向量")
        if self._vectors and matrix.shape[1] != len(next(iter(self._vectors.values()))):
            raise ValueError("编码器向量维度发生变化")
        return matrix / norms

    def prepare_vectors(self, old, units):
        """批量编码新内容，不改动前台正在使用的索引。"""
        changed = [u for u in units if u.active and
                   (u.id not in old.units or not old.units[u.id].active or old.units[u.id].text != u.text)]
        if not changed:
            return {}
        return dict(zip((u.id for u in changed), self._encode([u.text for u in changed])))

    def publish_vectors(self, units, vectors):
        """仅替换本批向量，保留整理期间前台新写入的情节。调用方持有记忆锁。"""
        self._vectors.update(vectors)
        for unit in units:
            if not unit.active:
                self._vectors.pop(unit.id, None)
        self._indexes.clear()
        self._graph = None

    def refresh(self, old, new):
        """只编码发生文字变化的单元。先完成整批编码，失败时保留旧索引。"""
        if old is new:
            return
        units = new.units.values()
        self.publish_vectors(units, self.prepare_vectors(old, units))

    def graph_for(self, store):
        """图和文本检索共用归一化向量，记录变化时一起失效。"""
        if self._graph is None:
            ids, _, matrix = self._index(store, None)
            self._graph = MemoryGraph(store.units, store.links.values(), (ids, matrix))
        return self._graph

    def _index(self, store, memory_type):
        if memory_type not in (None, "episodic", "semantic"):
            raise ValueError("未知检索类型")
        if memory_type not in self._indexes:
            ids = [u.id for u in store.units.values() if u.active and
                   (memory_type is None or u.type == memory_type)]
            lexical = LexicalIndex(store.units[k] for k in ids)
            matrix = np.stack([self._vectors[k] for k in ids]) if ids else None
            self._indexes[memory_type] = ids, lexical, matrix
        return self._indexes[memory_type]

    def _text_scores(self, store, texts, memory_type, *, topics=None):
        ids, index, matrix = self._index(store, memory_type)
        if not texts or not ids:
            return
        similarities = np.clip(self._encode(texts) @ matrix.T, -1.0, 1.0)
        if topics is None:
            topics = (index.context(t)[0] for t in texts)
        for text, row, topic in zip(texts, similarities, topics):
            yield ids, row, index.scores(text, topic)

    def _rank_text(self, store, ids, sims, lexical, allowed, top_k, entities=()):
        return rank_text_matches(store, ids, sims, lexical, allowed, top_k, entities,
                                 min_similarity=self.min_similarity, min_keyword=self.min_keyword)

    @staticmethod
    def _eligible_events(index, store, allowed, text, description):
        eligible = index.event_pool(text, allowed)
        if len(keywords(description)) == 1:
            eligible = index.restrict(description, eligible)
        return {k for k in eligible if not unrelated(text, store.units[k].text)}

    @staticmethod
    def _rank_entities(store, eligible, person, item, mentioned, top_k):
        if person == "self" and not item.get("persons"):
            return []
        cues = {e for e in mentioned if e.key not in ("self", "未知联系人")}
        if not cues:
            return []
        shared = {k: cues.intersection(store.units[k].entities) for k in eligible}
        return sorted(
            (k for k in shared if shared[k]),
            key=lambda k: (Entity("person", person) in shared[k], len(shared[k]), store.versions[k]),
            reverse=True,
        )[:top_k]

    def event_candidates(self, store, queries, top_k, *, now=None):
        """语义、关键词、实体分别选出候选，再按 RRF 去重。应用层判断是否接续。"""
        texts = [episode_text(item["event"], item["description"]) for _, item in queries]
        ids, index, _ = self._index(store, "episodic")
        if not ids:
            return [[] for _ in texts]
        allowed = set(ids)
        if now is not None:
            # 先排除尚未获知的版本，避免它们挤掉真正可以接续的前情。
            cutoff = timestamp(now)
            allowed = {key for key in ids if store.units[key].known_at(cutoff)}
            if not allowed:
                return [[] for _ in texts]
        positions = {k: i for i, k in enumerate(ids)}
        results = []
        contexts = []
        for (person, item), text in zip(queries, texts):
            names = [person, *item.get("persons", [])]
            people = [Entity("person", p) for p in names if p not in ("self", "未知联系人")]
            contexts.append(index.context(text, people))
        rows = self._text_scores(store, texts, "episodic", topics=[topic for topic, _ in contexts])
        for (person, item), text, (_, mentioned), (_, sims, lexical) in zip(queries, texts, contexts, rows):
            eligible = self._eligible_events(index, store, allowed, text, item["description"])
            arms, _, _ = self._rank_text(store, ids, sims, lexical, eligible, top_k)
            arms["entity"] = self._rank_entities(store, eligible, person, item, mentioned, top_k)
            results.append(rank_event_candidates(store, arms, positions, sims, lexical, top_k))
        return results

    @staticmethod
    def _recall_scope(store, ids, index, query, match_identifiers, exclude_ids, window, candidate_filter):
        allowed = set(ids).difference(exclude_ids)
        times = {}
        if query and match_identifiers:
            allowed = index.restrict(query, allowed)
        if window:
            times = {k: score for k in ids if k in allowed and
                     (score := time_score(store.units[k], window)) is not None}
            allowed = set(times)
        if candidate_filter is not None:
            allowed = {k for k in allowed if candidate_filter(store.units[k])}
        return allowed, times

    def _recall_text(self, store, query, memory_type, entities, allowed, top_k):
        _, index, _ = self._index(store, memory_type)
        topic, mentioned = index.context(query, entities)
        ids, sims, lexical = next(self._text_scores(store, [query], memory_type, topics=[topic]))
        arms, relevance, scores = self._rank_text(store, ids, sims, lexical, allowed, top_k, mentioned)
        return arms, relevance, scores, mentioned

    def recall(self, store, query="", *, memory_type=None, entities=(), seed_ids=(),
               exclude_ids=(), start=None, end=None, top_k=20, limit=8, hops=2,
               match_identifiers=True, candidate_filter=None, apply_rerank=True,
               include_evidence=False):
        """四路共享候选范围。显式模拟时间窗口约束全部结果，不从现实时间推测。"""
        if any(type(n) is not int or n <= 0 for n in (top_k, limit)) or type(hops) is not int or hops < 0:
            raise ValueError("候选数和返回数应为正整数，跳数应为非负整数")
        window = time_window(start, end)
        if isinstance(exclude_ids, str) or isinstance(seed_ids, str):
            raise ValueError("seed_ids 和 exclude_ids 请传入编号列表")
        ids, index, _ = self._index(store, memory_type)
        query = query.strip()
        entities = tuple(entities)
        allowed, times = self._recall_scope(store, ids, index, query, match_identifiers,
                                            exclude_ids, window, candidate_filter)
        if not allowed:
            return []

        arms, relevance, scores = {}, None, {}
        seed_ids = tuple(seed_ids)
        seeds = {k: 1.0 for k in seed_ids if k in store.units and store.units[k].active}
        if query:
            arms, relevance, scores, mentioned = self._recall_text(
                store, query, memory_type, entities, allowed, top_k)
            if hops:
                entities = mentioned
            if not seed_ids:
                seeds = {k: relevance[k] for k in arms["vector"][:3]}

        related = self.graph_for(store).spread(seeds, allowed, hops, relevance=relevance, entities=entities,
                                               include_evidence=include_evidence)
        arms["graph"] = sorted(related, key=related.get, reverse=True)[:top_k]
        if window:
            if query or entities or seed_ids:
                matched = set().union(*arms.values())
                times = {k: v for k, v in times.items() if k in matched}
            arms["temporal"] = sorted(times, key=times.get, reverse=True)[:top_k]
        return rank_recalled_units(store, arms, related, relevance, scores, query, limit,
                                   self.rerank if apply_rerank else None)
