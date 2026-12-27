"""事件接续（Continuity）先判断是不是同一件事，再更新摘要。

核心问题
    两个人谈同一次采购，或同一个人谈两笔订单，怎样确定事件的边界？

模块作用
    在记忆应用层接续已有事件，核对关键细节并汇总参与人和来源。


一、输入示例

    本轮 e1 源于 b1，内容为「Bob 称买了点心，发来 18 元收据。」
    候选 m1 的描述为「Bob 答应采购点心，预算 20 元。」


二、方法与处理流程

    prepare_matching() 按输入顺序建立 e 编号及各自的 m 候选表
        ↓
    select_events() 第一次请求只返回分组与接续编号
        └── validate_matches() 检查遗漏、重复、越界、关键编号及行为方向冲突
        ↓
    summarize_events() 第二次请求只读本组新线索与选中的前情
        └── verify_summary() 核对编号和金额，必要时尝试修复一次
        ↓
    assemble_events() 汇总参与人、来源和重要性，把未分配编号的新事件单独列出


三、输出示例

    匹配结果为 [{"current_ids": ["e1"], "continues_id": "m1"}]。
    返回 (grouped, new_events)，其中 grouped["Bob"][0] 为
    {"id": "m1", "event": "点心采购", "persons": ["Bob"], "source": ["b1", "m1"],
     "description": "Bob 称点心已买好，发来 18 元收据，预算为 20 元。", "importance": 0.6}
    new_events == []


四、关键设计说明

    o 是本轮文字序号，b 是兼容路径的信念，e 是匹配序号，m 是持久情节编号。
    一个旧编号在一轮中至多接续一次。
"""

from ...common.events import (EVENT_BRIEF, SUMMARY, TEXT_LIST, ask, check_group, importance,
                              object_schema, require_text, same_description, verify_summary)


def prepare_matching(inputs, reference_events):
    candidates = reference_events or [[] for _ in inputs]
    if len(candidates) != len(inputs):
        raise ValueError("每条当前事项应对应一组候选事件")
    history = {}
    current = {}
    for i, ((person, item), matches) in enumerate(zip(inputs, candidates)):
        for old in matches:
            history[old["id"]] = {k: old[k] for k in ("id", "persons", "event", "description")}
            history[old["id"]]["importance"] = old.get("importance")
        current[f"e{i+1}"] = {"person": person, "event": item["event"],
                              "description": item["description"], "candidates": [e["id"] for e in matches]}
    return current, history


def _material(row):
    """短索引名已经出现在原文中时，避免向模型重复提供同一段文字。"""
    if row["description"].startswith(row["event"]):
        return {k: v for k, v in row.items() if k != "event"}
    return row


def select_events(llm, current, history):
    """第一次调用只做分组和匹配。校验整轮编号后才能进入总结阶段。"""
    schema = object_schema({"events": {"type": "array", "items": object_schema({
        "current_ids": TEXT_LIST, "continues_id": {"enum": [*history, None]}})}})
    reply = ask(
        llm,
        "将本轮线索按实际事项分组，判断各组接续哪个候选旧事件。只返回编号。"
        "不同人物、渠道也可能描述同一事项。根据具体对象、关键标识、目标和前后进展判断。"
        "仅主题相似、存在因果关联或关键标识冲突不能认作同一件事。"
        "核对人物角色与行为方向，如出借人和借入人、付款方和收款方。"
        "角色对调、同一人再次发起的独立事项均应新建，不能只凭人名或金额接续。"
        "有多个可能且依据不足时不要猜测，continues_id 填 null。新事项也填 null。"
        "current_ids 列出本组本轮编号，每个 e 编号恰好使用一次。"
        "每组最多接续一条本组 candidates 中的旧事件，每个旧编号只能使用一次。",
        {"current_events": {key: _material(row) for key, row in current.items()},
         "reference_events": [_material(row) for row in history.values()]}, schema)
    matches = reply["events"]
    validate_matches(matches, current, history)
    return matches


