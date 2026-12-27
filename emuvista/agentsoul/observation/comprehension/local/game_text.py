"""只改写 Game 的已知展示模板。原始感知记录仍用于追踪。"""

import re

from ...perception.services.game import _valid_state


def _entry(text):
    if re.fullmatch(r"可进入：enter [^、｜\n]+(?:、enter [^、｜\n]+)*", text):
        return "可进入：" + text.removeprefix("可进入：enter ").replace("、enter ", "、")
    return text


def _offer(text):
    # 同名商品的购买参数可能是不同的代码，只删与展示名完全相同的参数。
    offer, _, code = text.rpartition(" · buy ")
    match = re.fullmatch(r"(.+) USD [0-9]+\.[0-9]{2}(?:（库存 [0-9]+）)?", offer)
    return offer if match and match[1] == code else text


def scene_text(body):
    """仅处理 look 的物品栏、房间出口和附近建筑。描述及对话里也可能出现命令。"""
    if body.startswith("当前房间："):
        prefix, marker, items = body.rpartition("\n室内物品：")
        if not marker:
            return body
        lines = items.split("\n")
        if lines[0].endswith(" 可用动作：buy 商品名"):
            lines[0] = lines[0].removesuffix(" 可用动作：buy 商品名") + "，可按商品名购买"
        for i, line in enumerate(lines):
            if line.startswith("在售商品："):
                offers = line.removeprefix("在售商品：").split("、")
                lines[i] = "在售商品：" + "、".join(map(_offer, offers))
            if line == "离开建筑：exit" and i:
                lines[i - 1] = _entry(lines[i - 1])
                lines[i] = "可离开建筑"
        return prefix + marker + "\n".join(lines)
    if body.startswith("当前地点：") and "\n周围 " in body:
        prefix, marker, nearby = body.partition("\n周围 ")
        lines = nearby.split("\n")
        for i, line in enumerate(lines):
            if line.startswith("建筑 · ") and "｜最近距离 " in line:
                lines[i] = "｜".join(map(_entry, line.split("｜")))
        return prefix + marker + "\n".join(lines)
    return body


def scene_addition(before, after):
    """同一场景原文完全复现、仅追加在场者和听众时，单独表达新增名单。"""
    original = before["content"]
    if (not original or not original.startswith(("当前房间：", "当前地点："))
            or not (after["content"] or "").startswith(original + "\n")
            or before["time"] or after["time"] or before["persons"]):
        return None
    details = after["details"].copy()
    if details.pop("action_status", None) != "success":
        return None
    lines = []
    for key, label in (("room_residents", "同室居民"), ("can_hear_you", "能听到你说话的人")):
        if key in details:
            lines.append(label + "：" + ("、".join(details.pop(key)) or "无"))
    if details == before["details"] and after["content"] == "\n".join([original, *lines]):
        return "，".join([original.split("\n", 1)[0], *lines]).replace("能听到你说话的人：", "能听到我说话的人：")
    return None


def denial_text(body):
    """已知拒绝原因和约束改为转述，未识别的反馈由调用方原样引用。"""
    if body == ("可用命令：look、rooms 建筑名、say 内容、listen、move 建筑名、move x y z、status、stop、"
                "enter 建筑名 [房间名]、exit、inspect 物品名、get 物品名、stand、inventory、eat 物品名。"):
        return ("可观察周围、查看房间目录、说话、听取发言、走向建筑或坐标、查询或停止步行、进入建筑或指定房间、"
                "离开建筑、查看或拾取物品、站起、查看背包和进食。")
    if body == "请用 enter 切换房间，或先用 exit 回到街道再移动。":
        return "可切换房间，或先离开建筑回到街道再移动。"
    match = re.fullmatch(r"用法：say 内容（单行，最多 ([0-9]+) 个字符）。", body)
    if match:
        return f"发言限单行，最多 {match[1]} 个字符。"
    if re.fullmatch(r"背包里没有可食用的 [^。\r\n]+。用 inventory 查看食物。", body):
        return body.removesuffix("用 inventory 查看食物。") + "可查看背包里的食物。"
    if re.fullmatch(r"找不到物品 [^。\r\n]+。请用 look 或 inventory 查看名称。", body):
        return body.removesuffix("请用 look 或 inventory 查看名称。") + "可在周围或背包中查看名称。"
    return None


def _estimate(value):
    if type(value) is float and value > 0 and round(value, 2) != value:
        return "不足 0.1" if value < 0.1 else f"约 {value:.1f}"
    return f" {value}"


def coordinates(point):
    """与 Game 的坐标表示一致，不四舍五入。"""
    return "(" + ", ".join(str(v).removesuffix(".0") for v in point) + ")"


def walk_text(walk):
    return (f"正以 {walk['speed']} 米/秒走向 {walk['target']}，剩余{_estimate(walk['remaining_distance'])} 米，"
            f"预计还需{_estimate(walk['remaining_seconds'])} 秒")


def walk_repeated(feedback, state) -> bool:
    """调用方已确认同一回执。按 Game 的显示规则逐字比对，有目的地名等额外内容就保留。"""
    if (feedback.get("type") != "feedback" or state.get("type") != "state"
            or feedback.get("details") != {"action_status": "walking"} or state.get("content")
            or feedback.get("time") != state.get("time")
            or any(r.get("source") != "game" or r.get("origin") != "observation" or r.get("persons")
                   for r in (feedback, state))):
        return False
    d = state.get("details", {})
    if (not isinstance(d, dict) or "walk" not in d or d.keys() - {"position", "walk", "heard"}
            or d.get("heard") or not _valid_state(dict(d, action_status="walking"))):
        return False
    walk = d["walk"]
    try:
        return feedback.get("content") == (
            f"正以 {walk['speed']:g} 米/秒走向 {coordinates(walk['target'])}，"
            f"剩余 {walk['remaining_distance']:.1f} 米，预计还需 {walk['remaining_seconds']:.1f} 秒。")
    except OverflowError:
        return False
