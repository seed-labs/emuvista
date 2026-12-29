"""提取 Social 服务明确给出的帖子。通知引用同一套单帖映射。"""

import re
from datetime import datetime


_BASE = {"id", "author", "posted", "text"}
_COUNTS = {"replies", "boosts", "likes", "attachments"}
_FLAGS = {"liked", "boosted"}
_EXTRA = {"name", "reply_to", "boosted_by", "visibility", "content_warning"}
_FIELDS = _BASE | _COUNTS | _FLAGS | _EXTRA
_SUMMARY = _BASE | {"name", "replies", "boosts", "likes"}
_ID = re.compile(r"[0-9]{1,20}")
_ACCOUNT = re.compile(r"@[^\s@]+(?:@[^\s@]+)?")


def _matches(pattern, value) -> bool:
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def post_record(post) -> dict | None:
    """映射一条结构化帖子。names 交给本地身份映射，不进入最终七字段。"""
    if not isinstance(post, dict) or not _BASE <= post.keys() <= _FIELDS:
        return None
    if not _matches(_ID, post["id"]) or not _matches(_ACCOUNT, post["author"]):
        return None
    if "reply_to" in post and not _matches(_ID, post["reply_to"]):
        return None
    if "boosted_by" in post and not _matches(_ACCOUNT, post["boosted_by"]):
        return None
    for key in ("name", "visibility", "content_warning", "posted"):
        if key in post and (not isinstance(post[key], str) or not post[key].strip()):
            return None
    try:
        datetime.fromisoformat(post["posted"].replace("Z", "+00:00"))
    except ValueError:
        return None
    if any(type(post[k]) is not int or post[k] < 0 for k in _COUNTS & post.keys()):
        return None
    if any(type(post[k]) is not bool for k in _FLAGS & post.keys()):
        return None
    text = post["text"]
    if text is not None and not isinstance(text, str):
        return None
    if not (text or "").strip() and not post.get("attachments"):
        return None

    author = post["author"]
    persons = [author]
    if "boosted_by" in post and post["boosted_by"] != author:
        persons.append(post["boosted_by"])
    details = {"post_id": post["id"], "author": author}
    details.update((k, v) for k, v in post.items() if k not in _BASE and k != "name")
    row = {"source": "social", "origin": "observation", "type": "message",
           "time": post["posted"], "persons": persons, "content": text, "details": details}
    if "name" in post:
        row["names"] = {author: post["name"]}
    return row


def text_posts(output: str) -> list[dict]:
    """识别有编号、时间、账号的整段文本预览。边界不清时整段交回通用入口。"""
    lines = iter(output.splitlines())
    rows = []
    for line in lines:
        if line == "===":
            return rows if next(lines, None) is None else []
        header, separator, body = line.partition(" | ")
        fields = header.split()
        if len(fields) != 3:
            return []
        # 预览有单行、正文缩进和分隔线三种明确边界。无标识的续行不猜归属。
        first, second, third = fields
        if first.startswith("@"):
            author, posted, identifier = fields
            body = next(lines, "")
            if separator or next(lines, None) != "---":
                return []
        else:
            identifier = first
            author, posted = (second, third) if second.startswith("@") else (third, second)
            if not separator:
                body = next(lines, "")
                if not body.startswith((" ", "\t")):
                    return []
                body = body.lstrip(" \t")
        row = post_record({"id": identifier, "author": author, "posted": posted, "text": body})
        if not row:
            return []
        row["details"]["preview"] = True
        rows.append({"record": row})
    return rows


def extract_reaction(data) -> list[dict]:
    """点赞和转发共用同一种回执。只记录返回的本人状态和总数。"""
    if not isinstance(data, dict) or not _matches(_ID, data.get("id")):
        return []
    for flag, count in (("liked", "likes"), ("boosted", "boosts")):
        if (data.keys() == {"id", flag, count} and type(data[flag]) is bool
                and type(data[count]) is int and data[count] >= 0):
            details = {"post_id": data["id"], flag: data[flag], count: data[count]}
            return [{"record": {"source": "social", "type": "feedback", "details": details}}]
    return []


def extract_posts(data, *, mixed_channel=False) -> list[dict]:
    """按原始边界返回本地 record 或待抽取的 result。空列表表示整段不匹配。"""
    if not isinstance(data, dict):
        return []
    # 复合命令只暴露首个工具名。跨渠道时要求完整的 Social summary，不能只凭 text 认领。
    def parse(post):
        if mixed_channel and (not isinstance(post, dict) or not _SUMMARY <= post.keys()):
            return None
        return post_record(post)

    single = parse(data)
    if single:
        return [{"record": single}]

    parts = []
    if data.keys() == {"post", "earlier", "replies"}:
        focus = parse(data["post"])
        if not focus or not isinstance(data["earlier"], list) or not isinstance(data["replies"], list):
            return []
        parts.append({"record": focus})
        for key in ("earlier", "replies"):
            for post in data[key]:
                row = parse(post)
                if row:
                    parts.append({"record": row})
                else:
                    parts.append({"result": {"post": {"id": data["post"]["id"]}, key: [post]}})
        return parts

    if not isinstance(data.get("posts"), list) or data.keys() - {"posts", "feed", "hashtag", "next_page"}:
        return []
    context = {k: data[k] for k in ("feed", "hashtag") if k in data}
    if any(not isinstance(v, str) or not v.strip() for v in context.values()):
        return []
    if not data["posts"] and context:
        return [{"record": {"source": "social", "type": "state", "details": {**context, "posts": []}}}]
    for post in data["posts"]:
        row = parse(post)
        if row:
            row["details"].update(context)
            parts.append({"record": row})
        else:
            parts.append({"result": {**context, "posts": [post]}})
    return parts if any("record" in part for part in parts) else []
