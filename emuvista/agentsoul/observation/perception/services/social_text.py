"""Social 工具输出的文本通知。只接受各行都能确定归属的完整模板。"""

import re
from datetime import datetime


_ID = r"[0-9]{1,20}"
_TYPE = r"(?P<type>mention|like|boost|follow)"
_FROM = r"(?P<from>@[a-zA-Z0-9_]+(?:@[a-zA-Z0-9.-]+)?)"
_TIME = r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9:.]+(?:Z|[+-][0-9]{2}:[0-9]{2})"

# 通知编号和帖子编号分开。无正文的关注通知可能在行尾留下空列。
_NUMBERED = re.compile(
    rf"(?P<id>{_ID}) {_TYPE} (?P<at>{_TIME}) {_FROM}"
    rf"(?: (?P<post_id>{_ID})(?: (?:\| )?(?P<text>.+))?)?[ \t]*")
_TIMED = re.compile(
    rf"{_TYPE} {_FROM} (?P<at>{_TIME})(?: \| post (?P<post_id>{_ID}))?(?: \| (?P<text>.+))?")


def parse_notifications(text: str) -> list[dict]:
    """还原事件字段及可见的帖子预览。遇到混排或缺失边界时让调用方保留整段。"""
    if not isinstance(text, str):
        return []
    notifications = []
    lines = iter(text.splitlines())
    for line in lines:
        if not line.strip():
            continue
        match = _NUMBERED.fullmatch(line) or _TIMED.fullmatch(line)
        if not match:
            return []
        item = {k: v for k, v in match.groupdict().items() if v is not None}
        try:
            datetime.fromisoformat(item["at"].replace("Z", "+00:00"))
        except ValueError:
            return []

        if item["type"] == "follow":
            if "post_id" in item or "text" in item:
                return []
        else:
            if match.re is _NUMBERED and "post_id" not in item:
                return []
            body = item.get("text")
            if body is None:
                body = next(lines, "")
                if match.re is _NUMBERED and not body.startswith((" ", "\t")):
                    return []
                body = body.lstrip()
                if body.startswith(("{", "[", "---", "===")):
                    return []
                if _NUMBERED.fullmatch(body) or _TIMED.fullmatch(body):
                    return []
            if not body.strip() or body.strip() == "|" or ("post_id" not in item and body.startswith("post ")):
                return []
            item.update(text=body, preview=True)
        notifications.append(item)
    return notifications
