"""统一直接记录和模型返回的字段，校验内容并单独提取身份线索。"""

from copy import deepcopy

from ...common.events import require_text
from ..identity import RESERVED_NAMES, identify_sender
from .extraction import tool_source
from .input_processing import OBSERVATION_TYPES, template_details


def format_record(row: dict) -> dict:
    """统一直接输入和模型提取结果。只规范字段，不改写原文或合并重复出现的消息。"""
    source = require_text(row.get("source"))
    origin = row.get("origin", "observation")
    if origin == "previous_actions":
        origin = "action"
    elif origin == "pending":
        origin = "observation"
    if origin not in ("action", "observation"):
        raise ValueError("origin 应为 action 或 observation")

    people = row.get("persons", [row["person"]] if "person" in row else [])
    if not isinstance(people, list):
        raise ValueError("persons 应为人物标识列表")
    unique = dict.fromkeys(require_text(person) for person in people)
    persons = [person for person in unique if person not in RESERVED_NAMES]

    kind = row.get("type")
    if kind is None and origin == "observation" and "person" in row:
        # V0.2 没有 type，明确的外部来信沿用 message。
        kind = "feedback" if not persons and row["person"] == "self" else "message"
    if kind not in OBSERVATION_TYPES and not (kind is None and origin == "action"):
        raise ValueError("type 应为 message、feedback、event 或 state")

    stamp = row.get("time")
    if stamp is not None:
        stamp = require_text(stamp)
    content = row.get("content")
    if content is not None and not isinstance(content, str):
        raise ValueError("content 应为文本或 null")
    if content is not None and not content.strip():
        content = None
    details = row.get("details", {})
    if not isinstance(details, dict):
        raise ValueError("details 应为对象")
    if content is None and not any(value is not None and value != "" for value in details.values()):
        raise ValueError("无正文的记录需要用 details 提供有效信息")

    record = {"source": source, "origin": origin, "time": stamp,
              "persons": persons, "content": content}
    if kind is not None:
        record["type"] = kind
    if details:
        record["details"] = deepcopy(details)
    return record


def extract_identity_clues(row: dict, record: dict) -> list[tuple[str, str | None]]:
    """只登记已列明的账号。兼容旧模型的单个 person 和 name。"""
    names = row.get("names", {})
    if not isinstance(names, dict):
        raise ValueError("names 应为账号到姓名的映射")
    people = record["persons"]
    single_name = row.get("name") if len(people) == 1 and row.get("person", people[0]) == people[0] else None
    return [identify_sender(person, names.get(person, single_name), incoming_message=False)
            for person in people]


def validate_extracted_records(entry: dict, rows: list) -> tuple[list[dict], list[tuple[str, str | None]]]:
    """信息方向由输入决定，返回中的旧消息或模型生成的 origin 不能伪造自身行动。"""
    if not isinstance(rows, list):
        raise ValueError("每个工具返回对应一个消息列表")
    notice = entry.get("origin") == "notification"
    origin = "action" if entry.get("origin") == "action" else "observation"
    result = entry["result"]
    service = entry["tool"] if "origin" in entry else tool_source(entry["tool"])
    if entry.get("source_uncertain"):
        service = "unknown"
    body = result.get("content", result.get("text")) if notice else None
    incoming_message = notice and result.get("type") in (None, "message")
    if incoming_message and not rows and isinstance(body, str) and body.strip():
        # 兼容旧版，模型未返回任何单元时至少保留通知原文。
        details = template_details(service, origin, body) if result.get("type") is None else {}
        rows = [{"type": "event" if details else "message", "content": body, "details": details}]

    records, clues = [], []
    for number, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise ValueError(f"{service} 的提取结果应为对象")
        raw = dict(row, source=row.get("source") or service, origin=origin)
        if notice and len(rows) == 1:
            _restore_notice_fields(raw, body, result)
        if incoming_message and raw.get("type", "message") == "message" and raw.get("person") == "self":
            raw["person"], _ = identify_sender("self", raw.get("name"), incoming_message=True)
        try:
            record = format_record(raw)
            clues.extend(extract_identity_clues(raw, record))
        except ValueError as error:
            raise ValueError(f"{service} 第 {number} 条提取结果无效，{error}") from error
        records.append(record)
    return records, clues


def _restore_notice_fields(raw, body, result):
    """一条通知只产生一条记录时，补回原通知明确提供的字段。"""
    if not raw.get("content") and (raw.get("type") == "message" or not raw.get("details")):
        raw["content"] = body
    if raw.get("time") is None:
        raw["time"] = result.get("time")
    person = result.get("person")
    if person and not raw.get("persons"):
        if raw.get("person") != person:
            raw.pop("name", None)
        raw["person"] = person
        raw["persons"] = [person]
    if person and result.get("name") and raw.get("persons") == [person]:
        raw["name"] = result["name"]
