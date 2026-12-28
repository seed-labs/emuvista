"""EmuVista Email 高频回执和收件箱推送。预览、正文与发送确认分别保留。"""

import re
from email.utils import parsedate_to_datetime


_PAGE = {"folder", "total", "unreadCount", "messages", "nextBefore"}
_HEADERS = {"message", "from", "to", "subject", "date"}
_PREVIEW = _HEADERS | {"preview", "unread"}
_BODY = _HEADERS | {"folder", "body"}
_SENT = {"sent", "sender", "recipient", "subject", "savedToSent", "sentFolder"}
_ADDRESS = re.compile(r"[^\s,;<>@]+@[\w-]+(?:\.[\w-]+)*")
_DATE = re.compile(r"(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun), [0-9]{1,2} [A-Za-z]{3} [0-9]{4} "
                   r"[0-9]{2}:[0-9]{2}:[0-9]{2} [+-][0-9]{2}[0-5][0-9]")


def _address(value):
    return isinstance(value, str) and _ADDRESS.fullmatch(value) is not None


def _uid(value):
    return type(value) is int and 0 < value <= 4294967295


def _subject(value):
    return isinstance(value, str) and "\r" not in value and "\n" not in value


def _mail_date(value):
    # parsedate_to_datetime 也接受带多余尾部的字符串。只验证常用 Date 头并保留原时区写法。
    if not isinstance(value, str) or not _DATE.fullmatch(value):
        return False
    try:
        parsedate_to_datetime(value)
    except (ValueError, OverflowError):
        return False
    return True


def _row(kind, details, person=None, content=None, time=None):
    return {"source": "email", "origin": "observation", "time": time, "type": kind,
            "persons": [person] if person else [], "content": content, "details": details}


def email_preview(person, content) -> dict | None:
    """只接受与外层发件地址一致的完整推送。标题及预览均未转义，分隔符多义时不拆。"""
    if not _address(person) or not isinstance(content, str) or "\n" in content or "\r" in content:
        return None
    fields = content.split(" · ")
    if len(fields) != 4:
        return None
    header, sender, subject, text = fields
    match = re.fullmatch(r"\[email\] Inbox #([1-9][0-9]{0,9})", header)
    if not match or not _uid(int(match[1])) or sender != person or not subject.strip() or not text.strip():
        return None
    details = {"folder": "inbox", "message": int(match[1]), "from": sender,
               "subject": subject, "preview": True}
    return _row("message", details, sender, text)


def _message(item, *, preview):
    if not isinstance(item, dict) or item.keys() != (_PREVIEW if preview else _BODY):
        return None
    folder = "inbox" if preview else item["folder"]
    if folder not in ("inbox", "sent") or not _uid(item["message"]):
        return None
    if not _address(item["from"]) or not _address(item["to"]) or not _subject(item["subject"]):
        return None
    text = item["preview" if preview else "body"]
    stamp = item["date"]
    if not isinstance(text, str) or not text.strip() or not _mail_date(stamp):
        return None

    details = {"folder": folder, "message": item["message"], "from": item["from"],
               "to": item["to"], "subject": item["subject"], "preview": preview}
    if preview:
        if type(item["unread"]) is not bool:
            return None
        details["unread"] = item["unread"]
    # 保留两个原始地址，旧版单人交互入口只取对端。读到已发送的邮件仍是 observation。
    person = item["from"] if folder == "inbox" else item["to"]
    return _row("message", details, person, text, stamp)


def _inbox(data):
    items, total, unread = data["messages"], data["total"], data["unreadCount"]
    if data["folder"] != "inbox" or not isinstance(items, list):
        return []
    if type(total) is not int or type(unread) is not int or not 0 <= unread <= total or len(items) > total:
        return []
    if data["nextBefore"] is not None and not _uid(data["nextBefore"]):
        return []

    # 查询可带筛选和分页。总数只描述这次查询，不展开为本页之外的邮件。
    counts = {"folder": "inbox", "scope": "query", "total": total, "unreadCount": unread,
              "nextBefore": data["nextBefore"]}
    if not items:
        counts["messages"] = []
        return [{"record": _row("state", counts)}]
    parts = [{"record": _row("state", counts)}]
    seen_count = unread_count = 0
    for item in items:
        row = _message(item, preview=True)
        if row:
            if item["unread"]:
                unread_count += 1
            else:
                seen_count += 1
            parts.append({"record": row})
        else:
            parts.append({"result": {"folder": "inbox", "messages": [item]}})
    if not (seen_count or unread_count) or unread_count > unread or seen_count > total - unread:
        return []
    return parts


def extract_email(data, tool: str) -> list[dict]:
    """匹配通用层解包后的单个对象。search 与 inbox 同形，显式搜索交给模型。"""
    if not isinstance(data, dict) or tool == "email.search":
        return []
    if data.keys() == _PAGE:
        if not data["messages"] and tool.split(".", 1)[0] != "email":
            return []
        return _inbox(data)
    if data.keys() == _BODY:
        row = _message(data, preview=False)
        return [{"record": row}] if row else []
    if data.keys() == _SENT and data["sent"] is True and data["savedToSent"] is True:
        if not _address(data["sender"]) or not _address(data["recipient"]) or not _subject(data["subject"]):
            return []
        if not isinstance(data["sentFolder"], str) or not data["sentFolder"].strip():
            return []
        # send 和 reply 返回相同的 SMTP 接受与存档确认，没有正文、邮件时间或送达证明。
        details = {"from": data["sender"], "to": data["recipient"], "subject": data["subject"],
                   "sent": True, "savedToSent": True, "sentFolder": data["sentFolder"]}
        return [{"record": _row("feedback", details, data["recipient"])}]
    return []
