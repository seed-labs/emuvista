"""证据审核（EvidenceReview）核对认识来自哪些经历，并维护支持、反例与确信度。

核心问题
    同一张收据被转发三次，能算三次守预算吗？如果收据作废，这个印象还可靠吗？

模块作用
    consolidation.py 将本批材料和模型提案交给这里。模型提出认识，程序核对人物、编号和立场，
    决定新建、修正或撤回。另有一条独立路径处理情节本身失效。


一、输入示例

    沿用 consolidation.py 的第一批。store 只有 Bob 的采购 m1，尚未分配过 s 编号。
    payload 是本批发给模型的材料，changed_events 中只有 m1，previous 为空。

    reply = {
        "updates": [{
            "id": None, "category": "impressions", "nature": "opinion",
            "content": "Bob 采购点心时挺留意预算。", "persons": ["Bob"],
            "support": ["m1"], "oppose": []
        }],
        "retire": []
    }


二、方法与处理流程

    review = EvidenceReview(store, payload) 记录本批可引用的 m 编号、可修改的 s 编号
    working = review.apply_proposals(reply, now="08:30")
        ├── _retire() 限定撤回目标和本批撤回理由
        ├── _unique_updates() 合并类别、人物集合与规范化正文相同的提案
        │   ├── _unique_strings() 检查空值及重复编号
        │   └── _knowledge_key() 生成比较同一认识所用的键
        └── _stage_revision() 核对本批证据，禁止同一条既支持又反对
            ├── _resolve_identity() 定位已有认识，_previous_unit() 限定为本批可见的旧编号
            ├── _check_people() 核对印象涉及的人是否出现在每份证据中
            └── _revise_unit() 更新依据与时间，对主观判断用 confidence() 算确信度
            ↓
    返回含变更的 MemoryStore → consolidation.py 继续处理下一批


三、输出示例

    本例得到 working.units["s1"]，其值为
    MemoryUnit("s1", "semantic", "Bob 采购点心时挺留意预算。",
               category="impressions", nature="opinion", entities=(Entity("person", "Bob"),),
               evidence_ids=("m1",), opposing_ids=(), confidence=2/3,
               occurred_at="08:30", updated_at="08:30")

    若之后 Memory.invalidate("m1") 明确作废唯一依据，retain() 调用 remove_evidence()，
    得到 active=False 的 s1。常规读取会跳过它。


四、关键设计说明

    为什么一次支持得到 2/3？
        确信度 = (1 + 支持事件数) / (2 + 全部证据事件数)。同一个 m1 最多算一次。
        若另一件事 m2 提供反例，证据变为两条、支持仍一条，确信度为 2/4。
        修正 m1 和作废 m1 含义不同。前者可在下一批改变立场，后者会立即处理依赖关系。
"""

from dataclasses import replace

from ...common.events import object_schema
from ..infrastructure import Entity, MemoryUnit
from ...common.text import normalize
from ..infrastructure.models import timestamp


CATEGORIES = ("facts", "impressions", "self-knowledge", "lessons", "methods")
_STRINGS = {"type": "array", "items": {"type": "string"}, "uniqueItems": True}
UPDATE_SCHEMA = object_schema({
    "id": {"type": ["string", "null"]}, "nature": {"enum": ["fact", "opinion"]},
    "category": {"enum": list(CATEGORIES)}, "content": {"type": "string", "minLength": 1},
    "persons": _STRINGS, "support": _STRINGS, "oppose": _STRINGS,
})


def _unique_strings(values):
    if (not isinstance(values, list) or not all(isinstance(v, str) and v.strip() for v in values)
            or len(set(values)) != len(values)):
        raise ValueError("人物、证据必须是无重复的字符串列表")
    return tuple(values)


def confidence(evidence, opposing):
    # 每个事件最多一票。Beta(1,1) 的均值，避免一次经历就给出绝对判断。
    return (1 + len(evidence) - len(opposing)) / (2 + len(evidence))


def _knowledge_key(category, persons, content):
    return category, frozenset(persons), normalize(" ".join(content.split())).rstrip("。.!！")


def _unique_updates(items):
    """只有类别、人物集合和规范化正文一致时才合并提案。冲突立场在后续审核时拒绝。"""
    merged = {}
    for item in items:
        if not isinstance(item, dict) or set(item) != set(UPDATE_SCHEMA["required"]):
            raise ValueError("认知提案字段不完整")
        if (item["nature"] not in ("fact", "opinion") or item["category"] not in CATEGORIES
                or not isinstance(item["content"], str) or not item["content"].strip()):
            raise ValueError("无效认知性质、类别或内容")
        people = _unique_strings(item["persons"])
        identity = _knowledge_key(item["category"], people, item["content"])
        support, oppose = _unique_strings(item["support"]), _unique_strings(item["oppose"])
        if not (support or oppose):
            raise ValueError("每条认知都需要依据")
        if identity not in merged:
            merged[identity] = item.copy()
            continue
        prior = merged[identity]
        if (prior["nature"] != item["nature"] or
                (item["id"] is not None and prior["id"] not in (None, item["id"]))):
            raise ValueError("相同内容引用了冲突的认知")
        if prior["id"] is None:
            prior["id"] = item["id"]
        prior["support"] = list(dict.fromkeys([*prior["support"], *support]))
        prior["oppose"] = list(dict.fromkeys([*prior["oppose"], *oppose]))
    return merged.values()


def remove_evidence(unit, removed):
    """依据被明确作废时，调整依赖它的认识，完全失去依据则保留失效记录。"""
    kept = tuple(k for k in unit.evidence_ids if k not in removed)
    if not kept:
        return replace(unit, active=False)
    opposing = tuple(k for k in unit.opposing_ids if k in kept)
    certainty = confidence(kept, opposing) if unit.nature == "opinion" else None
    return replace(unit, evidence_ids=kept, opposing_ids=opposing, confidence=certainty)


