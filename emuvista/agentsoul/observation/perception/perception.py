"""信息感知。提取和组织本轮可见的证据，不做跨轮查找或语义判断。

输入  extract_and_format(llm, result) 接收单条或多条通知、行动和工具返回。
过程  process_input 分类并尝试本地解析，extract_records_with_llm 一次提取所有剩余片段。
      validate_extracted_records 和 format_record 统一字段，按原顺序恢复各项记录。
      organize 标记上下文、相同对象及有方向的引用，不改写正文。
输出  PerceptionResult，包含记录、身份线索、临时标记、处理路径、分组和关联。
      例如没有正文的关注通知可形成下面这条记录。
      {"source": "social", "origin": "observation", "type": "event",
       "persons": ["@bob"], "time": None, "content": None,
       "details": {"action": "follow", "from": "@bob", "to": "self"}}

旧版入口 collect_records 和 prepare_observations 仍用于信念与事件流程。
"""

import json
from dataclasses import dataclass, field
from datetime import datetime, time, timezone
from email.utils import parsedate_to_datetime

from ...llm import LLM
from .extraction import extract_records_with_llm
from .formatting import extract_identity_clues, format_record, validate_extracted_records
from .input_processing import process_input, template_details
from .organization import organize


@dataclass
class PerceptionResult:
    """records 按原顺序保存。groups、links 的 P1 指第一个单元，G1 指第一组。"""

    records: list[dict] = field(default_factory=list)
    identity_clues: list[tuple[str, str | None]] = field(default_factory=list)
    transient_indices: set[int] = field(default_factory=set)
    routes: list[dict] = field(default_factory=list)
    groups: list[dict] = field(default_factory=list)
    links: list[dict] = field(default_factory=list)

    @property
    def action_feedback(self) -> list[str]:
        """临时行动反馈只在本轮展示，独立于调试日志。"""
        return [self.records[i]["content"] for i in sorted(self.transient_indices)
                if self.records[i]["content"]]

    def participants(self):
        """按渠道和实例交付明确的人物标识，不从正文猜测身份。"""
        for index, row in enumerate(self.records):
            if index in self.transient_indices:
                continue
            instance = row.get("details", {}).get("instance")
            if instance is None or isinstance(instance, str):
                for identifier in row["persons"]:
                    yield row["source"], instance, identifier


def extract_and_format(llm: LLM, result) -> PerceptionResult:
    """一个输入对应零至多个单元。保留原始顺序，所有待抽取项共用一次请求。"""
    batch = PerceptionResult()
    if result is None:
        return batch
    inputs = result if isinstance(result, list) else [result]
    plans = [process_input(item) for item in inputs]
    pending = [part for plan in plans for part in plan.parts if "result" in part]
    replies = extract_records_with_llm(llm, pending) if pending else {}
    index = 0
    contexts, uncertain = [], set()
    for item, plan in zip(inputs, plans):
        start = len(batch.records)
        offsets = [start]
        for entry in plan.parts:
            if "notification_id" in entry:
                plan.metadata.setdefault("notification_ids", {})[str(len(batch.records))] = entry["notification_id"]
            if "result" in entry:
                records, clues = validate_extracted_records(entry, replies[str(index)])
                index += 1
            else:
                row = entry["action"] if "action" in entry else entry["record"]
                record = format_record(row)
                records = [record]
                clues = extract_identity_clues(row, record) if "names" in row or "name" in row else []
            batch.records.extend(records)
            batch.identity_clues.extend(clues)
            if entry.get("source_uncertain"):
                uncertain.update(range(offsets[-1], len(batch.records)))
            offsets.append(len(batch.records))
        for first, end, key in plan.contexts:
            contexts.append((offsets[first], offsets[end], key))
        end = len(batch.records)
        if start < end and batch.records[start]["origin"] == "action" and item.get("transient"):
            batch.transient_indices.update(range(start, end))
        batch.routes.append({**plan.route(), "record_start": start, "record_count": end - start})
    organize(batch, inputs, contexts, uncertain)
    return batch


def _legacy_record(record: dict) -> dict:
    """只有 V0.2 的身份和信念入口需要单个 person 及文本 content。"""
    persons = record["persons"]
    details = record.get("details", {})
    # 不能根据列表顺序推断多人交流中的发言者。
    roles = ("from", "actor", "to", "author")
    primary = next((details[k] for k in roles if details.get(k) in persons), None)
    if primary is None and len(persons) == 1:
        primary = persons[0]
    if primary is None:
        primary = "未知联系人" if record.get("type") == "message" else "self"

    content = record["content"]
    # 模板标记可以从原文还原，旧流程无须再读一份 JSON。
    if len(persons) > 1 or (details and details != template_details(record["source"], record["origin"], content, primary)):
        # 旧 Belief 只读取文本。把明确的角色、属性及原文一起交给它，避免空正文丢失事实。
        facts = {k: record[k] for k in ("type", "persons", "details", "content") if k in record}
        content = json.dumps(facts, ensure_ascii=False, separators=(",", ":"))
        if record.get("type") == "message" and details.get("from") == "self" and record["origin"] == "observation":
            content = "所见历史消息中发言者为我本人。" + content
    return {"source": record["source"], "person": primary, "time": record["time"], "content": content}


def legacy_records(batch: PerceptionResult) -> tuple[list[dict], list[dict], list[tuple[str, str | None]]]:
    """独立投影，不在标准记录上回填旧字段或替换原始账号。"""
    actions, incoming = [], []
    for index, record in enumerate(batch.records):
        projected = _legacy_record(record)
        if index in batch.transient_indices:
            projected["transient"] = True
        (actions if record["origin"] == "action" else incoming).append(projected)
    return actions, incoming, batch.identity_clues


def collect_records(llm: LLM, result) -> tuple[list[dict], list[dict], list[tuple[str, str | None]]]:
    """兼容 V0.2 的调用方。新代码直接读取 extract_and_format 的 records。"""
    return legacy_records(extract_and_format(llm, result))


def prepare_observations(previous_actions: list[dict], incoming_records: list[dict]) -> tuple[list[dict], list[str]]:
    """分离临时反馈，其余记录标注方向并按时间排序。pending 表示本轮收到的信息。"""
    observations, feedback = [], []
    for action in previous_actions:
        if action.get("transient"):
            feedback.append(action["content"])
        else:
            observations.append(dict(action, origin="previous_actions"))
    observations.extend(dict(record, origin="pending") for record in incoming_records)
    observations.sort(key=record_time_sort_key)
    return observations, feedback


def record_time_sort_key(record: dict) -> tuple:
    """完整日期优先，只有时分的记录单独排序，时间未知的放在末尾并保持原顺序。"""
    stamp = record.get("time")
    if not isinstance(stamp, str):
        return (2,)
    try:
        when = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        try:
            when = parsedate_to_datetime(stamp)
        except (ValueError, TypeError, OverflowError):
            when = None
    if when is not None:
        if when.tzinfo is not None:
            when = when.astimezone(timezone.utc).replace(tzinfo=None)
        return (0, when)
    try:
        clock = time.fromisoformat(stamp)
        return (1, clock.hour, clock.minute, clock.second, clock.microsecond)
    except ValueError:
        return (2,)
