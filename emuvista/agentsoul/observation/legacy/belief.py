"""信念生成（Belief）把每条观察分别写成一句有原文依据的判断。

核心问题
    单凭这一条记录，我能知道什么？谁提出了请求，谁作了承诺，哪些事情已经发生？

模块作用
    接收 perception.prepare_observations() 排好顺序的观察记录。
    程序保留编号和交互对象，模型从居民的视角概括每条记录，得到一条信念。
    event.py 再判断哪些信念讲的是同一件事。


一、输入示例

    从 Alice 的视角看，第一条是自己发出的请求，第二条来自 Bob。
    身份识别已把两条记录的 person 都解析为 Bob。

    observations = [
        {
            "origin": "previous_actions",
            "source": "chat",
            "person": "Bob",
            "time": "08:00",
            "content": "能帮忙买点心吗？"
        },
        {
            "origin": "pending",
            "source": "chat",
            "person": "Bob",
            "time": "08:10",
            "content": "我是 Bob，点心我来买，预算 20 元。"
        }
    ]


二、方法与处理流程

    create_beliefs(llm, observations)
    每条观察对应一条信念，输入为空时直接返回空列表。
        │
        ├── 按顺序编号 b1、b2，每条保留 origin、source、person、content
        │
        ├── ask() 将两条记录一次交给模型，要求逐条概括
        │   ├── b1 → 我问 Bob 能否帮忙购买点心。
        │   └── b2 → Bob 答应购买点心，预算 20 元。
        │
        ├── validate_and_repair_beliefs() 核对编号，逐条检查判断
        │   ├── require_text() 检查判断是否为非空文本
        │   ├── check_details() 对照原文核对关键编号、预算和凭证金额
        │   └── 仅当细节遗漏或冲突时
        │       ├── ask() 只把有问题的记录交给模型修复一次
        │       └── 再次核对编号、文本和细节，仍有错误则报错
        │
        └── 按输入顺序将判断与原编号、交互对象 Bob 配对
        ↓
    返回 beliefs → 交给 event.py 判断哪些信念属于同一件事


三、输出示例

    create_beliefs() 按输入顺序返回信念列表。这里的“我”始终指 Alice。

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
        }
    ]

    b1、b2 是本轮编号，counterpart 沿用输入的 person。
    Bob 表示愿意购买点心，不能据此写成“Bob 已经买好了点心”。


四、关键设计说明

    为什么保留信息方向？
        “我来买”出现在收到的回复中，指 Bob 愿意买。若这句话由 Alice 发出，
        则表示 Alice 愿意买。origin 用来区分这两种情况。

    为什么去掉 time？
        记录时间已经用于排序。正文里写明的“周六前”等期限仍然影响约定，需要保留。

    为什么只修复有问题的记录？
        如果 b2 遗漏“预算 20 元”，保留 b1，只重写 b2。再次检查仍有问题就报错。
        这类检查可以比对明确的数字和编号，无法证明整句判断在语义上完全正确。
"""

from ...common.contracts import Belief
from ...common.events import TEXT, ask, check_details, object_schema, require_text
from ...llm import LLM

BELIEF_INSTRUCTIONS = (
    "从我的视角，每个编号用一句中文提炼谁做了什么，保留关键条件、数量和原文期限。"
    "previous_actions 是我发起的行动，pending 是收到的信息，person 是交互对象，self 是我。"
    "收到他人来信时，正文中的‘我’指发信人。用发信人姓名或‘对方’转述，不能把对方的承诺写成我的行动。"
    "服务回执要保留服务来源，self 只是没有交互对象的占位。不得由它推断事项属于我、由我发起或操作，归属不明时直接陈述事项。"
    "用准确动词区分转述、请求、承诺和实际结果，只写本条明说的内容，不写没有提供哪些信息。"
    "保留订单号、预算和实付金额，金额与编号沿用原数字。"
)

REPAIR_INSTRUCTIONS = (
    "逐条重新概括，修复指定问题。只写来源能支持的判断。pending 的第一人称指发信人，"
    "previous_actions 是我的行动。保留原始编号、明确约定、凭证中的金额及来源。"
)


def _ask_beliefs(llm, instructions, numbered, reference, problems=None):
    data = {"observations": numbered}
    if problems:
        data["problems"] = problems
    if reference:
        data["reference"] = reference
        instructions += "reference 仅供理解身份和背景，不得写作本轮事实。读到本人旧发言不代表刚刚发言。"
    return ask(llm, instructions, data, object_schema({key: TEXT for key in numbered}))


def create_beliefs(llm: LLM, observations: list[dict], *, reference=None) -> list[Belief]:
    """按时间顺序编号。来信“我来买点心”形成 b1“Bob 表示愿意购买点心”。

    时间仅用于上一步排序。信念的交互对象和编号由程序保留，模型只填写判断。
    """
    if not observations:
        return []
    numbered = {
        f"b{i}": {key: record[key] for key in ("origin", "source", "person", "content")}
        for i, record in enumerate(observations, 1)
    }
    judgments = _ask_beliefs(llm, BELIEF_INSTRUCTIONS, numbered, reference)
    judgments = validate_and_repair_beliefs(llm, numbered, judgments, reference=reference)
    return [
        {"id": key, "counterpart": record["person"], "belief": judgments[key]}
        for key, record in numbered.items()
    ]


def validate_and_repair_beliefs(llm: LLM, observations: dict, judgments: dict, *, reference=None) -> dict[str, str]:
    """只重试遗漏预算、凭证金额或编号等细节的记录，最多修复一次。"""
    if judgments.keys() != observations.keys():
        raise ValueError("信念编号与本轮观察不一致")

    checked = {key: require_text(value) for key, value in judgments.items()}
    problems = {}
    for key, record in observations.items():
        issue = check_details("", record["content"], checked[key])
        if issue:
            problems[key] = issue
    if not problems:
        return checked

    affected = {key: observations[key] for key in problems}
    fixed = _ask_beliefs(llm, REPAIR_INSTRUCTIONS, affected, reference, problems)
    if fixed.keys() != problems.keys():
        raise ValueError("修复的信念编号与本轮观察不一致")
    for key, value in fixed.items():
        checked[key] = require_text(value)
        if issue := check_details("", affected[key]["content"], checked[key]):
            raise ValueError(f"观察校验失败，{issue}")
    return checked
