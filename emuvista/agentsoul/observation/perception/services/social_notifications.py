"""Social 通知。分清通知行为人、被引用帖的作者及两者各自的时间。"""

from datetime import datetime

from .social import _ACCOUNT, _ID, _matches, post_record
from .social_text import parse_notifications


def push_details(person, content) -> dict:
    """只匹配宿主给出的整条通知，正文账号必须与外层 person 一致。"""
    if not _matches(_ACCOUNT, person) or not isinstance(content, str):
        return {}
    text = content.removeprefix("[social] ")
    if text == f"{person} mentioned you or replied to you on the social network.":
        action = "mention_or_reply"
    elif text == f"{person} started following you on the social network.":
        action = "follow"
    else:
        return {}
    return {"action": action, "from": person, "to": "self"}


def _notification(item, *, preview=False) -> dict | None:
    if not isinstance(item, dict) or not _matches(_ACCOUNT, item.get("from")):
        return None
    action, actor = item.get("type"), item["from"]
    if action not in ("follow", "mention", "like", "boost"):
        return None
    if "id" in item and not _matches(_ID, item["id"]):
        return None
    if not preview:
        if not item.keys() <= {"id", "type", "from", "at", "post"}:
            return None
        stamp = item.get("at")
        if not isinstance(stamp, str):
            return None
        try:
            datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        except ValueError:
            return None

    details = {"action": action, "from": actor}
    if action in ("follow", "mention"):
        details["to"] = "self"
    row = {"source": "social", "origin": "observation", "type": "event",
           "time": item.get("at"), "persons": [actor], "content": None, "details": details}
    if "post" in item:
        post = post_record(item["post"])
        if action == "follow" or not post:
            return None
        # 正文只出现一次。点赞人和转发人不一定是这段话的作者。
        row["persons"].extend(p for p in post["persons"] if p != actor)
        row["content"] = post["content"]
        if "names" in post:
            row["names"] = post["names"]
        details.update(post["details"])
        details["post_author"] = details.pop("author")
        details["posted"] = post["time"]
        details["content_source"] = "post"
    elif preview and "text" in item:
        row["content"] = item["text"]
        details.update(content_source="post", preview=True)
        if "post_id" in item:
            details["post_id"] = item["post_id"]

    part = {"record": row}
    if "id" in item:
        part["notification_id"] = item["id"]
    return part


def extract_notifications(data, tool: str) -> list[dict]:
    """一条通知对应一个事件。未知变体只回退该条，不拆开引用的帖子。"""
    preview = isinstance(data, str)
    if preview:
        if tool != "social.notifications":
            return []
        items = parse_notifications(data)
        if not items:
            return []
    elif isinstance(data, dict) and data.keys() == {"notifications"} and isinstance(data["notifications"], list):
        items = data["notifications"]
        if not items:
            return [{"record": {"source": "social", "type": "state", "details": {"notifications": []}}}]
    else:
        return []

    parts = []
    for item in items:
        part = _notification(item, preview=preview)
        if part is None:
            if preview:
                return []
            part = {"result": {"notifications": [item]}}
        parts.append(part)
    return parts if any("record" in part for part in parts) else []
