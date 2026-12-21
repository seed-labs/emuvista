"""身份识别（Identity）用本轮的身份线索和已有身份表解释记录中的账号。

核心问题
    我刚才联系的 usr42 是谁？对方现在说“我是 Bob”，能否用这个名字理解先前的提问？

模块作用
    感知阶段，perception.py 借用这里的身份提取规则，并将模型识别出的账号和姓名交来检查。
    收齐本轮信息后，Observation.observe() 用这些线索更新身份表，再解析双方的记录。
    解析后的记录交回 perception.prepare_observations() 标明方向并排序。


一、输入示例

    Alice 已经见过 usr42，但还不知道对方的姓名。08:10 收到的回复提供了新线索。
    aliases 是本轮开始前的身份表，另外三项来自 perception.collect_records()。

    aliases = {"usr42": None}
    actions = [
        {
            "source": "chat",
            "person": "usr42",
            "time": "08:00",
            "content": "能帮忙买点心吗？"
        }
    ]

    incoming = [
        {
            "source": "chat",
            "person": "usr42",
            "time": "08:10",
            "content": "我是 Bob，点心我来买，预算 20 元。"
        }
    ]

    identity_clues = [("usr42", "Bob")]


二、方法与处理流程

    初始化 · 检查已有身份

    Observation.__init__() 复制居民的初始身份表
        └── validate_aliases() 检查账号与姓名
            允许未知姓名为 None，禁止使用保留名和链式映射。

    感知阶段 · 核对本轮线索

    perception.extract_records_with_llm() 按 IDENTITY_INSTRUCTIONS 一并提取正文和身份
        ↓
    perception.validate_extracted_records() 检查模型提取的每条记录
        └── identify_sender() 核对账号和姓名，返回 ("usr42", "Bob")
            若明确的来信被误标为 self，优先采用自报姓名，否则使用“未知联系人”。

    本轮线索收齐后 · 统一解析人物

    Observation.observe() 将旧表和本轮线索交给以下方法
        │
        ├── update_aliases() 复制旧表，用新线索补全未知姓名
        │   已有姓名优先，跳过保留名和可能形成链式映射的线索。
        │   → updated_aliases 为 {"usr42": "Bob"}
        │
        ├── resolve_aliases(actions, updated_aliases) 将提问对象 usr42 替换为 Bob
        │   → resolved_actions
        └── resolve_aliases(incoming, updated_aliases) 将回复人 usr42 替换为 Bob
            → resolved_incoming

    两份记录 → 交给 perception.prepare_observations() 整理
    新身份表 → 本轮观察成功后由 observe() 保存


三、输出示例

    update_aliases() 返回一张新表。主流程用它分别调用两次 resolve_aliases()，
    得到两份新记录。原表和原记录保持不变。

    updated_aliases = {"usr42": "Bob"}
    resolved_actions = [
        {
            "source": "chat",
            "person": "Bob",
            "time": "08:00",
            "content": "能帮忙买点心吗？"
        }
    ]

    resolved_incoming = [
        {
            "source": "chat",
            "person": "Bob",
            "time": "08:10",
            "content": "我是 Bob，点心我来买，预算 20 元。"
        }
    ]

    若没有可靠的姓名线索，记录的 person 继续使用原账号。


四、关键设计说明

    哪些内容可以帮助识别发信人？
        “我是 Bob”是自我介绍。“Bob，你好”里的 Bob 可能是收件人。
        提取规则要求姓名能明确关联到发信账号，避免把问候或转述当作身份依据。

    为什么同一张表要处理两批记录？
        若只替换收到的回复，提问仍属于 usr42，回复却属于 Bob。
        下游按交互对象分组时，同一件事就会被拆开。

    身份识别会额外调用模型吗？
        姓名与消息正文在感知时一并提取。本文件用程序核对字段、更新映射和替换账号。
"""

# 和正文一起提取，身份识别无需单独调用模型。
IDENTITY_INSTRUCTIONS = (
    "person 保留服务中的昵称、账号或邮箱及其大小写。自动通知有发送标识时也原样保留，"
    "例如验证码邮件用发件地址作为 person，name 填 null。只有没有外部交互对象的个人事项用 self。"
    "从完整的服务返回判断该标识对应的姓名：结构化身份资料、开头介绍、中间明确自称、"
    "署名等都可以。依据必须明确关联到这个账号及对应的人。问候收件人、提及第三人、"
    "转述或引用他人、账号拼写与域名不能证明姓名。没有明确关联则 name 填 null。"
    "设备通知的 text 是通知正文，保留实际发送者和服务确认的状态。"
    "通知中 type 为 message 表示收到他人来信。正文中的第一人称指发信人。"
    "若没有账号但发信人明确自报姓名，person 用该姓名。无法识别则用未知联系人。"
    "例如收到‘我是林宁，费用我承担’，person 为林宁。收到‘林宁你好’，不能认定对方是林宁。"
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
