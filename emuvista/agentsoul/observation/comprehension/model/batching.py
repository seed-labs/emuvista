"""仅拆分本轮待理解的记录。每条恰好提交一次，跨批引用只作背景。"""

from collections import defaultdict


BATCH_RECORDS = 10
BATCH_CHARS = 5000


def _preferred_cuts(data, refs):
    """标出适合切分的位置。强关联覆盖的连续区间尽量整段放入同一批。"""
    positions = {p: i for i, p in enumerate(refs)}
    spans = {p: (i, i) for p, i in positions.items()}
    intervals = []
    for gid, group in data.get("groups", {}).items():
        indices = [positions[p] for p in group["members"] if p in positions]
        if indices:
            spans[gid] = min(indices), max(indices)
            if group["relation"] == "same_object":
                intervals.append(spans[gid])
    for child, parent in data.get("links", {}).get("reply_to", {}).items():
        if child in spans and parent in spans:
            ends = spans[child] + spans[parent]
            intervals.append((min(ends), max(ends)))

    cuts = set(range(1, len(refs) + 1))
    # 相交的回复链只扫描一次。若整段过长，允许在段内切分并补直接上文。
    last = 0
    for left, right in sorted(intervals):
        cuts.difference_update(range(max(left, last) + 1, right + 1))
        last = max(last, right)
    return cuts


def _copy_batch_records(source, refs):
    """每批首次出现的正文保留全文，同批后续引用指向该记录。"""
    records = {}
    shared = {}
    for p in refs:
        row = source[p].copy()
        original = row.pop("content_ref", p)
        first = shared.setdefault(original, p)
        if first != p:
            row["content_ref"] = first
        elif original != p:
            row["content"] = source[original]["content"]
        records[p] = row

    return records


def _build_batch(data, rows, refs):
    """重建本批可见的组、方向引用与称呼，不把其他批的记录当作新事项。"""
    source = data["records"]
    records = _copy_batch_records(source, refs)
    groups = {}
    background = {}
    links = defaultdict(dict)
    cross = []

    def reference(p):
        if p in records or p in background:
            return
        if p in source:
            item = source[p].copy()
            if "content_ref" in item:
                item["content"] = source[item.pop("content_ref")]["content"]
            background[p] = item
            cross.append(p)
        else:
            background[p] = data["background"][p]

    all_groups = data.get("groups", {})
    for gid, group in all_groups.items():
        members = group["members"]
        chosen = [p for p in members if p in records]
        if not chosen:
            continue
        for p in members:
            if p not in source:
                reference(p)
        # 同一对象跨批保留前一次呈现。普通查询不带上无关的前一条结果。
        key = group["key"]
        if (group["relation"] == "same_object" or key.get("kind") == "hearing"
                or "conversation_id" in key or key["source"] == "chat"):
            previous = next((p for p in reversed(members[:members.index(chosen[0])]) if p in source), None)
            if previous:
                reference(previous)
                body = background[previous].get("content")
                if group["relation"] == "same_object" and body and any(
                        records[p].get("content") == body for p in chosen):
                    del background[previous]["content"]
        visible = [p for p in members if p in records or p in background]
        groups[gid] = {**group, "members": visible}

    for relation, edges in data.get("links", {}).items():
        for a, b in edges.items():
            if a not in records and a not in groups:
                continue
            if b not in groups:
                if b in all_groups:
                    # 回复指向帖子本身，从父组中优先挑选一条带正文的完整呈现。
                    candidates = all_groups[b]["members"]
                    b = max(candidates, key=lambda p: (bool(rows[p]["content"]),
                                                        not rows[p].get("details", {}).get("preview")))
                reference(b)
            links[relation][a] = b

    aliases = data.get("aliases", {})
    names = {p: aliases[p] for key in refs + cross for p in rows[key]["persons"] if p in aliases}
    part = {**data, "records": records, "groups": groups, "links": links,
            "aliases": names, "background": background}
    return {k: v for k, v in part.items() if v}, cross


def _render_request(part, cross, render, limit):
    messages = render(part)
    chars = sum(len(m["content"]) for m in messages)
    return {"pending": list(part["records"]), "model_input": messages, "chars": chars,
            "context": cross, "oversized": limit is not None and chars > limit}


def _trim_background(part, cross, render, max_chars):
    """单条仍超限时仅节选跨批引用，保留本条原文。"""
    request = _render_request(part, cross, render, max_chars)
    for p in cross:
        item = part["background"][p]
        body = item.get("content")
        if request["oversized"] and body:
            marker = "…（背景节选）…"
            keep = max(0, len(body) - (request["chars"] - max_chars) - len(marker))
            # 保留引文首尾，避免总是截掉结尾的条件或更正。
            item["content"] = body[:keep - keep // 2] + marker + body[len(body) - keep // 2:]
            request = _render_request(part, cross, render, max_chars)
    return request


def split_requests(data, rows, render, max_records, max_chars):
    """先尝试整轮一次发送。超限时按原序切分，使用最终消息的实际字符数。"""
    refs = list(data["records"])
    count = max_records or len(refs)
    if len(refs) <= count:
        whole = _render_request(data, [], render, max_chars)
        if not whole["oversized"] or len(refs) == 1:
            yield whole
            return

    cuts = _preferred_cuts(data, refs)
    start = 0
    while start < len(refs):
        end = min(start + count, len(refs))
        # 先找最靠后的完整边界。连一整个强关联区间也装不下时，再尝试区间内部。
        choices = range(end, start, -1)
        for stop in sorted(choices, key=lambda i: i not in cuts):
            part, cross = _build_batch(data, rows, refs[start:stop])
            request = _render_request(part, cross, render, max_chars)
            if not request["oversized"]:
                break
        else:
            # 所有组合均超限。保留单条完整原文；过长的跨批引文仅节选背景副本。
            stop = start + 1
            part, cross = _build_batch(data, rows, refs[start:stop])
            request = _trim_background(part, cross, render, max_chars)
        yield request
        start = stop
