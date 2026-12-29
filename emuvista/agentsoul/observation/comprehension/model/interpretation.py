"""按批次顺序请求模型。模型省略整批时保留有明确发送回执的发言。"""

from functools import partial

from ....llm import template_options
from ..local.dialogue import render_dialogue
from .batching import split_requests
from .prompt import build_messages


def _interpret_batch(llm, request):
    options = template_options(llm.generate_json, {"enable_thinking": False})
    reply = llm.generate_json(request["model_input"], **options)
    request["model_output"] = reply
    items = reply.get("items") if isinstance(reply, dict) else None
    if not isinstance(items, list) or not all(isinstance(s, str) and s.strip() for s in items):
        raise ValueError("信息理解的 items 必须是列表，每一项都应为非空白字符串")
    return [s.strip() for s in items]


def interpret_requests(llm, data, plan, prompt_format, batch_records, batch_chars, trace):
    """返回各批首条记录对应的理解结果，以及没有得到解释的记录编号。"""
    generated = {}
    empty = set()
    rows, names = plan.rows, plan.aliases
    render = partial(build_messages, prompt_format=prompt_format)
    for request in split_requests(data, rows, render, batch_records, batch_chars):
        if trace is not None:
            trace["batches"].append(request)
        items = _interpret_batch(llm, request)
        generated[request["pending"][0]] = items
        if not items:
            for ref in request["pending"]:
                # 已发出的话有明确回执，不能因模型省略而把「已发送」降格为「尝试」。
                row = rows[ref]
                sent = render_dialogue(row, names) if row.get("type") == "feedback" else None
                if sent:
                    generated[ref] = [f"{row['time']}，{sent}" if row["time"] else sent]
                else:
                    empty.add(ref)
    if trace is not None and len(trace["batches"]) == 1:
        # 单批保留原有调试字段，多批逐批查看，避免误读最后一批为整轮。
        only = trace["batches"][0]
        trace["model_input"] = only["model_input"]
        trace["model_output"] = only["model_output"]

    return generated, empty
