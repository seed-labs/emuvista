"""记忆单元（Models）用同一种记录保存经历和认识，用实体和关系把记录连起来。

核心问题
    Alice 记得 Bob 说过自己买好了点心，也觉得他在意预算。怎样分清发生的事、自己的看法和看法的依据？

模块作用
    episodes.py 把事件写成情节，evidence.py 把审核后的认识写成语义记忆。
    两者都使用 MemoryUnit。store.py 按 id 保存它们，graph.py 读取关联。


一、输入示例

    08:05，Alice 收到收据。08:30，她根据这件事形成了对 Bob 的印象。

    bob = Entity("person", "Bob")
    m1 = MemoryUnit(
        id="m1", type="episodic", title="点心采购",
        content="Bob 称点心已买好，发来 18 元收据，预算为 20 元。",
        entities=(bob,), occurred_at="08:01", updated_at="08:05", importance=0.6,
    )
    s1 = MemoryUnit(
        id="s1", type="semantic", category="impressions", nature="opinion",
        content="Bob 采购点心时挺留意预算。",
        entities=(bob,), occurred_at="08:30", updated_at="08:30",
        evidence_ids=("m1",), confidence=2/3,
    )


二、方法与处理流程

    创建记录时，Python 自动调用相应的 __post_init__()
        ├── Entity 检查 kind 和 key。这里的 person 表示人物，Bob 是标识
        ├── MemoryUnit 检查正文、实体、证据与反例，去重后固定为元组
        │   ├── _validate_time_and_scores() 用 timestamp() 比较时间，检查 0–1 的分值
        │   └── _validate_memory_type() 检查 m 编号与标题，或 s 编号与认知类别
        └── Link 检查端点、关系类型和权重，图中可用 Link("s1", "m1", "evidence") 表示依据
            ↓
    读取时按用途选择
        ├── text 把标题和正文拼成检索文本，persons 只取人物实体
        ├── known_at() 判断当时是否已知道当前版本
        └── as_event() 仅将情节转为供认知层使用的事件字典


三、输出示例

    m1.as_event() 返回
    {
        "id": "m1", "event": "点心采购", "persons": ["Bob"],
        "description": "Bob 称点心已买好，发来 18 元收据，预算为 20 元。"
    }

    m1.known_at(timestamp("08:04")) → False
    s1.persons → ["Bob"]
    s1.evidence_ids → ("m1",)


四、关键设计说明

    为什么 m1 在 08:01 已经发生，08:04 却查不到这条记录？
        库中只保留最新摘要。这一版含有 08:05 才收到的收据，不能提前使用。

    怎样读懂 s1？
        category 指内容类别，可取事实、印象、自我认识、经验或做法。nature 区分事实与主观看法。
        importance 表示日后有多值得想起。confidence 表示对一项认识有多确信。
        evidence_ids 包含全部依据，opposing_ids 是其中的反例。图会自动生成证据边。
"""

import math
import re
from dataclasses import dataclass
from datetime import datetime

from ...common.clock import parse_time


def timestamp(value: str) -> datetime:
    """模拟时间。单日 HH:MM 对齐项目的默认日期，带时区的时间统一换算到 UTC。"""
    if not isinstance(value, str):
        raise ValueError("时间应为 ISO 字符串或 HH:MM")
    return parse_time(value).replace(tzinfo=None)


def episode_text(title, content):
    """当索引标题已经是正文的开头时，检索和编码只读一次原文。"""
    return content if content.startswith(title) else f"{title}。{content}"


def _text(value):
    return isinstance(value, str) and bool(value.strip()) and value == value.strip()


def _score(value):
    return type(value) in (int, float) and math.isfinite(value) and 0 <= value <= 1


@dataclass(frozen=True, slots=True)
class Entity:
    kind: str
    key: str

    def __post_init__(self):
        if not _text(self.kind) or not _text(self.key):
            raise ValueError("实体类型与标识不能为空或带首尾空格")


