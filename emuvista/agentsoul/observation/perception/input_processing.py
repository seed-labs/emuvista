"""识别直接记录、通知和工具返回。按明确的 JSON 边界拆分回执，保留未知片段。"""

import json
import re

from ...common.events import require_text
from .extraction import InputPlan, append_service_records, tool_source
from .services.chat import chat_preview
from .services.cloud import share_notice
from .services.email import email_preview
from .services.payment import paid_order
from .services.schedule import TOOLS as SCHEDULE_TOOLS, reminder_parts
from .services.social_notifications import push_details


OBSERVATION_TYPES = ("message", "feedback", "event", "state")
RECORD_KEYS = {"source", "origin", "type", "time", "persons", "content", "details",
               "text", "person", "name", "names", "transient", "event_id"}


def template_details(source: str, origin: str, content: str | None, person=None) -> dict:
    """只返回能从原文完整还原的属性，旧版文本入口可省去这些重复字段。"""
    if isinstance(content, str):
        if origin == "action":
            match = re.fullmatch(r"尝试执行 ([\w.-]+)", content)
            if match:
                if source == "schedule" and match[1] in SCHEDULE_TOOLS:
                    return {"action": SCHEDULE_TOOLS[match[1]]}
                channel, _, name = match[1].partition(".")
                if channel == source:
                    return {"action": name or channel}
        elif source == "social" and (details := push_details(person, content)):
            return details
        elif content.lstrip().startswith(f"[{source}]"):
            return {"event": "notification_received"}
    return {}


def classify_input(item) -> dict:
    """识别输入外形。带额外业务字段的记录保留原始资料，避免只取正文。"""
    if not isinstance(item, dict):
        return {"tool": "unknown", "result": item}
    if {"tool", "result"} <= item.keys():
        tool = require_text(item["tool"])
        if len(item) != 2:
            return {"tool": tool, "result": item}
        return {"tool": tool, "result": item["result"]}
    if "source" not in item:
        return {"tool": "unknown", "result": item}

    source = require_text(item["source"])
    if source in ("payment", "cloud") and item.keys() == {"source", "text"}:
        notice = paid_order(item["text"]) if source == "payment" else share_notice(item["text"])
        if notice:
            return {"record": notice}
        return {"tool": source, "result": item, "origin": "notification"}
    action = item.get("origin") in ("action", "previous_actions")
    row = item
    standard = item.keys() <= RECORD_KEYS
    if "text" in item and "content" not in item:
        if standard and not item.get("details"):
            require_text(item["text"])
        row = dict(item, content=item["text"])
    body = row.get("content")
    if standard and ("text" not in row or body == row["text"]) and (
            "content" in row or "details" in row):
        if action:
            return _classify_action(source, row, body)
        classified = _classify_incoming(source, item, row, body)
        if classified is not None:
            return classified

    if action:
        return {"tool": source, "result": item, "origin": "action"}
    origin = "notification" if "text" in item or "content" in item else "observation"
    return {"tool": source, "result": item, "origin": origin}


def _classify_action(source, row, body):
    if source in SCHEDULE_TOOLS and body == f"尝试执行 {source}":
        source = "schedule"
        row = dict(row, source=source)
    # 明确标为发言的正文即使与工具模板同文，也不追加操作属性。
    if row.get("type") != "message" and isinstance(row.get("details", {}), dict):
        details = template_details(source, "action", body)
        if details:
            row = dict(row, details={**details, **row.get("details", {})})
    return {"action": row}


def _classify_incoming(source, item, row, body):
    # 先核对服务通知模板。仅有渠道标签和相关人物时，不能把人物当成发言者。
    legacy = row.get("person") and row.get("type") is None
    if (source == "email" and row.get("type") is None and isinstance(body, str)
            and body.lstrip().startswith("[email]")):
        preview = email_preview(row.get("person"), body)
        if preview and "persons" not in row and not row.get("details"):
            return {"record": {**row, **preview, "time": row.get("time")}}
        return {"tool": source, "result": item, "origin": "notification"}
    if (source == "chat" and row.get("type") in (None, "private_message")
            and "persons" not in row and not row.get("details") and isinstance(body, str)
            and body.startswith("[chat] ") and " unread " in body):
        preview = chat_preview(row.get("person"), body)
        if preview:
            return {"record": dict(row, **preview)}
        return {"tool": source, "result": item, "origin": "notification"}
    if (source == "social" and row.get("type") in ("mention", "follow", None)
            and not row.get("details") and "persons" not in row and row.get("person") != "self"):
        push = push_details(row.get("person"), body)
        expected = "mention_or_reply" if row.get("type") == "mention" else row.get("type")
        if push and expected in (None, push["action"]):
            return {"record": dict(row, type="event", details=push)}
        # 通知模板可能已改版，不能只凭 person 假定为作者发言。
        return {"tool": source, "result": item, "origin": "notification"}
    if legacy and row["person"] != "self" and "content" in item and not row.get("details"):
        details = template_details(source, "observation", body, row["person"])
        if details:
            return {"record": dict(row, type="event", details=details)}
    known_person = bool(row.get("person")) or "persons" in row
    needs_sender = "text" in row and row.get("type") == "message" and not known_person
    if legacy or (row.get("type") in OBSERVATION_TYPES and not needs_sender):
        return {"record": row}
    return None


def is_empty_result(result) -> bool:
    """兼容旧版的空返回约定。任意业务字段下的空列表仍可能有意义。"""
    return result in (None, [], {}, "", {"items": []})


