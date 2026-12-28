"""分流本轮记录。明确事实和短对话留在本地，重复呈现只处理一次，其他内容交给模型。"""

from dataclasses import dataclass

from ..identity import update_aliases
from .local.dialogue import render_dialogue
from .local.facts import render_fact
from .material.compression import attempts, merge_views


# 试用值，按原文字符计。0 可关闭短对话直通。
SHORT_CHARS = 80
GROUP_CHARS = 240


@dataclass
class InterpretationPlan:
    """用同一组 P 编号关联原始记录、本地文本、整段对话、重复项和待处理项。"""

    rows: dict
    aliases: dict
    parents: dict
    tools: dict
    local: dict
    joins: list
    duplicates: dict
    pending: list[str]


def plan_interpretation(batch, aliases, short_chars, group_chars) -> InterpretationPlan:
    names = aliases if aliases is not None else update_aliases({}, batch.identity_clues)
    rows = {f"P{i + 1}": row for i, row in enumerate(batch.records) if i not in batch.transient_indices}
    parents = {link["from"]: link["to"] for link in batch.links if link["relation"] == "result_of"}
    tools = attempts(rows)
    local, joins = _route_local(batch, rows, names, short_chars, group_chars, parents, tools)
    duplicates = merge_views(batch, rows, local, parents, tools)
    pending = [p for p in rows if p not in local and p not in duplicates]
    return InterpretationPlan(rows, names, parents, tools, local, joins, duplicates, pending)


def _route_local(batch, rows, aliases, short_chars, group_chars, parents, tools):
    """本地文字按原编号暂存。整段对话太长时，一并交给模型，避免割裂上下文。"""
    local, spoken = {}, set()
    for ref, row in rows.items():
        text = render_fact(row, aliases, tool=tools.get(parents.get(ref)))
        if text is None:
            text = render_dialogue(row, aliases)
            if text:
                spoken.add(ref)
                if len(row["content"]) > min(short_chars, group_chars):
                    continue
        if text:
            local[ref] = f"{row['time']}，{text}" if row["time"] else text

    joins = []
    for group in batch.groups:
        if group["relation"] != "context":
            continue
        members = [p for p in group["members"] if p in rows and rows[p].get("type") == "message"]
        if len(members) < 2 or not spoken.intersection(members):
            continue
        if not all(p in local for p in members) or sum(len(rows[p]["content"]) for p in members) > group_chars:
            for p in members:
                local.pop(p, None)
        else:
            joins.append(members)
    return local, joins
