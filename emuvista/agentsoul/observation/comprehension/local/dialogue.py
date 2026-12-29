"""判断一条记录是否可以原样表达发言，再补齐明确的角色和修饰信息。"""

from .facts import format_speaker


def render_dialogue(row, aliases):
    """只直传角色与修饰信息能完整表达的发言。未知属性留给模型。"""
    body = row["content"]
    if not body:
        return None
    d = row.get("details", {})
    people = row["persons"]
    related = "、".join(format_speaker(p, aliases) for p in people)
    sender, recipient = d.get("from"), d.get("to")
    kind = row.get("type")
    if row["origin"] == "action":
        if kind is None and not d:
            scope = f"（涉及{related}）" if related else ""
            return f"我的行动记录{scope}：{body}"
        if kind != "message" or sender not in (None, "self"):
            return None
        sender = "self"
        if not recipient and len(people) == 1:
            recipient = people[0]
    elif kind == "feedback" and sender == "self":
        if row["source"] == "game" and d == {"from": "self", "action_status": "completed"}:
            if body.startswith("你说：“") and body.endswith("”"):
                return "我" + body[1:]
            return None
        if not (row["source"] == "chat" and d.get("status") == "sent" and recipient):
            return None
    elif kind != "message" or "status" in d:
        return None

    if d.keys() - {"from", "to", "status", "modality", "speaker_id", "history", "conversation_id",
                   "group_id", "message_id", "preview", "unread", "label", "remark"}:
        return None
    if any(not isinstance(x, str) for x in (sender, recipient) if x is not None):
        return None
    if not sender and not recipient and d.keys() <= {"conversation_id", "message_id", "group_id"}:
        # persons 可能只表示与这条消息有关的人，不能据此认定发言者。
        scope = f"（涉及{related}）" if related else ""
        return f"我从{row['source']}收到消息{scope}：“{body}”"
    if set(people) - {sender, recipient} or d.get("modality") not in (None, "hearing"):
        return None
    return _format_speech(sender, recipient, aliases, d, body)


def _format_speech(sender, recipient, aliases, d, body):
    who = format_speaker(sender, aliases)
    other = format_speaker(recipient, aliases) if recipient else ""
    if d.get("remark"):
        if sender == "self":
            other += f"（备注 {d['remark']}）"
        else:
            who += f"（备注 {d['remark']}）"
    if d.get("label") and d["label"] != who:
        who += f"（{d['label']}）"
    target = "对" + other if other else ""
    if d.get("status") == "sent":
        label = f"我已发给{other}"
    elif d.get("preview"):
        count = f"，{d['unread']} 条未读" if "unread" in d else ""
        label = f"{who}的消息预览{count}"
    else:
        label = f"{who}{target}说"
    if d.get("history"):
        label = "历史发言中，" + label
    elif d.get("modality") == "hearing":
        label = "我听到" + label
    return f"{label}：“{body}”"