def validate_matches(matches, current, history):
    if not isinstance(matches, list):
        raise ValueError("事件匹配结果需要列表")
    used, continued = set(), set()
    for match in matches:
        if not isinstance(match, dict) or set(match) != {"current_ids", "continues_id"}:
            raise ValueError("筛选结果只能包含本轮编号和接续编号")
        ids = match["current_ids"]
        if (not isinstance(ids, list) or not ids or not all(isinstance(i, str) and i in current for i in ids)
                or len(set(ids)) != len(ids) or used.intersection(ids)):
            raise ValueError("本轮事件引用了未知、重复或空的线索")
        used.update(ids)
        target = match["continues_id"]
        if target is not None:
            allowed = {m for i in ids for m in current[i]["candidates"]}
            if not isinstance(target, str) or target not in allowed or target in continued:
                raise ValueError("只能接续本组召回的历史事件，且同一编号不能被重复改写")
            continued.add(target)
        check_group(history.get(target), [current[i] for i in ids])
    if used != set(current):
        raise ValueError("遗漏了本轮线索")


def summarize_events(llm, matches, current, history):
    """第二次调用按组生成摘要。每组以首条线索编号为键，不传候选表或检索分数。"""
    groups = {}
    for match in matches:
        ids, target = match["current_ids"], match["continues_id"]
        groups[ids[0]] = {
            "previous": _material(history[target]) if target else None,
            "current": [_material({k: current[i][k] for k in ("person", "event", "description")}) for i in ids],
        }
    schema = object_schema({key: object_schema(SUMMARY) for key in groups})
    summaries = ask(
        llm,
        "从我的视角独立总结每组事件。只用本组 previous 的前情和 current 的最新线索，禁止跨组引用。"
        "根据 previous 和 current 重写摘要，保留必要前情，新事实纠正旧结论时以新事实为准。"
        "不拼接原文。没有新进展时原样保留旧标题与描述。"
        + EVENT_BRIEF,
        {"groups": groups}, schema)
    if summaries.keys() != groups.keys():
        raise ValueError("每组事件需要且仅需要一份摘要")
    return {key: verify_summary(llm, summaries[key], group["previous"], group["current"])
            for key, group in groups.items()}


def assemble_events(inputs, current, history, matches, summaries):
    result = {}
    by_id = dict(zip(current, inputs))
    new_events = []
    for match in matches:
        ids, target = match["current_ids"], match["continues_id"]
        summary = summaries[ids[0]]
        previous_people = history[target]["persons"] if target else []
        people = list(previous_people)
        primary = by_id[ids[0]][0]
        sources = []
        # by_counterpart 只用作展示分组。每个事件输出一次，全部参与人存入 persons。
        for i in ids:
            person, item = by_id[i]
            people.append(person)
            people.extend(item.get("persons", ()))
            sources.extend(item["source"])
        # 无人物线索的自然语言使用 self 占位。接续已有参与人的事件时不能凭空多一人。
        if ("self" in people and "self" not in previous_people and any(p != "self" for p in people)
                and "persons" in by_id[ids[0]][1]):
            people = [p for p in people if p != "self"]
            if primary == "self":
                primary = people[0]
        title, description = require_text(summary["event"]), require_text(summary["description"])
        score = importance(summary)
        if target:
            sources.append(target)
            previous = history[target]
            if same_description(description, previous["description"]):
                title, description = previous["event"], previous["description"]
                score = previous["importance"]
            elif score is None:
                score = previous["importance"]
        if score is None:
            score = max(importance(by_id[i][1], .5) for i in ids)
        event = {"id": target, "event": title, "description": description, "importance": score,
                 "persons": list(dict.fromkeys(people)), "source": sources}
        result.setdefault(primary, []).append(event)
        if target is None:
            new_events.append(event)
    return result, new_events