class EvidenceReview:
    def __init__(self, store, payload):
        self.store = store
        self.eligible = {e["id"] for e in payload["changed_events"]}
        self.visible = {u["id"] for u in payload["previous"]}
        self.existing = {_knowledge_key(u.category, u.persons, u.content): u.id for u in store.units.values()
                         if u.type == "semantic" and u.active}
        self.proposed = {}
        self.number = store.counters["s"]

    def apply_proposals(self, reply, now):
        """先核对撤回项，再处理新增和修正。整批通过后返回暂存库，由 Memory 决定能否提交。"""
        if (not isinstance(reply, dict) or set(reply) != {"updates", "retire"}
                or not all(isinstance(v, list) for v in reply.values())):
            raise ValueError("认知整理结果需要 updates 和 retire 数组")
        for item in reply["retire"]:
            self._retire(item)
        for item in _unique_updates(reply["updates"]):
            self._stage_revision(item, now)
        return self.store.updated(self.proposed.values())

    def _previous_unit(self, key):
        if not isinstance(key, str) or key not in self.visible or key in self.proposed:
            raise ValueError("只能更新本批可见且尚未改写的认知编号")
        return self.store.units[key]

    def _retire(self, item):
        if not isinstance(item, dict) or set(item) != {"id", "because"}:
            raise ValueError("撤回需要旧认知编号与原因事件")
        old = self._previous_unit(item["id"])
        refs = _unique_strings(item["because"])
        if not refs or not self.eligible.issuperset(refs):
            raise ValueError("撤回原因必须来自本批事件")
        if old.persons and not set(old.persons).intersection(p for k in refs for p in self.store.units[k].persons):
            raise ValueError("撤回原因与该人物不符")
        self.proposed[old.id] = replace(old, active=False,
                                        evidence_ids=tuple(dict.fromkeys((*old.evidence_ids, *refs))))

    def _stage_revision(self, item, now):
        nature, category, text = item["nature"], item["category"], item["content"]
        people = _unique_strings(item["persons"])
        support, oppose = _unique_strings(item["support"]), _unique_strings(item["oppose"])
        cited = support + oppose
        if not cited or not self.eligible.issuperset(cited) or not set(support).isdisjoint(oppose):
            raise ValueError("认知需要本批有效且立场一致的证据")
        if nature == "fact" and oppose:
            raise ValueError("事实使用新依据直接修正")
        if category == "impressions" and (nature != "opinion" or len(people) != 1):
            raise ValueError("人物印象应针对一个明确人物")
        if set(people).intersection(("self", "未知联系人")):
            raise ValueError("不能把占位标识当作人物")
        identity = _knowledge_key(category, people, text)
        old = self._resolve_identity(item, identity, people)
        if not old and not support:
            raise ValueError("新认知至少需要一条正向依据")
        self._check_people(category, people, cited)
        if old is None:
            self.number += 1
        key = old.id if old else f"s{self.number}"
        unit = self._revise_unit(key, item, people, old, support, oppose, now)
        self.proposed[key] = unit
        self.existing[identity] = key

    def _resolve_identity(self, item, identity, people):
        category, nature = item["category"], item["nature"]
        key = item["id"]
        if key is None:
            key = self.existing.get(identity)
        elif not isinstance(key, str):
            raise ValueError("认知编号必须是文本或 null")
        elif identity in self.existing and key != self.existing[identity]:
            raise ValueError("该认知已存在于其他编号")
        old = self._previous_unit(key) if key is not None else None
        if old and (old.category != category or old.nature != nature or set(old.persons) != set(people)):
            raise ValueError("不能将认知编号改给另一种认识或人物")
        return old

    def _check_people(self, category, people, cited):
        actors = {p for k in cited for p in self.store.units[k].persons}
        if not actors.issuperset(people):
            raise ValueError("不能为证据中未涉及的人物建立认识")
        if category == "impressions" and any(people[0] not in self.store.units[k].persons for k in cited):
            raise ValueError("印象的每条证据都应涉及该人物")

    def _revise_unit(self, key, item, people, old, support, oppose, now):
        nature, category, text = item["nature"], item["category"], item["content"]
        cited = support + oppose
        identity = _knowledge_key(category, people, text)
        # 事实更新时替换已过期的依据。相同事实与主观看法保留独立的旧证据。
        keep = old and (nature == "opinion" or identity == _knowledge_key(category, people, old.content))
        retained = tuple(k for k in old.evidence_ids if self.store.units[k].active) if keep else ()
        evidence = tuple(dict.fromkeys(retained + cited))
        counters = (set(old.opposing_ids) if keep else set()).difference(support).union(oppose)
        negative = tuple(k for k in evidence if k in counters)
        certainty = confidence(evidence, negative) if nature == "opinion" else None
        dates = [self.store.units[k].updated_at or self.store.units[k].occurred_at for k in cited]
        when = now or max(filter(None, dates), key=timestamp, default=None)
        if old and old.updated_at and (not when or timestamp(when) < timestamp(old.updated_at)):
            when = old.updated_at
        unit = MemoryUnit(key, "semantic", text.strip(), nature=nature, category=category,
                          entities=old.entities if old else tuple(Entity("person", p) for p in people),
                          evidence_ids=evidence, opposing_ids=negative, confidence=certainty,
                          importance=old.importance if old else None,
                          occurred_at=(old.occurred_at if old else when), updated_at=when)
        # 同一事实在新版情节里得到重新确认时，保留这次确认的新版本。
        if old and category != "facts" and replace(unit, updated_at=old.updated_at) == old:
            unit = old
        return unit
