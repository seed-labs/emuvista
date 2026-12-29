"""DSH 的单条日程变更与批量提醒。只记录可见事实，不执行提醒内容或推算后续日期。"""

import json
from datetime import datetime


# 宿主把这四种工具作为独立名称传入，其他服务的下划线名称不拆分。
TOOLS = {"schedule_create": "create", "schedule_edit": "edit",
         "schedule_list": "list", "schedule_view": "view"}
_FIELDS = {"id", "kind", "title", "prompt", "rrule", "scheduledAt",
           "target", "status", "updatedAt", "scheduledAtLocal"}
_HEADER = "[SCHEDULE REMINDER BATCH]\nThis is a scheduled message from the user\nreminders_json: "


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _timestamp(value):
    if not _text(value):
        return None
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return stamp if stamp.tzinfo else None


def change_record(data, tool: str) -> dict | None:
    """创建、编辑的反馈时间取 updatedAt；未来计划时间与重复规则只作属性。"""
    action = TOOLS.get(tool)
    if action not in ("create", "edit") or not isinstance(data, dict) or data.keys() != _FIELDS:
        return None
    if data["kind"] != "rrule" or data["status"] != "active":
        return None
    if not all(_text(data[k]) for k in ("id", "title", "prompt", "rrule")):
        return None
    target = data["target"]
    if (not isinstance(target, dict) or target.keys() != {"kind", "sessionId"}
            or target["kind"] != "session" or not _text(target["sessionId"])):
        return None
    scheduled = _timestamp(data["scheduledAt"])
    local = _timestamp(data["scheduledAtLocal"])
    if scheduled is None or scheduled != local or _timestamp(data["updatedAt"]) is None:
        return None

    details = {"action": action, "schedule_id": data["id"], "title": data["title"],
               "status": data["status"], "scheduled_at": data["scheduledAt"], "rrule": data["rrule"]}
    if local.utcoffset() != scheduled.utcoffset():
        details["scheduled_at_local"] = data["scheduledAtLocal"]
    return {"source": "schedule", "origin": "observation", "type": "feedback",
            "time": data["updatedAt"], "persons": [], "content": data["prompt"], "details": details}


def reminder_parts(text, decoder: json.JSONDecoder) -> list[dict]:
    """一项提醒一个 event。只拆完整数组，未知成员带原始通知格式单独兜底。"""
    if not isinstance(text, str):
        return []
    body = text.replace("\r\n", "\n")
    if not body.startswith(_HEADER):
        return []
    try:
        items = decoder.decode(body[len(_HEADER):])
    except (ValueError, RecursionError):
        return []
    if not isinstance(items, list) or not items:
        return []

    parts = []
    for item in items:
        if (isinstance(item, dict) and item.keys() == {"schedule_id", "occurrence_at", "reminder_prompt"}
                and _text(item["schedule_id"]) and _text(item["reminder_prompt"])
                and _timestamp(item["occurrence_at"]) is not None):
            parts.append({"record": {
                "source": "schedule", "origin": "observation", "type": "event", "persons": [],
                "time": item["occurrence_at"], "content": item["reminder_prompt"],
                "details": {"action": "reminder", "schedule_id": item["schedule_id"]},
            }})
        else:
            original = {"source": "schedule", "text": _HEADER + json.dumps([item], ensure_ascii=False)}
            parts.append({"tool": "schedule", "origin": "notification", "result": original})
    return parts if any("record" in part for part in parts) else []
