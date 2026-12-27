"""Chat 高频输入。只认服务明确给出的收发关系，预览和完整消息分别保留。"""

import re

from ...identity import RESERVED_NAMES


_CONTACT = {"username", "name", "remark"}
_PREVIEW = _CONTACT | {"lastMessage", "time", "unread"}


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _account(value):
    return _text(value) and value == value.strip() and value not in RESERVED_NAMES


def _contact(value, *, preview=False):
    return (isinstance(value, dict) and value.keys() == (_PREVIEW if preview else _CONTACT)
            and _account(value["username"])
            and all(value[k] is None or _text(value[k]) for k in ("name", "remark")))


def _row(contact, kind, content, details, time=None):
    account = contact["username"]
    if contact["remark"]:
        details["remark"] = contact["remark"]
    row = {"source": "chat", "origin": "observation", "type": kind, "time": time,
           "persons": [account], "content": content, "details": details}
    if contact["name"]:
        row["names"] = {account: contact["name"]}
    return row


def chat_preview(person, content) -> dict | None:
    """宿主推送的标签可能是私人备注。只用显式账号核对来信，不据标签登记姓名。"""
    if not _account(person) or not isinstance(content, str) or not content.startswith("[chat] "):
        return None
    label, sep, rest = content[7:].partition(" · ")
    count, sep2, body = rest.partition(" unread · ")
    if not sep or not sep2 or not re.fullmatch(r"[1-9][0-9]{0,9}", count) or not _text(body):
        return None
    handle = "@" + person
    if label != handle and not label.endswith(" " + handle):
        return None
    details = {"from": person, "to": "self", "preview": True, "unread": int(count)}
    if label != handle:
        details["label"] = label[:-len(handle) - 1]
    return {"source": "chat", "origin": "observation", "type": "message",
            "persons": [person], "content": body, "details": details}


def _message(contact, item):
    if not isinstance(item, dict) or item.keys() != {"sender", "time", "text"}:
        return None
    if not _text(item["time"]) or not _text(item["text"]):
        return None
    account = contact["username"]
    label = contact["remark"] or contact["name"]
    sender = item["sender"]
    if sender == "You" and label != "You":
        roles = {"from": "self", "to": account}
    elif label and sender == label and label != "You":
        roles = {"from": account, "to": "self"}
    else:
        return None
    return _row(contact, "message", item["text"], roles, item["time"])


def _conversation(item):
    if not _contact(item, preview=True) or not _text(item["time"]) or not _text(item["lastMessage"]):
        return None
    if type(item["unread"]) is not int or item["unread"] < 0:
        return None
    # lastMessage 也可能是本人发的。此处只知道会话对端，未读数不能证明作者。
    details = {"contact": item["username"], "preview": True,
               "last_message_time": item["time"], "unread": item["unread"]}
    return _row(item, "state", item["lastMessage"], details)


def extract_chat(data, tool: str) -> list[dict]:
    """发送确认、历史消息页、会话预览页。其他字段组合交回通用入口。"""
    if not isinstance(data, dict):
        return []
    keys = data.keys()
    contact = data.get("contact")
    if keys == {"status", "contact", "text"} and data["status"] == "sent":
        if not _contact(contact) or not _text(data["text"]):
            return []
        roles = {"status": "sent", "from": "self", "to": contact["username"]}
        return [{"record": _row(contact, "feedback", data["text"], roles)}]

    if {"contact", "messages"} <= keys and _contact(contact):
        key, fields = "messages", {"contact", "messages", "page", "more"}
    elif "conversations" in data:
        key, fields = "conversations", {"conversations", "page", "more"}
    else:
        return []
    items = data[key]
    if not isinstance(items, list) or keys - {"hint"} != fields:
        return []
    if type(data["page"]) is not int or data["page"] < 1 or type(data["more"]) is not bool:
        return []
    if "hint" in data and (items or not _text(data["hint"])):
        return []
    if not items:
        if tool.split(".", 1)[0] != "chat":
            return []
        details = {key: [], "page": data["page"], "more": data["more"]}
        if contact:
            details["contact"] = contact["username"]
            row = _row(contact, "state", data.get("hint"), details)
        else:
            row = {"source": "chat", "type": "state", "content": data.get("hint"), "details": details}
        return [{"record": row}]

    parts = []
    for item in items:
        row = _message(contact, item) if key == "messages" else _conversation(item)
        if row:
            parts.append({"record": row})
        else:
            parts.append({"result": {**data, key: [item]}})
    return parts if any("record" in part for part in parts) else []
