"""信息理解

输入  PerceptionResult、本轮时间、称呼表及可选的参考文字。
过程  plan_interpretation 分流，build_material 补充背景，interpret_requests 分批理解，
      integrate_items 将本地和模型的结果按原顺序合在一起。
输出  每个事项一段自然语言，例如 ["Bob说：“我来准备点心。”"]。临时反馈另行交付。
"""

from ..perception import PerceptionResult
from .integration import integrate_items
from .material.context import build_material
from .model.batching import BATCH_CHARS, BATCH_RECORDS
from .model.interpretation import interpret_requests
from .routing import GROUP_CHARS, SHORT_CHARS, plan_interpretation


def comprehend_batch(llm, batch: PerceptionResult, *, reference: str | None = None, aliases=None, current_time=None,
                     short_chars=SHORT_CHARS, group_chars=GROUP_CHARS, trace=None,
                     prompt_format="natural", batch_records=BATCH_RECORDS, batch_chars=BATCH_CHARS) -> list[str]:
    """按本轮顺序串行理解。两项批次上限分别允许传 None 以便无拆分对照。"""
    _validate_options(prompt_format, reference, short_chars, group_chars, batch_records, batch_chars)
    plan = plan_interpretation(batch, aliases, short_chars, group_chars)
    if trace is not None:
        _initialize_trace(trace, plan)

    generated, empty = {}, set()
    if plan.pending:
        data = build_material(batch, plan.rows, plan.local, plan.aliases, current_time, plan.duplicates)
        if reference and reference.strip():
            data["reference"] = reference.strip()
        generated, empty = interpret_requests(llm, data, plan, prompt_format, batch_records, batch_chars, trace)
    return integrate_items(batch, plan, generated, empty, trace)


def _validate_options(prompt_format, reference, short_chars, group_chars, batch_records, batch_chars):
    if prompt_format not in ("structured", "natural"):
        raise ValueError("prompt_format 应为 structured 或 natural")
    if reference is not None and not isinstance(reference, str):
        raise TypeError("reference 应为自然语言文本或 None")
    if any(type(n) is not int or n < 0 for n in (short_chars, group_chars)):
        raise ValueError("短对话和整组的字符上限应为非负整数")
    for key, n in (("batch_records", batch_records), ("batch_chars", batch_chars)):
        if n is not None and (type(n) is not int or n < 1):
            raise ValueError(f"{key} 应为正整数或 None")


def _initialize_trace(trace, plan):
    trace.pop("model_input", None)
    trace.pop("model_output", None)
    trace["local"] = plan.local.copy()
    trace["pending"] = plan.pending
    trace["duplicates"] = plan.duplicates
    trace["omitted"] = {}
    trace["batches"] = []
    trace["joins"] = {}
