"""本轮信息组织。只建立可追溯的分组和方向引用，保留记录原文与先后顺序。"""

from collections import defaultdict


def context_key(source: str, data) -> dict | None:
    """只对提取器已确认的独立对象标记边界。相邻同名页也不跨页拼接。"""
    if not isinstance(data, dict):
        return None
    if source == "chat" and "messages" in data:
        return {"source": source, "contact": data["contact"]["username"]}
    if source == "game" and data.get("heard"):
        return {"source": source, "kind": "hearing"}
    if source == "email" and "messages" in data:
        return {"source": source, "folder": data["folder"], "scope": "query"}
    if source == "social" and "posts" in data and ("feed" in data or "hashtag" in data):
        return {"source": source, **{k: data[k] for k in ("feed", "hashtag") if k in data}}
    return None


def _ref(index):
    return f"P{index + 1}"


def _group(batch, relation, key, indices, **details):
    if len(indices) < 2:
        return None
    gid = f"G{len(batch.groups) + 1}"
    group = {"group_id": gid, "relation": relation, "key": key,
             "members": [_ref(i) for i in indices]}
    if details:
        group["details"] = details
    batch.groups.append(group)
    return gid


def _context(batch, start, end, key):
    source = key["source"]
    members = []
    snapshot = None
    for i in range(start, end):
        row = batch.records[i]
        if row["source"] != source:
            continue
        # Game 和 Email 的提取器在列表成员之前给出本次读取的状态。
        if source in ("game", "email") and row.get("type") == "state" and snapshot is None:
            snapshot = row["details"]
            members.append(i)
        elif row.get("type") == "message":
            members.append(i)
    if source == "game":
        # 环境状态是读取时的快照，不能证明发言发生在这个位置。
        history = (snapshot or {}).get("history") is True
        _group(batch, "context", key, members, history=history, position_scope="at_read")
    else:
        _group(batch, "context", key, members)


def _identifier(value):
    return ((isinstance(value, str) and bool(value) and value == value.strip())
            or (type(value) is int and value > 0))


def _file_contexts(batch, indices):
    """同一回执的共享文件与下载路径可共享背景，路径不能证明版本或对象身份。"""
    files = defaultdict(list)
    for i in indices:
        row = batch.records[i]
        d = row.get("details", {})
        if (row["source"] == "cloud" and _identifier(d.get("instance")) and _identifier(d.get("path"))
                and (d.get("item_type") == "file" or d.get("action") == "download")):
            files[d["instance"], d["path"]].append(i)
    for (instance, path), members in files.items():
        if sum(batch.records[i]["details"].get("item_type") == "file" for i in members) == 1:
            _group(batch, "context", {"source": "cloud", "instance": instance, "path": path}, members)


def _scoped_key(row, fields):
    d = row.get("details", {})
    scope = {k: d[k] for k in ("instance", "account", "account_id", "mailbox") if k in d}
    key = {"source": row["source"], **scope, **{k: d.get(k) for k in fields}}
    return key if all(_identifier(v) for v in key.values()) else None


def _conversations(batch, contexts):
    """已有明确分段的原始页保持独立。标准消息还可以直接声明会话编号。"""
    segmented = {i for start, end, _ in contexts for i in range(start, end)}
    conversations = defaultdict(list)
    for i, row in enumerate(batch.records):
        if i in segmented or row["origin"] != "observation" or row.get("type") != "message":
            continue
        d = row.get("details", {})
        if "conversation_id" in d:
            field = "conversation_id"
        elif row["source"] == "chat" and "group_id" in d:
            field = "group_id"
        else:
            continue
        key = _scoped_key(row, (field,))
        if key and row["source"] != "unknown":
            conversations[tuple(key.items())].append(i)
    for items, indices in conversations.items():
        _group(batch, "context", dict(items), indices)


