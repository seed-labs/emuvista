"""把一轮自然语言观察接入情节记忆。检索、接续、写回和进展判断均在记忆内完成。"""

import re
from copy import deepcopy

from ...common.events import importance, require_text, same_description
from ...common.text import normalize
from .continuity import assemble_events, prepare_matching, select_events, summarize_events


def _title(text):
    """保留简短索引标题，避免在编号中间切开，产生并不存在的短订单号。"""
    line = text[:25].splitlines()[0]
    end = min(len(line), 24)
    if len(line) > end:
        # 编号检索会归一化全角字母与数字，这里也按同一规则判断边界。
        while end and re.match(r"[a-z0-9._+/@-]", normalize(line[end])) and re.match(
                r"[a-z0-9._+/@-]", normalize(line[end - 1])):
            end -= 1
    return line[:end or 24].rstrip()


def observation_inputs(items, people, aliases):
    """按原序建立查询。人物只从已知标识中匹配，未命中时沿用 self 展示分组。"""
    if not isinstance(items, list):
        raise TypeError("观察结果应为自然语言列表")
    texts = [require_text(text) for text in items]
    if not texts:
        return []
    if isinstance(people, str):
        raise TypeError("人物线索应为标识序列")
    # 直接传列表时可使用已有别名。调度器显式给出本轮范围时，不引入旁人或本人账号。
    labels = set(aliases) if people is None else {require_text(p) for p in people}
    labels |= {aliases.get(p) for p in labels}
    labels.difference_update({"self", "未知联系人", None})
    # 优先完整账号，避免 Bob 命中 Bobby、@Bob 或邮箱的一部分。
    patterns = []
    for label in sorted(labels, key=len, reverse=True):
        pattern = re.escape(label)
        if label.isascii():
            pattern = r"(?<![a-zA-Z0-9.@_+/-])" + pattern + r"(?![a-zA-Z0-9@_+/-]|\.[a-zA-Z0-9])"
        patterns.append(pattern)
    names = re.compile("|".join(patterns)) if patterns else None
    inputs = []
    for i, text in enumerate(texts, 1):
        hits = names.findall(text) if names else ()
        persons = list(dict.fromkeys(aliases.get(p) or p for p in hits)) or ["self"]
        # 旧库要求非空标题。仅取原文首行的短前缀，正文完整保留，不为标题调用模型。
        inputs.append((persons[0], {"event": _title(text), "description": text, "persons": persons,
                                   "source": [f"o{i}"]}))
    return inputs


def _resolve(llm, current, history):
    """新观察已经按事项组织。只对有历史候选的事项做接续判断。"""
    pending = {key: row for key, row in current.items() if row["candidates"] and llm is not None}
    matches = select_events(llm, pending, history) if pending else []
    matches.extend({"current_ids": [key], "continues_id": None} for key in current if key not in pending)
    # 允许模型将多条线索接到同一旧事。判定为独立新事项时沿用原文。
    matches.sort(key=lambda m: min(int(k[1:]) for k in m["current_ids"]))
    changed = []
    summaries = current.copy()
    for match in matches:
        ids, target = match["current_ids"], match["continues_id"]
        # 模型先确认确属同一件事，再复用相同摘要。相同的两次独立发言不能自动合并。
        if len(ids) > 1 or (target and not same_description(
                current[ids[0]]["description"], history[target]["description"])):
            changed.append(match)
    if changed:
        summaries.update(summarize_events(llm, changed, current, history))
    return matches, summaries


def ordered_events(situation):
    """内部展示分组可能将 A、B、A 变为 A、A、B。按原文序号还原本轮的阅读顺序。"""
    rows = [event for items in situation["by_counterpart"].values() for event in items]
    def first(event):
        return min((int(s[1:]) for s in event.get("source", []) if re.fullmatch(r"o[1-9]\d*", s)), default=0)
    return sorted(rows, key=first)


def create_situation(memory, llm, now, inputs, candidates, *, legacy=False):
    situation = {"type": "observation", "current_time": now, "by_counterpart": {}}
    if not inputs:
        return situation
    current, history = prepare_matching(inputs, candidates)
    if legacy and (history or len({person for person, _ in inputs}) > 1):
        # 兼容版观察按人物分别总结，仍需判断跨人物的同一事项。
        matches = select_events(llm, current, history)
        summaries = summarize_events(llm, matches, current, history)
    else:
        matches, summaries = _resolve(llm, current, history)
    grouped, new_events = assemble_events(inputs, current, history, matches, summaries)
    for event, key in zip(new_events, memory.reserve_event_ids(len(new_events))):
        event["id"] = key
    situation["by_counterpart"] = grouped
    return situation


def write_events(memory, events, *, now=None, expected_versions=None):
    """只写情节字段。临时来源、模型资料和路由信息不入库。"""
    batch = {}
    for person, items in events.items():
        for event in items:
            item = {k: require_text(event[k]) for k in ("id", "event", "description")}
            item["persons"] = list(event.get("persons", [person]))
            if "importance" in event:
                item["importance"] = importance(event)
            batch.setdefault(person, []).append(item)
    changed = memory.upsert_events(batch, now=now, expected_versions=expected_versions)
    written = {}
    for person, items in batch.items():
        for item in items:
            unit = changed.get(item["id"])
            if unit:
                written.setdefault(person, []).append(dict(unit.as_event(), importance=unit.importance))
    return written


def collect_progress(written, candidates):
    """只增加参与人时更新索引，但不重复触发状态评价或延长驻留。"""
    progress, previous = {}, {}
    for person, items in written.items():
        for item in items:
            old = candidates.get(item["id"])
            if old:
                if same_description(old["description"], item["description"]):
                    continue
                previous[item["id"]] = {k: old[k] for k in ("id", "event", "description", "persons", "importance")}
            progress.setdefault(person, []).append(item)
    return progress, previous


def integrate(memory, llm, now, inputs, *, trace=None, legacy_events=None):
    """检索与写回之间不持有存储锁，提交时再次核对读到的版本。"""
    history = memory._search_event_inputs(inputs, now=now) if inputs else []
    situation = create_situation(memory, llm, now, inputs, history, legacy=legacy_events is not None)
    current = situation["by_counterpart"]
    candidates = {old["id"]: old for row in history for old in row}
    expected = {key: old["version"] for key, old in candidates.items()}
    written = write_events(memory, current, now=now, expected_versions=expected) if current else {}
    progress, previous = collect_progress(written, candidates)
    if trace is not None:
        incoming = ({"current_events": deepcopy(legacy_events)} if legacy_events is not None
                    else {"observations": [item["description"] for _, item in inputs]})
        trace["memory"] = {
            "input": {**incoming, "events": deepcopy(current)},
            "output": {"history": history, "written": written},
        }
    return situation, {"current_time": now, "by_counterpart": progress, "previous_events": previous}
