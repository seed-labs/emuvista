"""关键词检索（LexicalIndex）按字词评分，并识别编号或借贷方向冲突。

核心问题
    收到“订单 A101 已送达”后，之前没写订单号的采购记录还要不要保留？

模块作用
    MemorySearch._index() 按单元顺序建立索引。随后，按编号搜索和寻找前情会使用不同的筛选条件。
    scores() 给每条记录一个关键词得分，search.py 再结合可见范围和其他检索通道。


一、输入示例

    这里用三条不同记录说明筛选边界。

    units = [
        MemoryUnit("m1", "episodic", "订单 A101", title="采购"),
        MemoryUnit("m2", "episodic", "订单 A102", title="采购"),
        MemoryUnit("m3", "episodic", "点心采购，暂未拿到单号", title="采购"),
    ]
    index = LexicalIndex(units)
    text = "订单 A101 已送达"
    allowed = {"m1", "m2", "m3"}


二、方法与处理流程

    LexicalIndex.__init__() 建立 BM25Plus 关键词索引
        └── _index_terms() 分词并登记带类型的编号、已知实体和明确的借贷方向

    按目的筛选，下面两条路径可分别调用
        ├── restrict(text, allowed) 查指定编号，保留匹配项
        └── event_pool(text, allowed) 找可能的前情，先排除方向或同类编号冲突的项
            ↓
    search.py 还可以调用 unrelated()，由内部 denies() 检查明确的“与某事无关”表述

    计算文字分数
        ├── topic, matched = index.context(text) 分离已登记的实体与主题
        └── index.scores(text, topic) 按初始 units 的顺序返回分数


三、输出示例

    index.restrict(text, allowed) → {"m1"}
    index.event_pool(text, allowed) → {"m1", "m3"}
    index.context(text) → ("订单 a101 已送达", [])
    index.scores(text, topic).round(3).tolist() → [2.536, 0.845, 0.0]


四、关键设计说明

    为什么 m2 有分却被排除？
        它也写了“订单”，但编号不同。文字分数和能否入选由两套规则分别处理。
        m3 没有编号冲突，所以保留候选资格。它还需要在某一路检索中命中才能入选。
"""

from collections import Counter
import re

import numpy as np
from rank_bm25 import BM25Plus

from ...common.text import ID_KINDS, identifiers, keywords, loan_role, normalize, _CODE, _NUMBER


_CONTEXT = ("person", "location", "place", "organization")
_NOISE = frozenset("的 了 是 和 与 在 我 他 她 这 那 个 吗 呢 元 块 什么 这个 那个 这次 之前 现在 已经 "
                   "我的 他的 她的 我们 他们 多少 时候 怎么 可以 一个 今天 明天 昨天 一起 向我 告诉 通知 "
                   "a an the is of to and for in on at".split())


# 仅识别明确排除的关系，保留“没有付款”“尚未交付”等真正的事件进展。
_DISCLAIM = re.compile(r"(?:与|跟|和)([^，。！？；,\n]{2,28}?)(?:无关|毫无关系|没有关系|不相干)")


def unrelated(left, right):
    """若主题只在明确排除的短语中出现，则不能据此接续或联想。"""
    def denies(text, other):
        for match in _DISCLAIM.finditer(text):
            topic = match.group(1)
            words = set(keywords(topic))
            if topic in other or len(words.intersection(keywords(other))) >= 2:
                return True
        return False

    if not (_DISCLAIM.search(left) or _DISCLAIM.search(right)):
        return False
    # 查询同一编号时，排除关系本身也可能是该事件的重要进展。
    a = set().union(*identifiers(left).values())
    b = set().union(*identifiers(right).values())
    return a.isdisjoint(b) and (denies(left, right) or denies(right, left))


