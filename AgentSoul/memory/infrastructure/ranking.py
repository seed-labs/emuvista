"""排名融合（Ranking）让不同检索通道的名次可以一起比较。

核心问题
    相似度和关键词得分不在一个尺度上，Alice 应先看哪条候选？

模块作用
    search.py 交来各路排名。这里用倒数排名融合（RRF）合并名次。
    接续查询输出候选字典，通用检索输出 SearchHit，保留该项在哪些通道命中。


一、输入示例

    只看接续查询的融合步骤。向量和关键词都查到 m1、m2，只有 m1 命中人物实体。
    列表顺序就是每个通道给出的先后次序。

    arms = {"vector": ["m2", "m1"], "keyword": ["m1", "m2"], "entity": ["m1"]}
    weights = {"vector": 1.0, "keyword": 1.0, "entity": 0.5}
    k = 60


二、方法与处理流程

    准备各路名次
        ├── rank_text_matches() 按阈值筛选文本命中，内部 ranked() 取前列
        │   └── 有实体提示时，order() 用共有实体类型数打破同分
        └── 指定时间窗时，time_window() 校验区间，time_score() 比较相交记录的时间距离
        ↓
    reciprocal_rank_fusion(arms, k=60, weights=weights)
        ├── 每路从第 1 名计起，同一编号在同一路只计首次
        └── 各路贡献为 权重 / (k + 名次)，未命中贡献为 0
        ↓
    两种调用方各自处理融合结果
        ├── rank_event_candidates() 按融合分再按关键词分排序，返回事件字典列表
        └── rank_recalled_units() 可用 cross_scores() 核对重排器分数，再返回 SearchHit 列表


三、输出示例

    融合函数返回字典，每个值是一对“总分、各路名次”。分数保留为算式。

    {
        "m2": (1/61 + 1/62,          {"vector": 1, "keyword": 2}),
        "m1": (1/62 + 1/61 + 0.5/61, {"vector": 2, "keyword": 1, "entity": 1})
    }

    调用方排序后 m1 在前，两条记录的文本贡献相同，m1 多一次实体命中。


四、关键设计说明

    为什么不能把融合分当作概率？
        分数取决于通道权重和名次。接续采用向量、关键词、实体，权重为 1、1、0.5。
        通用检索采用向量、关键词、图和可选时间，权重为 1、1、0.5、0.3。
"""

from dataclasses import dataclass

import numpy as np

from .models import MemoryUnit, timestamp


ARM_WEIGHTS = {"vector": 1.0, "keyword": 1.0, "graph": 0.5, "temporal": 0.3}
EVENT_WEIGHTS = {"vector": 1.0, "keyword": 1.0, "entity": 0.5}


def reciprocal_rank_fusion(arms, k=60, *, weights=None):
    """单路排名从 1 开始。未指定权重时沿用标准 RRF。"""
    weights = {} if weights is None else weights
    ranks = {}
    for arm, keys in arms.items():
        for rank, key in enumerate(keys, 1):
            ranks.setdefault(key, {}).setdefault(arm, rank)
    return {key: (sum(weights.get(a, 1.0) / (k + n) for a, n in row.items()), row) for key, row in ranks.items()}


@dataclass(frozen=True)
class SearchHit:
    """一条通用检索命中。ranks 保存每路名次，未参与的通道对应分数为 None。"""
    unit: MemoryUnit
    ranks: dict[str, int]
    rrf_score: float
    rerank_score: float | None = None
    graph_score: float | None = None
    similarity: float | None = None
    bm25: float | None = None


def cross_scores(rerank, query, texts):
    """重排器按输入顺序逐条评分，原始分值不要求在 0 到 1 之间。"""
    scores = [float(s) for s in rerank(query, texts)]
    if len(scores) != len(texts) or not np.isfinite(scores).all():
        raise ValueError("重排器应为每条候选返回一个有限分数")
    return scores


def time_window(start, end):
    if start is None and end is None:
        return None
    left, right = timestamp(start), timestamp(end)
    if right < left:
        raise ValueError("时间窗口的结束不能早于开始")
    return left, right


def time_score(unit, window):
    if unit.occurred_at is None:
        return None
    start, end = window
    first = timestamp(unit.occurred_at)
    last = timestamp(unit.updated_at) if unit.updated_at else first
    if first > end or last < start:
        return None
    # 先判断闭区间相交，再按区间中点距离排序。单时刻查询仍可命中。
    return -abs((first - start).total_seconds() + (last - end).total_seconds())


def rank_text_matches(store, ids, sims, lexical, allowed, top_k, entities, *, min_similarity, min_keyword):
    # 人物、地点只在分数相同时决定先后，不能使低分记忆越过门槛。
    cues = set(entities)

    def ranked(scores, minimum):
        keys = [k for k in scores if scores[k] >= minimum]
        if not cues:
            return sorted(keys, key=scores.get, reverse=True)[:top_k]

        def order(key):
            shared = cues.intersection(store.units[key].entities)
            return scores[key], len({e.kind for e in shared})

        return sorted(keys, key=order, reverse=True)[:top_k]

    relevance = {k: float(s) for k, s in zip(ids, sims) if k in allowed and s > 0}
    scores = {k: float(s) for k, s in zip(ids, lexical) if k in allowed and s > 0}
    arms = {"vector": ranked(relevance, min_similarity),
            "keyword": ranked(scores, min_keyword)}
    return arms, relevance, scores


def rank_event_candidates(store, arms, positions, sims, lexical, top_k):
    fused = reciprocal_rank_fusion(arms, weights=EVENT_WEIGHTS)
    candidates = []
    # 融合分相同时保留文字依据更强的事件。
    ordered = sorted(fused, key=lambda k: (fused[k][0], lexical[positions[k]]), reverse=True)
    for key in ordered[:top_k]:
        i = positions[key]
        candidate = dict(store.units[key].as_event(), similarity=round(float(sims[i]), 5),
                         bm25=round(float(lexical[i]), 5))
        candidate.update({arm + "_rank": n for arm, n in fused[key][1].items()})
        candidates.append(candidate)
    return candidates


def rank_recalled_units(store, arms, related, relevance, scores, query, limit, rerank):
    fused = reciprocal_rank_fusion(arms, weights=ARM_WEIGHTS)
    ordered = sorted(fused, key=lambda k: fused[k][0], reverse=True)
    reranked = {}
    if ordered and query and rerank is not None:
        rerank_scores = cross_scores(rerank, query, [store.units[k].text for k in ordered])
        reranked = dict(zip(ordered, rerank_scores))
        ordered.sort(key=reranked.get, reverse=True)
    hits = []
    for key in ordered[:limit]:
        score, ranks = fused[key]
        hits.append(SearchHit(store.units[key], ranks, score, reranked.get(key),
                              related[key] if "graph" in ranks else None,
                              relevance[key] if "vector" in ranks else None,
                              scores[key] if "keyword" in ranks else None))
    return hits
