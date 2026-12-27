"""事件整合（Event）把同一交互对象名下、描述同一件事的信念合成一条本轮事件。

核心问题
    哪几条判断讲的是同一件事？事情进展到了哪一步？同一个人还提到了哪些其他事项？

模块作用
    接收 belief.create_beliefs() 生成的信念，先按交互对象分组，再让模型区分事项。
    本文件为每件事保留标题、进展、重要性和依据。Observation.observe() 将结果
    放入 by_counterpart，附上本轮时间后交给认知层。


一、输入示例

    沿用点心采购的两条信念。为展示如何拆分不同事项，假设 Bob 还问了一句场地的事，
    因此本例比 belief.py 的示例多一条 b3。

    beliefs = [
        {
            "id": "b1",
            "counterpart": "Bob",
            "belief": "我问 Bob 能否帮忙购买点心。"
        },
        {
            "id": "b2",
            "counterpart": "Bob",
            "belief": "Bob 答应购买点心，预算 20 元。"
        },
        {
            "id": "b3",
            "counterpart": "Bob",
            "belief": "Bob 询问活动场地是否已确定。"
        }
    ]


二、方法与处理流程

    create_events_by_counterpart(llm, beliefs)
    先按交互对象分组，再为每个人分别整理事件。本例中 b1、b2、b3 都属于 Bob。
        │
        ├── ask() 将 Bob 组的信念交给模型，划分事项并概括进展
        │   ├── b1、b2 → 点心采购
        │   └── b3 → 活动场地
        │
        ├── validate_belief_references() 核对每件事引用的信念编号
        │   每件事至少引用一条信念，组内每条信念恰好使用一次。
        │   如有遗漏、重复或引用其他组的编号，直接报错。
        │
        └── verify_event_summaries() 按 source 逐件取回依据并核对摘要
            ├── check_group() 检查关键编号或借贷方向是否冲突
            ├── verify_summary() 校验摘要字段、重要性和可比对的具体细节
            │   └── 细节有误时请求模型修复一次，再次失败则报错
            └── 缺少 importance 时补 0.5，保留本轮的 source
        ↓
    汇总各组结果 → 返回 by_counterpart 给 Observation.observe()


三、输出示例

    create_events_by_counterpart() 返回按人物分组的事件字典。
    b1 和 b2 形成一件事，b3 单独形成另一件事。

    by_counterpart = {
        "Bob": [
            {
                "event": "点心采购",
                "description": "Bob 答应购买点心，预算 20 元。",
                "importance": 0.5,
                "source": ["b1", "b2"]
            },
            {
                "event": "活动场地",
                "description": "Bob 询问活动场地是否已确定。",
                "importance": 0.3,
                "source": ["b3"]
            }
        ]
    }

    source 指向本轮的信念编号。importance 取值为 0 到 1，表示日后记起此事的必要程度。
    本例的标题、描述和分数展示了一种可能的模型输出。


四、关键设计说明

    为什么按人分组后还要区分事项？
        Bob 的第一句回复延续了采购问题，第二句询问的是场地。
        只按发信人合并，会把两个可以独立推进的事项写在一起。

    为什么保留 source？
        核对采购预算时只看 b1、b2。若模型漏掉 b3，或者把 b2 同时用于两件事，
        引用检查会直接报错。编号完整也不能保证模型对事项的划分一定合理。

    哪些问题可以重试？
        已分组的信念存在明确冲突时直接报错。若摘要遗漏预算等可核对的细节，
        verify_summary() 会让模型针对这件事修复一次，再次失败则报错。
"""

from collections import defaultdict

from ...common.contracts import Belief, ObservedEvent
from ...common.events import EVENT_BRIEF, SUMMARY, TEXT_LIST, ask, check_group, object_schema, verify_summary
from ...llm import LLM

EVENT_INSTRUCTIONS = (
    "从我的视角合并同一事项的线索，不同事项分开。source 填对应的信念 id 数组，每个 id 恰好使用一次。"
    + EVENT_BRIEF
)
EVENT_SCHEMA = object_schema({
    "events": {"type": "array", "items": object_schema({**SUMMARY, "source": TEXT_LIST})}
})


def create_events_by_counterpart(llm: LLM, beliefs: list[Belief]) -> dict[str, list[ObservedEvent]]:
    """每位交互对象单独处理。例如 Bob 同时谈到点心和场地，可以形成两件事。"""
    groups = defaultdict(list)
    for belief in beliefs:
        groups[belief["counterpart"]].append(belief)

    events = {}
    for person, group in groups.items():
        reply = ask(llm, EVENT_INSTRUCTIONS, {"counterpart": person, "beliefs": group}, EVENT_SCHEMA)
        summaries = reply.get("events")
        validate_belief_references(group, summaries)
        events[person] = verify_event_summaries(llm, group, summaries)
    return events


def validate_belief_references(beliefs: list[Belief], events: list) -> None:
    """同一人名下的信念必须且只能出现一次。不能漏掉、重复或挪用别人的编号。"""
    if not isinstance(events, list):
        raise ValueError("本轮事件应为列表")
    unused = {belief["id"] for belief in beliefs}
    for event in events:
        ids = event.get("source") if isinstance(event, dict) else None
        if not isinstance(ids, list) or not ids:
            raise ValueError("本轮事件需要非空的信念引用列表")
        for key in ids:
            if not isinstance(key, str) or key not in unused:
                raise ValueError("本轮事件包含未知或重复的信念引用")
            unused.remove(key)
    if unused:
        raise ValueError("本轮有信念未归入事件")


def verify_event_summaries(llm: LLM, beliefs: list[Belief], events: list) -> list[ObservedEvent]:
    """例如采购事件引用 b1、b2，只用这两条信念核对摘要、检查冲突并校验重要性。"""
    by_id = {belief["id"]: belief for belief in beliefs}
    checked = []
    for event in events:
        sources = [by_id[key] for key in event["source"]]
        clues = [{"person": b["counterpart"], "event": "", "description": b["belief"]} for b in sources]
        check_group(None, clues)
        summary = {key: value for key, value in event.items() if key != "source"}
        verified = verify_summary(llm, summary, None, clues)
        verified.setdefault("importance", .5)
        checked.append(dict(verified, source=event["source"]))
    return checked
