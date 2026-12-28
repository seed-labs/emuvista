"""将感知阶段确认的事实转成自然语言。无法完整表达时由理解流程处理原记录。"""

import re
from itertools import groupby

from .action_text import attempt_text, failure_text
from .game_text import coordinates, denial_text, scene_text, walk_text
from ...perception.input_processing import template_details


def format_speaker(person, aliases: dict) -> str:
    """按已知映射显示人物，未知账号保留原标识。仅在角色明确时使用 self。"""
    if person == "self":
        return "我"
    if not isinstance(person, str) or not person.strip():
        return "未知联系人"
    return aliases.get(person) or person


def _social(kind, body, d, aliases):
    if kind == "event" and d.keys() == {"action", "from", "to"} and d["to"] == "self":
        sender = d["from"]
        if body and template_details("social", "observation", body, sender) != d:
            return None
        who = format_speaker(sender, aliases)
        if d["action"] == "follow":
            return f"{who} 关注了我。"
        if d["action"] == "mention_or_reply":
            return f"{who} 在社交平台上提及或回复了我。"
    if body:
        return None
    if kind == "feedback":
        for flag, count, verb in (("liked", "likes", "点赞"), ("boosted", "boosts", "转发")):
            if d.keys() == {"post_id", flag, count} and type(d[flag]) is bool:
                status = "已" if d[flag] else "未"
                return f"我目前{status}{verb}帖子 {d['post_id']}，该帖共获 {d[count]} 次{verb}。"
    if kind == "state" and d == {"notifications": []}:
        return "这次查询没有返回社交通知。"
    if kind == "state" and d.get("posts") == [] and d.keys() <= {"posts", "feed", "hashtag"}:
        scope = " ".join(str(d[k]) for k in ("feed", "hashtag") if k in d)
        return f"社交平台本次查询 {scope} 没有返回帖子。"
    return None


def _chat(kind, body, d, persons, aliases):
    if kind == "event" and d == {"event": "notification_received"} and len(persons) == 1:
        # 只有完整的好友模板能把通知中的相关人物确定为行为人。
        match = re.fullmatch(r"\[chat\] (?:([^@\r\n]+) )?@(\S+) (accepted your|sent you a) friend request\.", body or "")
        if match and match[2] == persons[0]:
            label, account, action = match.groups()
            who = aliases.get(account) or (f"{label} @{account}" if label else account)
            return f"{who} 接受了我的好友申请。" if action == "accepted your" else f"{who} 向我发来了好友申请。"
    if kind != "state" or not {"page", "more"} <= d.keys():
        return None
    if d.keys() == {"conversations", "page", "more"} and d["conversations"] == []:
        what = "会话"
        if body == "No conversations on this page. Try page 1 or check contacts.":
            body = None
    elif d.get("messages") == [] and d.keys() - {"remark"} == {"messages", "page", "more", "contact"}:
        remark = f"（备注 {d['remark']}）" if d.get("remark") else ""
        what = f"与 {format_speaker(d['contact'], aliases)}{remark} 的消息"
        if body == "No messages on this page. Start with page 1 for the latest messages.":
            body = None
    else:
        return None
    more = "，还有下一页" if d["more"] else ""
    return f"聊天第 {d['page']} 页没有{what}{more}。" + (body or "")


def _email(kind, d):
    if kind == "feedback" and d.keys() == {"from", "to", "subject", "sent", "savedToSent", "sentFolder"}:
        if d["sent"] is True and d["savedToSent"] is True:
            subject = d["subject"] or "无主题"
            return f"邮件服务确认 {d['from']} 已向 {d['to']} 发送《{subject}》，并保存到 {d['sentFolder']}。"
    if (kind == "state" and d.get("scope") == "query" and d.get("messages", []) == []
            and d.keys() - {"messages"} == {"folder", "scope", "total", "unreadCount", "nextBefore"}):
        count = f"邮箱 {d['folder']} 本次查询共 {d['total']} 封邮件，未读 {d['unreadCount']} 封。"
        return count + ("本页为空。" if "messages" in d else "")
    return None


def _cloud(kind, d, aliases):
    if kind == "feedback" and d.get("action") == "download" and d.keys() == {
            "action", "instance", "path", "local_path", "bytes"}:
        return f"{d['instance']} 的 {d['path']} 已下载至 {d['local_path']}（{d['bytes']} 字节）。"
    notice = kind == "event" and d.keys() == {"action", "from", "to", "path", "permission"} and d["action"] == "share"
    item = kind == "state" and d.keys() == {"instance", "from", "to", "path", "permission", "item_type"}
    if not (notice or item) or d["to"] != "self" or d["permission"] not in ("read", "edit"):
        return None
    sender = format_speaker(d["from"], aliases)
    access = "只读" if d["permission"] == "read" else "可编辑"
    if notice:
        return f"{sender} 向我共享了 {d['path']}（{access}）。"
    if d["item_type"] in ("file", "folder"):
        name = "文件夹" if d["item_type"] == "folder" else "文件"
        return f"{d['instance']} 显示 {sender} 与我共享的{name} {d['path']}（{access}）。"
    return None


_SCENE = {"action_status", "position", "building_id", "building_name", "room_id", "room_name",
          "room_kind", "history", "heard", "room_residents", "can_hear_you", "walk"}


