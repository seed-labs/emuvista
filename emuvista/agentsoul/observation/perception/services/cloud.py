"""Cloud 高频输入。区分新共享通知、收到的共享快照和下载反馈。"""

import re

from ...identity import RESERVED_NAMES


def _label(value):
    return (isinstance(value, str) and bool(value) and value == value.strip()
            and value not in RESERVED_NAMES and "\n" not in value and "\r" not in value)


def _path(value):
    return (isinstance(value, str) and value.startswith("/") and bool(value.strip("/").strip())
            and "\x00" not in value and ".." not in value.split("/"))


def share_notice(text) -> dict | None:
    """通知只给出显示名或账号，不能据此建立两者的映射。"""
    if not isinstance(text, str) or text.count(" shared /") != 1:
        return None
    match = re.fullmatch(r"\[cloud\] ([^/\r\n]+) shared (/[^\r\n]+) with you \((read only|can edit)\)\.", text)
    if not match:
        return None
    sender, path, access = match.groups()
    if not _label(sender) or " · " in sender or not _path(path):
        return None
    return {"source": "cloud", "type": "event", "persons": [sender],
            "details": {"action": "share", "from": sender, "to": "self", "path": path,
                        "permission": "read" if access == "read only" else "edit"}}


def _shared_item(item, instance):
    if not isinstance(item, dict) or item.keys() != {"type", "path", "permission", "sender", "name"}:
        return None
    sender, name = item["sender"], item["name"]
    if (not _label(sender) or (name is not None and not _label(name)) or not _path(item["path"])
            or item["type"] not in ("file", "folder") or item["permission"] not in ("read", "edit")):
        return None
    row = {"source": "cloud", "type": "state", "persons": [sender],
           "details": {"instance": instance, "from": sender, "to": "self", "path": item["path"],
                       "item_type": item["type"], "permission": item["permission"]}}
    if name:
        row["names"] = {sender: name}
    return row


def extract_cloud(data, tool: str, pages: list[dict]) -> list[dict]:
    """复合输出中，下载回执可跟在同一网盘的共享列表后面。其余内容保留给模型。"""
    if not isinstance(data, dict) or not _label(data.get("instance")):
        return []
    instance = data["instance"]
    if data.keys() == {"instance", "path", "localPath", "bytes"}:
        if tool != "cloud.download" and not any(p["instance"] == instance for p in pages):
            return []
        if (not _path(data["path"]) or not _path(data["localPath"])
                or type(data["bytes"]) is not int or data["bytes"] < 0):
            return []
        details = {"action": "download", "instance": instance, "path": data["path"],
                   "local_path": data["localPath"], "bytes": data["bytes"]}
        return [{"record": {"source": "cloud", "type": "feedback", "details": details}}]

    if tool != "cloud.shared_with_me" or data.keys() != {"instance", "items", "total", "page", "more"}:
        return []
    items, page, total, more = data["items"], data["page"], data["total"], data["more"]
    if (not isinstance(items, list) or not items or type(page) is not int or page < 1
            or type(total) is not int or type(more) is not bool):
        return []
    # 末页可能比前几页短。首尾同页时，当前条目数才必须等于总数。
    if total < page * len(items) + int(more) or (page == 1 and not more and total != len(items)):
        return []
    parts = []
    for item in items:
        row = _shared_item(item, instance)
        parts.append({"record": row} if row else {"result": {**data, "items": [item]}})
    return parts if any("record" in part for part in parts) else []
