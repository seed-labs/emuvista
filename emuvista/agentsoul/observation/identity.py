"""本轮身份线索与已有称呼表。

输入  例如已有 {"usr42": None}，本轮得到 [("usr42", "Bob")]。
过程  validate_aliases 检查初始表，identify_sender 校验线索，update_aliases 生成候选表。
输出  {"usr42": "Bob"}。感知记录保留原账号，旧版单人记录由 resolve_aliases 替换称呼。
      仅在 perception_round 正常结束时由 Observation 提交新表。
"""


# 只接收与服务人物标识明确对应的线索，不在感知阶段识别正文提到的其他人物。
IDENTITY_INSTRUCTIONS = (
    "persons 只列服务明确给出的人物账号、昵称或邮箱，原样保留大小写。"
    "没有人物填 []，不放 self 或仅在正文中提及的人。明确的收发关系放 details.from/to。"
    '如服务明确给出账号对应的姓名，可另附 names，例如 {"u7":"Bob"}。'
    "不能由问候语、转述、拼写或域名推断姓名。"
)

RESERVED_NAMES = {"self", "未知联系人"}


def validate_aliases(aliases: dict) -> None:
    """初始化时只接受账号到姓名的直接映射，例如 {"usr42": "Bob", "usr85": None}。"""
    for alias, name in aliases.items():
        if alias is None:
            raise ValueError("昵称不能为空")
        for label in (alias, name):
            if label is None:
                continue
            if not isinstance(label, str) or not label or label != label.strip() or label in RESERVED_NAMES:
                raise ValueError("昵称和姓名应为有效的人物标识，未知姓名填 None")
        if name and aliases.get(name) not in (None, name):
            raise ValueError("昵称应直接映射到姓名")


def identify_sender(person: str, name: str | None, *, incoming_message: bool) -> tuple[str, str | None]:
    """来信不能算成本人行动。模型误填 self 时优先用明确姓名，否则保留未知身份。"""
    if not isinstance(person, str) or not person.strip():
        raise ValueError("消息需要非空人物标识")
    if name is not None and not (isinstance(name, str) and name.strip()):
        raise ValueError("姓名需为非空文本或 null")
    person = person.strip()
    name = name.strip() if name else None
    if incoming_message and person == "self":
        person = name if name and name != "self" else "未知联系人"
    return person, name


def update_aliases(aliases: dict, identity_clues: list[tuple[str, str | None]]) -> dict:
    """返回本轮候选表。已有姓名优先，允许后来的自我介绍补全先前未知的账号。"""
    updated = aliases.copy()
    for account, name in identity_clues:
        if account in RESERVED_NAMES or updated.get(account) or account == name:
            continue
        # 已有姓名不能再解释为另一个人的账号，避免产生链式映射。
        if name in RESERVED_NAMES or account in updated.values():
            continue
        updated[account] = updated.get(name) or name
    return updated


def resolve_aliases(records: list[dict], aliases: dict) -> list[dict]:
    """将记录中的 usr42 替换为 Bob。未知账号保留原标识，原记录不变。"""
    return [dict(record, person=aliases.get(record["person"]) or record["person"]) for record in records]