def _game(kind, body, d):
    if kind == "feedback" and d.keys() == {"action_status"}:
        status = d["action_status"]
        if status == "completed" and not body:
            return "游戏操作已完成。"
        if body and status in ("completed", "denied", "unchanged", "walking", "arrived"):
            if status == "denied" and (reason := denial_text(body)):
                return f"游戏操作被拒绝。{reason}"
            label = "游戏操作被拒绝" if status == "denied" else "游戏反馈"
            return f"{label}：“{body}”"
    if kind == "feedback" and d.get("action_status") == "completed" and d.keys() == {
            "action_status", "order", "amountMinor", "currency", "owner", "product"}:
        # 标准记录也可由外部直接提供。只把与原文一致的订单交给本地合计。
        amount = d["amountMinor"]
        if (type(d["order"]) is not int or d["order"] <= 0 or type(amount) is not int or amount < 0
                or d["currency"] != "USD" or not isinstance(d["owner"], str) or not d["owner"].strip()
                or not isinstance(d["product"], str) or not d["product"].strip()):
            return None
        if body == f"已支付 USD {amount // 100}.{amount % 100:02d}，{d['product']}已放入背包。":
            return f"{d['owner']} 的订单 {d['order']}，{body}"
        return None
    if (kind != "state" or not isinstance(d.get("position"), list) or d.keys() - _SCENE
            or d.get("action_status", "success") != "success" or d.get("heard")):
        return None
    # 环境快照只表示读取时的位置。保留原场景中的商品、库存和在场者。
    parts = []
    if "room_name" in d and "building_name" in d and not (body or "").startswith("当前房间："):
        parts.append(f"我在{d['building_name']}的{d['room_name']}")
    if not body or f"\n坐标 {coordinates(d['position'])} " not in body:
        parts.append(f"当前坐标 {d['position']}")
    if "walk" in d:
        walk = d["walk"]
        if not isinstance(walk, dict) or walk.keys() != {"speed", "target", "remaining_distance", "remaining_seconds"}:
            return None
        parts.append(walk_text(walk))
    if body:
        parts.append(scene_text(body))
    for key, label in (("room_residents", "同室居民"), ("can_hear_you", "能听到你说话的人")):
        if key in d:
            people = d[key]
            if not isinstance(people, list) or not all(isinstance(p, str) for p in people):
                return None
            line = label + "：" + ("、".join(people) or "无")
            if line not in (body or "").splitlines():
                parts.append(line.replace("能听到你说话的人：", "能听到我说话的人：", 1))
    if not d.get("history") and d.get("heard") == []:
        parts.append("本次未听到发言")
    return ("读取历史发言时，" if d.get("history") else "") + "，".join(parts)


def render_fact(record: dict, aliases: dict, *, tool=None) -> str | None:
    """只转换已知的完整事实，保留消息、日程正文和不确定结构交给理解流程。"""
    source, kind = record["source"], record.get("type")
    body, d = record.get("content"), record.get("details", {})
    people = record.get("persons", [])
    if record["origin"] == "action":
        if kind is None and body and not people and d == template_details(source, "action", body) and "action" in d:
            return attempt_text(body.removeprefix("尝试执行 ")) + "。"
        return None
    if kind == "feedback" and not people:
        if failure := failure_text(source, body, d, tool):
            return failure
    if source == "social":
        return _social(kind, body, d, aliases)
    if source == "chat":
        return _chat(kind, body, d, people, aliases)
    if source == "game":
        return _game(kind, body, d)
    if body:
        return None
    if source == "payment" and kind == "event" and d.get("action") == "paid" and d.keys() == {
            "action", "amount", "currency", "order_id", "merchant", "to"}:
        return (f"支付通知显示，{d['merchant']} 的订单 {d['order_id']} 已付款，"
                f"收款方为 {d['to']}，金额 {d['amount']} {d['currency']}。")
    if source == "cloud":
        return _cloud(kind, d, aliases)
    if source == "email":
        return _email(kind, d)
    return None


def purchase_groups(batch, rows, local):
    """合计同一回执、同一钱包中连续且已核对的不同订单。避免跨行为或重复计费。"""
    def wallet(p):
        if p not in local:
            return None
        row = rows[p]
        if row["source"] == "game" and row.get("type") == "feedback" and not row["time"]:
            d = row.get("details", {})
            if "order" in d:
                return d["owner"]  # 本地订单已由 _game 核对金额、币种及原文
        return None

    def price(cents):
        return f"{cents // 100}.{cents % 100:02d}"

    for route in batch.routes:
        if route.get("tool") != "game.command" or route["record_count"] < 2:
            continue
        start = route["record_start"] + 1
        refs = [f"P{i}" for i in range(start, start + route["record_count"])]
        for owner, group in groupby(refs, wallet):
            orders = list(group)
            if not owner or len(orders) < 2:
                continue
            details = [rows[p]["details"] for p in orders]
            if len({d["order"] for d in details}) != len(details):
                continue
            total = sum(d["amountMinor"] for d in details)
            items = "、".join(f"{d['product']}（订单 {d['order']}，{price(d['amountMinor'])} 美元）"
                             for d in details)
            text = f"我看到 {owner} 的购物回执，{items}，共支付 {price(total)} 美元，商品已放入背包。"
            # 只有紧随本批购买返回的背包快照才能一起展示，不把其他场景或后续操作并入。
            if orders == refs[:-1] and refs[-1] in local:
                last = rows[refs[-1]]
                if (last["source"] == "game" and last.get("type") == "state"
                        and (last["content"] or "").startswith("背包：")):
                    orders.append(refs[-1])
                    text += local[refs[-1]]
            yield orders, text
