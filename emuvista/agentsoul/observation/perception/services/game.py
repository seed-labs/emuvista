"""EmuVista Game 的单段回执。只处理可确认的业务边界，不维护跨轮状态。"""

import re
from copy import deepcopy
from math import isfinite


_BASE = {"action_status", "result"}
_ROOM = {"building_id", "building_name", "room_id", "room_name", "room_kind"}
_WORLD = _BASE | _ROOM | {"position", "walk", "heard"}
_WALK = {"target", "speed", "remaining_distance", "remaining_seconds"}
_ORDER = _BASE | {"order", "amountMinor", "owner"}
_HISTORY = "最近听到的对话："
_SILENCE = "还没有听到其他人说话。"


def _record(kind, content, details, persons=None):
    return {"record": {"source": "game", "origin": "observation", "time": None,
                       "type": kind, "persons": persons or [], "content": content,
                       "details": details}}


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _number(value):
    return type(value) is int or (type(value) is float and isfinite(value))


def _point(value):
    return isinstance(value, list) and len(value) == 3 and all(map(_number, value))


def _valid_state(data):
    if not _point(data.get("position")) or not isinstance(data.get("heard", []), list):
        return False
    if _ROOM & data.keys():
        if not all(_text(data.get(k)) for k in _ROOM) or data["room_kind"] not in ("virtual", "spatial"):
            return False
    if "walk" not in data:
        return data["action_status"] != "walking"
    walk = data["walk"]
    return (data["action_status"] != "arrived" and isinstance(walk, dict) and walk.keys() == _WALK
            and _point(walk["target"]) and _number(walk["speed"]) and walk["speed"] > 0
            and all(_number(walk[k]) and walk[k] >= 0 for k in ("remaining_distance", "remaining_seconds")))


def _purchase(data):
    """Shop 已确认的订单。owner 是使用当前钱包的买家，不能把它填成交易对方。"""
    order, amount = data["order"], data["amountMinor"]
    if (data["action_status"] != "completed" or type(order) is not int or order <= 0
            or type(amount) is not int or amount < 0 or not _text(data["owner"])):
        return []
    match = re.fullmatch(r"已支付 USD ([0-9]{1,18})\.([0-9]{2})，(.+)已放入背包。", data["result"])
    if not match or int(match[1] + match[2]) != amount or not _text(match[3]):
        return []
    details = {"action_status": data["action_status"], "order": order, "amountMinor": amount,
               "currency": "USD", "owner": data["owner"], "product": match[3]}
    return [_record("feedback", data["result"], details)]


def _echo_matches(result, heard):
    """listen 按顺序复述整个队列。任何多余、缺失或改写的文字都不能消去。"""
    if not heard:
        return result == _SILENCE
    if not all(isinstance(m, dict) and _text(m.get("name")) and _text(m.get("text")) for m in heard):
        return False
    return result == _HISTORY + "\n" + "\n".join(f"{m['name']}：“{m['text']}”" for m in heard)


def _speech(item, history):
    if (not isinstance(item, dict) or item.keys() != {"id", "name", "text"}
            or not all(map(_text, item.values())) or item["name"] != item["name"].strip()):
        return {"result": {"heard": [item]}}
    # Player.hear 收到的是 speaker_id。同一个人说几次就交付几条。
    details = {"modality": "hearing", "from": item["name"], "speaker_id": item["id"]}
    if history:
        details["history"] = True
    return _record("message", item["text"], details, [item["name"]])


def _scene(content, details):
    """仅识别 look 由服务器追加的末尾名单。两种关系都不能证明发生了对话。"""
    people = []
    if content and content.startswith(("当前地点：", "当前房间：")):
        lines = content.splitlines()
        labels = [("能听到你说话的人：", "can_hear_you")]
        if content.startswith("当前房间："):
            labels.insert(0, ("同室居民：", "room_residents"))
        tail = lines[-len(labels):]
        if len(tail) == len(labels) and all(s.startswith(k) for s, (k, _) in zip(tail, labels)):
            for line, (prefix, key) in zip(tail, labels):
                value = line[len(prefix):]
                names = [] if value == "无" else value.split("、")
                if any(not _text(name) or name != name.strip() for name in names):
                    return None
                details[key] = names
                people.extend(names)
    return _record("state", content, details, list(dict.fromkeys(people)))


def _world(data, game_tool):
    status, result = data["action_status"], data["result"]
    if status not in ("success", "completed", "denied", "unchanged", "walking", "arrived"):
        return []
    if not _valid_state(data):
        return []
    said = status == "completed" and re.fullmatch(r"你说：“.+”", result)
    # 复合命令只暴露首个工具名。跨渠道时仅接受有 Game 特征的回执。
    heard = data.get("heard", [])
    history = result.startswith(_HISTORY) or result == _SILENCE
    if not game_tool and not (said or "building_id" in data or "walk" in data or history):
        return []

    state = {k: deepcopy(v) for k, v in data.items() if k not in _BASE and k != "heard"}
    if "heard" in data and not heard:
        state["heard"] = []
    parts = []
    scene = None
    if history:
        if status != "success" or "heard" not in data or not _echo_matches(result, heard):
            return []
        state.update(action_status=status, history=True)
        scene = None if heard else result
    elif status == "success":
        if not result.startswith(("当前地点：", "当前房间：", "背包：")):
            return []
        state["action_status"] = status
        scene = result
    else:
        feedback = {"action_status": status}
        if said:
            feedback["from"] = "self"
        # enter 在结果首行后附带 look，exit 可能只返回室外场景。
        first, _, rest = result.partition("\n")
        if (status in ("completed", "unchanged") and first.startswith(("已进入", "你已在"))
                and rest.startswith("当前房间：")):
            result, scene = first, rest
        elif status == "completed" and result.startswith("当前地点："):
            result, scene = None, result
        parts.append(_record("feedback", result, feedback))
    snapshot = _scene(scene, state)
    if not snapshot:
        return []
    return [*parts, snapshot, *(_speech(item, history) for item in heard)]


def extract_game(data, tool: str) -> list[dict]:
    """只接管结构化场景与订单。文本、混排和未知结构返回 []，整段交回通用路由。"""
    if not isinstance(data, dict) or not _BASE <= data.keys() or not _text(data["result"]):
        return []
    if data.keys() == _ORDER:
        return _purchase(data)
    if data.keys() <= _WORLD:
        return _world(data, tool.split(".", 1)[0] == "game")
    return []
