"""为待理解记录补充同一对象、回复、行动回执和必要的本地背景。"""

from collections import defaultdict

from .compression import simplify_speakers


def _project_record(row):
    """省去默认方向、空字段和已由角色明确给出的人物列表。保留业务属性。"""
    projected = {k: v for k, v in row.items() if v is not None and v != []}
    if row["origin"] == "observation":
        del projected["origin"]
    details = row.get("details", {})
    roles = [details.get(k) for k in ("from", "to", "author", "post_author", "contact")]
    if all(p in roles for p in row["persons"]):
        projected.pop("persons", None)
    return projected


def _collect_groups(batch, rows, records, local, duplicates):
    groups, background = {}, {}
    singletons = {}
    for group in batch.groups:
        visible = list(dict.fromkeys(duplicates.get(p, p) for p in group["members"] if p in rows))
        members = [p for p in visible if p in records]
        if not members:
            continue
        if group["relation"] == "same_object":
            if len(visible) == 1:
                # 原有回复可能指向整个对象组，压缩后改指唯一保留的正文。
                singletons[group["group_id"]] = visible[0]
                continue
            seen = {}
            for p in members:
                body = records[p].get("content")
                if body and seen.setdefault(body, p) != p:
                    records[p]["content_ref"] = seen[body]
                    del records[p]["content"]
            members = visible
            background.update((p, local[p]) for p in members if p in local)
        else:
            # 查询统计与读取时位置可帮助解释后续消息，无需重发库存、道路等场景全文。
            for p in visible:
                if p not in local or rows[p].get("type") != "state":
                    continue
                details = rows[p].get("details", {})
                fields = ("position", "building_name", "room_name", "total", "unreadCount")
                brief = {k: details[k] for k in fields if k in details}
                if brief:
                    background[p] = brief
            members = [p for p in visible if p in records or p in background]
        if len(members) > 1 or group.get("details"):
            groups[group["group_id"]] = {**group, "members": members}
            del groups[group["group_id"]]["group_id"]

    return groups, background, singletons


def build_material(batch, rows, local, aliases, current_time, duplicates):
    """模型只读待加工记录及其必要背景。保留有向关系，在同一对象内共享逐字相同的原文。"""
    records = {p: _project_record(row) for p, row in rows.items() if p not in local and p not in duplicates}
    simplify_speakers(rows, records)
    groups, background, singletons = _collect_groups(batch, rows, records, local, duplicates)
    links = defaultdict(dict)
    for edge in batch.links:
        a, b = edge["from"], edge["to"]
        a, b = singletons.get(a, a), singletons.get(b, b)
        if a not in records and a not in groups:
            continue
        if b in local:
            background[b] = local[b]
        if b in records or b in groups or b in background:
            links[edge["relation"]][a] = b

    names = {p: aliases[p] for ref in records for p in rows[ref]["persons"] if aliases.get(p)}
    data = {"records": records, "current_time": current_time, "aliases": names,
            "groups": groups, "links": links, "background": background}
    return {k: v for k, v in data.items() if v}
