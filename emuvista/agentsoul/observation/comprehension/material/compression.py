"""只压缩本轮理解材料和交付文本。原始记录、关联和路由始终保留。"""

import json
from collections import defaultdict
from itertools import groupby

from ..local.action_text import QUERIES, attempt_text
from ..local.game_text import scene_addition, walk_repeated
from ...perception.input_processing import template_details


def attempts(rows):
    """只识别无参数的工具模板。带人物、时间、正文或其他业务字段的自主行动独立保留。"""
    tools = {}
    for ref, row in rows.items():
        if row["origin"] != "action" or row["time"] or row["persons"] or row.get("type"):
            continue
        body = row["content"]
        d = template_details(row["source"], "action", body)
        if d and d == row.get("details"):
            tools[ref] = body.removeprefix("尝试执行 ")
    return tools


def _same_message(a, b):
    if {**a, "details": b["details"]} != b:
        return False
    x, y = a["details"].copy(), b["details"].copy()
    if a["source"] == "social":
        # 时间线、话题是发现途径。只允许互补，同名字段冲突时仍分开。
        for key in ("feed", "hashtag"):
            if key not in x or key not in y:
                x.pop(key, None)
                y.pop(key, None)
    # Python 的 True == 1，但「未读」和「1 条未读」含义不同。仅复核相等候选。
    return x == y and json.dumps(x, sort_keys=True) == json.dumps(y, sort_keys=True)


def merge_views(batch, rows, local, parents, tools):
    """在拆批之前合并同一帖子或邮件的重复读取。只改本轮 rows 的视图，不改感知记录。"""
    duplicates = {}
    for group in batch.groups:
        if group["relation"] != "same_object" or group["key"]["source"] not in ("social", "email"):
            continue
        previous = None
        for ref in group["members"]:
            row = rows.get(ref)
            parent = parents.get(ref)
            if (ref in local or not row or row.get("type") != "message" or row["origin"] != "observation"
                    or not row.get("details", {}).get("author" if row["source"] == "social" else "from")
                    or (parent and tools.get(parent) not in QUERIES)):
                previous = None
                continue
            if previous and _same_message(rows[previous], row):
                first = rows[previous]
                rows[previous] = {**first, "details": {**first["details"], **row["details"]}}
                duplicates[ref] = previous
            else:
                # 比较同一对象的相邻呈现，防止把 A → B → A 的最后一次变化消掉。
                previous = ref
    return duplicates


def simplify_speakers(rows, records):
    """已知听闻者给出的一一对应姓名足以区分发言人。同名或多名时保留编号。"""
    ids, names = defaultdict(set), defaultdict(set)
    speakers = {}
    for ref, row in rows.items():
        if row["source"] != "game" or row.get("type") != "message":
            continue
        d = row.get("details", {})
        name, uid = d.get("from"), d.get("speaker_id")
        if (d.get("modality") == "hearing" and isinstance(name, str) and name.strip()
                and isinstance(uid, str) and uid.strip()):
            ids[name].add(uid)
            names[uid].add(name)
            speakers[ref] = name, uid
    for ref, (name, uid) in speakers.items():
        if ref in records and len(ids[name]) == len(names[uid]) == 1:
            d = records[ref]["details"]
            records[ref]["details"] = {k: v for k, v in d.items() if k != "speaker_id"}


def _compact_game(route, rows, local, omitted):
    """同一回执内，比较相邻快照，发言和操作回执仍各自保留。"""
    last_state = None
    start = route["record_start"] + 1
    for i in range(start, start + route["record_count"]):
        ref = f"P{i}"
        row = rows.get(ref)
        if not row or row["source"] != "game" or row["origin"] != "observation":
            last_state = None
            continue
        if row.get("type") != "state":
            continue
        if ref not in local or row.get("details", {}).get("history") or "heard" in row.get("details", {}):
            last_state = None
            continue
        if last_state and row == rows[last_state]:
            omitted[ref] = {"reason": "same_state", "refs": [last_state]}
            continue
        if last_state and (extra := scene_addition(rows[last_state], row)):
            local[ref] = extra
        last_state = ref
        before = f"P{i-1}"
        if i > start and before in local and walk_repeated(rows[before], row):
            omitted[before] = {"reason": "walk_echo", "refs": [ref]}


def _compact_failures(route, rows, local, omitted):
    """同一回执中连续相同的失败只说一次，反馈数不等同于重试次数。"""
    start = route["record_start"] + 1
    refs = (f"P{i}" for i in range(start, start + route["record_count"]))
    for row, group in groupby(refs, key=rows.get):
        if not row or row.get("type") != "feedback" or row.get("details", {}).get("status") != "failed":
            continue
        first, *others = group
        if others and first in local:
            local[first] += f"（收到 {len(others) + 1} 条相同失败反馈）"
            for p in others:
                omitted[p] = {"reason": "same_failure", "refs": [first]}


def compact_local(batch, rows, local, parents, tools, empty):
    """回执可以是一对多。只隐藏已被结果表达的工具包装，不能按最终文字去重。"""
    omitted = {}
    results = defaultdict(list)
    for ref, parent in parents.items():
        if parent in tools and ref in rows and rows[ref]["origin"] == "observation":
            results[parent].append(ref)
    for parent, refs in results.items():
        # 模型明确省略了全部回执时，仍保留可能产生外部影响的尝试。
        if tools[parent] in QUERIES or any(ref not in empty for ref in refs):
            omitted[parent] = {"reason": "result_of", "refs": refs}
    for route in batch.routes:
        ref = route.get("action_ref")
        if ref in tools and route.get("no_output") and not route["record_count"]:
            if tools[ref] in QUERIES:
                omitted[ref] = {"reason": "empty_query"}
            else:
                local[ref] = attempt_text(tools[ref]) + "，结果尚未确认。"
        if route.get("status") != "complete" or route["record_count"] < 2:
            continue
        if route.get("tool") == "game.command":
            _compact_game(route, rows, local, omitted)
        if "failed" in route:
            _compact_failures(route, rows, local, omitted)
    return omitted