def _object_key(row):
    """不同类型的编号分开解释。缺失、复合值或未经确认的编号不参与匹配。"""
    if row["origin"] == "action":
        return None
    source = row["source"]
    if source == "social":
        fields = ("post_id",)
    elif source == "email":
        fields = ("folder", "message")
    elif source == "schedule":
        fields = ("schedule_id",)
    elif source == "game":
        fields = ("owner", "order")
    elif source == "payment":
        # 收款显示名不是稳定的商户编号。不能仅按订单数字跨 Game 和 Payment 配对。
        fields = ("merchant_id", "order_id")
    elif source == "cloud":
        fields = ("instance", "file_id")
    elif source == "chat":
        fields = ("conversation_id", "message_id")
    else:
        return None
    return _scoped_key(row, fields)


def _consistent(source, rows):
    """同号资料出现明确矛盾时宁可分开。浏览量、未读状态等可变属性不参与判断。"""
    fields = {"email": ("from", "to"), "game": ("currency", "amountMinor"),
              "payment": ("currency", "amount")}.get(source, ())
    known = {}
    for row in rows:
        d = row.get("details", {})
        if source == "social":
            author = d.get("author", d.get("post_author"))
            if author is not None and known.setdefault("author", author) != author:
                return False
        for field in fields:
            if field in d and known.setdefault(field, d[field]) != d[field]:
                return False
    return True


def _objects_and_replies(batch):
    buckets = defaultdict(list)
    for i, row in enumerate(batch.records):
        key = _object_key(row)
        if key:
            buckets[tuple(key.items())].append(i)

    # 同帖可出现在通知、时间线和单帖读取中。引用指向帖子，不指向某一次点赞。
    posts, replies = {}, []
    for items, indices in buckets.items():
        key = dict(items)
        rows = [batch.records[i] for i in indices]
        if not _consistent(key["source"], rows):
            continue
        gid = _group(batch, "same_object", key, indices)
        if key["source"] != "social":
            continue
        visible = [r for r in rows if r["content"] and
                   (r.get("type") == "message" or r.get("details", {}).get("content_source") == "post")]
        if not visible:
            continue
        target = gid or _ref(indices[0])
        posts[items] = target
        parents = {r["details"]["reply_to"] for r in visible if _identifier(r["details"].get("reply_to"))}
        if len(parents) == 1:
            parent = {**key, "post_id": parents.pop()}
            replies.append((target, tuple(parent.items())))

    for child, parent in replies:
        if parent in posts and posts[parent] != child:
            batch.links.append({"from": child, "to": posts[parent], "relation": "reply_to"})


def _action_ref(inputs, routes, n):
    """DSH 展开后只保留相邻的尝试与回执。普通相邻记录没有这个约定。"""
    tool = routes[n].get("tool")
    if not n or not tool or "failed" not in routes[n]:
        return None
    expected = {"source": tool.split(".", 1)[0], "person": "self", "origin": "previous_actions",
                "content": f"尝试执行 {tool}"}
    if inputs[n - 1] != expected or routes[n - 1]["record_count"] != 1:
        return None
    return routes[n - 1]["record_start"]


def organize(batch, inputs, contexts, uncertain):
    """组织本轮引用。无正文回执只在路由中记录与行动的配对，不虚构结果记录。"""
    for start, end, key in contexts:
        _context(batch, start, end, key)
    _conversations(batch, contexts)
    for n, route in enumerate(batch.routes):
        start = route["record_start"]
        indices = range(start, start + route["record_count"])
        if route.get("tool") == "cloud.shared_with_me":
            _file_contexts(batch, indices)
        action = _action_ref(inputs, batch.routes, n)
        if action is None:
            continue
        if route.get("no_output") and not route["record_count"]:
            route["action_ref"] = _ref(action)
        source = batch.records[action]["source"]
        for i in indices:
            if i not in uncertain and batch.records[i]["source"] == source:
                batch.links.append({"from": _ref(i), "to": _ref(action), "relation": "result_of"})
    _objects_and_replies(batch)