@dataclass(frozen=True, slots=True)
class MemoryUnit:
    """情节用 m 编号，语义记忆用 s 编号。active 控制是否参与常规读取和检索。"""
    id: str
    type: str
    content: str
    title: str = ""
    entities: tuple[Entity, ...] = ()
    occurred_at: str | None = None
    updated_at: str | None = None
    importance: float | None = None
    nature: str | None = None
    category: str | None = None
    confidence: float | None = None
    evidence_ids: tuple[str, ...] = ()
    active: bool = True
    opposing_ids: tuple[str, ...] = ()

    def __post_init__(self):
        if not _text(self.content) or not _text(self.id) or type(self.active) is not bool:
            raise ValueError("无效的记忆内容、编号或状态")
        if not isinstance(self.title, str) or not isinstance(self.entities, (list, tuple)):
            raise ValueError("标题应为文本，实体应为列表或元组")
        if not all(isinstance(e, Entity) for e in self.entities):
            raise ValueError("entities 只能包含 Entity")
        if not isinstance(self.evidence_ids, (list, tuple)) or not all(_text(i) for i in self.evidence_ids):
            raise ValueError("证据应为记忆编号列表")
        if (not isinstance(self.opposing_ids, (list, tuple)) or
                any(not _text(i) or i not in self.evidence_ids for i in self.opposing_ids) or
                (self.opposing_ids and self.nature != "opinion")):
            raise ValueError("反例必须是该主观判断的证据子集")
        for field in ("entities", "evidence_ids", "opposing_ids"):
            object.__setattr__(self, field, tuple(dict.fromkeys(getattr(self, field))))
        self._validate_time_and_scores()
        self._validate_memory_type()

    def _validate_time_and_scores(self):
        for stamp in (self.occurred_at, self.updated_at):
            if stamp is not None:
                timestamp(stamp)
        if self.occurred_at and self.updated_at and timestamp(self.updated_at) < timestamp(self.occurred_at):
            raise ValueError("更新时间不能早于首次发生时间")
        for score in (self.importance, self.confidence):
            if score is not None and not _score(score):
                raise ValueError("分数应在 0 到 1 之间")

    def _validate_memory_type(self):
        if self.type == "episodic":
            if not re.fullmatch(r"m[1-9]\d*", self.id) or not _text(self.title):
                raise ValueError("情节记忆需要 m 编号与标题")
            if any(x is not None for x in (self.nature, self.category, self.confidence)) or self.evidence_ids:
                raise ValueError("情节记忆不使用语义认知字段")
        elif self.type == "semantic":
            if not re.fullmatch(r"s[1-9]\d*", self.id) or self.nature not in ("fact", "opinion"):
                raise ValueError("语义记忆需要 s 编号与 fact/opinion 性质")
            if self.category not in ("facts", "impressions", "self-knowledge", "lessons", "methods"):
                raise ValueError("未知语义记忆类别")
        else:
            raise ValueError("未知记忆类型")

    @property
    def text(self):
        if self.type == "episodic":
            return episode_text(self.title, self.content)
        return f"{self.title}。{self.content}" if self.title else self.content

    @property
    def persons(self):
        return [e.key for e in self.entities if e.kind == "person"]

    def known_at(self, now: datetime) -> bool:
        """按模拟时间判断当前版本是否可见。没有时间的导入材料视为已有背景。"""
        stamp = self.updated_at or self.occurred_at
        return stamp is None or timestamp(stamp) <= now

    def as_event(self):
        """导出事件摘要。没有参与人时使用 self 占位。"""
        if self.type != "episodic":
            raise ValueError("只有情节记忆可作为历史事件")
        return dict(id=self.id, event=self.title, description=self.content, persons=self.persons or ["self"])


@dataclass(frozen=True, slots=True)
class Link:
    source: str
    target: str
    kind: str
    weight: float = 1.0

    def __post_init__(self):
        if not _text(self.source) or not _text(self.target) or self.source == self.target:
            raise ValueError("关系的两个端点必须是不同的记忆编号")
        if self.kind not in ("causal", "semantic", "temporal", "entity", "evidence"):
            raise ValueError("未知的关系类型")
        if not _score(self.weight) or self.weight == 0:
            raise ValueError("关系权重应在 (0, 1] 之间")