class LexicalIndex:
    def __init__(self, units):
        self.names = {}
        self.keys = {}
        self.references = {}  # 只登记明确标注的订单、流水等，房间号等裸码仍可参与关键词排序。
        self.kinds_by_value = {}
        self.loan_roles = {"lender": set(), "borrower": set()}
        corpus = [self._index_terms(unit) for unit in units]
        self.bm25 = BM25Plus(corpus, delta=0) if any(corpus) else None
        self.count = len(corpus)
        # 小库缺少稳定的频率统计。在较大的库里，模板词不应独自撑起一条召回。
        self.common = set()
        if self.count >= 5:
            df = Counter(word for doc in corpus for word in set(doc))
            self.common = {word for word, n in df.items() if n >= .8 * self.count}

    def _index_terms(self, unit):
        terms = keywords(unit.text)
        if unit.type == "episodic" and "借" in unit.content and (role := loan_role(unit.content)):
            self.loan_roles[role].add(unit.id)
        keys = identifiers(unit.text, labeled_only=True)
        for entity in unit.entities:
            name = normalize(entity.key)
            if entity.kind in _CONTEXT:
                self.names.setdefault(name, set()).add(entity)
            elif entity.kind in ID_KINDS.values():
                keys.setdefault(entity.kind, set()).add(name)
                if name not in terms:
                    terms.append(name)
        tagged = set()
        for kind, values in keys.items():
            self.references.setdefault(kind, set()).add(unit.id)
            for value in values:
                self.kinds_by_value.setdefault(value, set()).add(kind)
                tagged.add(value)
                self.keys.setdefault((kind, value), set()).add(unit.id)
                self.keys.setdefault(("id", value), set()).add(unit.id)
        for term in set(terms) - tagged:
            if _CODE.fullmatch(term):
                self.keys.setdefault(("id", term), set()).add(unit.id)
                self.keys.setdefault(("untyped", term), set()).add(unit.id)
        return terms

    def restrict(self, text, allowed):
        """显式按编号查询记忆时要求精确命中。"""
        for kind, keys in identifiers(text).items():
            matches = set()
            for key in keys:
                matches.update(self.keys.get((kind, key), ()))
                matches.update(self.keys.get(("untyped", key), ()))
            allowed = allowed.intersection(matches)
        return allowed

    def event_pool(self, text, allowed):
        """排除明确冲突的编号和借贷方向。旧事没写订单号时，暂时保留。"""
        if role := loan_role(text):
            opposite = "lender" if role == "borrower" else "borrower"
            allowed = allowed.difference(self.loan_roles[opposite])

        refs = identifiers(text, labeled_only=True)
        if not refs:
            # 省略“订单”时，只有库内已经明确且唯一标注过类型的编号才用于排除冲突。
            for value in identifiers(text).get("id", ()):
                kinds = self.kinds_by_value.get(value, set())
                if len(kinds) == 1:
                    refs.setdefault(next(iter(kinds)), set()).add(value)
        for kind, values in refs.items():
            matches = set()
            for value in values:
                matches.update(self.keys.get((kind, value), ()))
            allowed = allowed.difference(self.references.get(kind, set()) - matches)
        return allowed

    def context(self, text, entities=()):
        """识别已经登记的实体，避免拆分英文标识或把同名人物和地点混为一谈。"""
        topic = normalize(text)
        names = {name for name in self.names if name in topic}
        supplied = {normalize(e.key) for e in entities if e.kind in _CONTEXT}
        matched = list(entities)
        for name in sorted(names | supplied, key=lambda n: (-len(n), n)):
            if name.isascii():
                pattern = r"(?<![a-z0-9.@_+:/-])" + re.escape(name) + r"(?![a-z0-9.@_+:/-])"
                rest = re.sub(pattern, " ", topic)
            else:
                rest = topic.replace(name, " ")
            if rest != topic and name not in supplied:
                choices = self.names[name]
                if len(choices) == 1:
                    matched.extend(choices)
            topic = rest
        return topic, matched

    def scores(self, text, topic):
        if self.bm25 is None:
            return np.zeros(self.count)
        # 有主题时剔除已知的人名、地点和金额。纯名称或纯数字查询仍可检索。
        strong = [t for t in keywords(topic) if t not in _NOISE and not _NUMBER.fullmatch(t)]
        for refs in identifiers(text, labeled_only=True).values():
            strong.extend(sorted(refs))
        if not strong:
            strong = [t for t in keywords(text) if t not in _NOISE]
        informative = [t for t in strong if t not in self.common]
        return self.bm25.get_scores(list(dict.fromkeys(informative or strong)))