def _unique_object(pairs):
    # json 默认覆盖重复键。无法无损解析时应保留原文。
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("重复的 JSON 键")
    return data


_DECODER = json.JSONDecoder(object_pairs_hook=_unique_object)
_EXIT = re.compile(r"(?m)^[ \t]*\[exit code:[ \t]*(-?\d{1,10})\]\s*\Z")
_SEPARATOR = re.compile(r"(?m)^[ \t]*(?:-{3,}|={3,})[ \t]*\r?\n")
_BOUNDARY = re.compile(r"[ \t]*(?=\r?\n|\Z|\{|\[)")


def split_output(output) -> list:
    """按顶层对象/数组边界解码。保留数组、重复段和无法解析的尾部，不深入坏 JSON。"""
    if not isinstance(output, str):
        return [output]
    parts = []
    pos = 0
    while pos < len(output):
        start = pos
        while pos < len(output) and output[pos].isspace():
            pos += 1
        if pos == len(output):
            break
        separator = _SEPARATOR.match(output, pos) if parts else None
        if separator:
            pos = separator.end()
            while pos < len(output) and output[pos].isspace():
                pos += 1
        if output[pos:pos + 1] not in ("{", "["):
            parts.append(output[start:])
            break
        try:
            value, end = _DECODER.raw_decode(output, pos)
        except (ValueError, RecursionError):
            parts.append(output[start:])
            break
        # 同行后续是说明文字时，前面的 JSON 也可能只是被引用的例子。
        if not _BOUNDARY.match(output, end):
            parts.append(output[start:])
            break
        parts.append(value)
        pos = end
    return parts or [output]


def _error_feedback(source: str, part) -> dict | None:
    """仅处理无额外业务字段的独立错误。保留原文，不从工具标记推断业务结果。"""
    if not isinstance(part, dict) or part.keys() - {"error", "hint"}:
        return None
    error = part.get("error")
    if not isinstance(error, str) or not error.strip():
        return None
    details = {"status": "failed"}
    if "hint" in part:
        if not isinstance(part["hint"], str):
            return None
        details["hint"] = part["hint"]
    return {"source": source, "type": "feedback", "content": error, "details": details}


def _process_receipt(tool: str, result: dict) -> InputPlan:
    """DSH 的 failed、退出码描述整次调用，不给其中的每个片段判定成败。"""
    source = tool_source(tool)
    output = result["output"]
    flags = {"failed": result["failed"]}
    if isinstance(output, str):
        match = _EXIT.search(output)
        if match:
            flags["exit_code"] = int(match[1])
            output = output[:match.start()].rstrip("\r\n")
    plan = InputPlan(metadata={"tool": tool, **flags})
    execution_failed = flags["failed"] or flags.get("exit_code", 0) != 0
    if output is None or (isinstance(output, str) and output.strip() in ("", "(no output)")):
        plan.metadata["no_output"] = True
        if execution_failed:
            plan.parts.append({"record": {"source": source, "type": "feedback",
                                          "details": {"execution": "failed"}}})
        return plan
    if execution_failed and isinstance(output, str):
        marker, _, diagnostic = output.partition("\n")
        if marker.strip() == "[stderr]" and diagnostic.strip():
            plan.parts.append({"record": {"source": source, "type": "feedback",
                                          "content": diagnostic, "details": {"execution": "failed"}}})
            return plan

    fragments = split_output(output)
    after_known_result = False
    for part in fragments:
        if append_service_records(plan, tool, part, flags=flags, mixed=len(fragments) > 1):
            after_known_result = True
            continue
        # 已识别结果后的独立片段可能来自另一服务。首个工具名只能作为线索。
        row = _error_feedback("unknown" if after_known_result else source, part)
        if row:
            plan.parts.append({"record": row})
        else:
            entry = {"tool": tool, "result": {**flags, "output": part}}
            if after_known_result:
                entry["source_uncertain"] = True
            plan.parts.append(entry)

    # 一段也没识别时保留整份上下文，避免对连续未知片段反复附加同一包装。
    if len(fragments) > 1 and all("result" in part for part in plan.parts):
        plan.parts = [{"tool": tool, "result": {**flags, "output": output}}]
    return plan


def process_input(item) -> InputPlan:
    """只处理一项原始输入，不跨项推断关系，不调用模型。"""
    if isinstance(item, dict) and item.keys() == {"source", "text"} and item["source"] == "schedule":
        parts = reminder_parts(item["text"], _DECODER)
        return InputPlan(parts or [{"tool": "schedule", "origin": "notification", "result": item}])
    entry = classify_input(item)
    if "result" not in entry:
        if ("record" in entry and entry["record"].get("type") == "event"
                and item.get("source") == "social" and item.get("event_id")):
            entry["notification_id"] = item["event_id"]
        return InputPlan([entry])
    result = entry["result"]
    if isinstance(item, dict) and item.keys() == {"tool", "result"}:
        if (isinstance(result, dict) and result.keys() == {"failed", "output"}
                and isinstance(result["failed"], bool)):
            return _process_receipt(entry["tool"], result)
        plan = InputPlan(metadata={"tool": entry["tool"]})
        if append_service_records(plan, entry["tool"], result):
            return plan
        row = _error_feedback(tool_source(entry["tool"]), result)
        if row:
            return InputPlan([{"record": row}], {"tool": entry["tool"]})
    return InputPlan([] if is_empty_result(result) else [entry])
