"""合并本地文字和按批生成的事项，按本轮感知顺序交付。"""

from ..perception import record_time_sort_key
from .local.facts import purchase_groups
from .material.compression import compact_local


def integrate_items(batch, plan, generated, empty, trace):
    """先压缩可省略的记录，再合并对话与采购结果，每批模型输出只插入一次。"""
    rows, local = plan.rows, plan.local
    omitted = compact_local(batch, rows, local, plan.parents, plan.tools, empty)
    if trace is not None:
        trace["omitted"] = omitted

    # 每个批次的结果只在该批首条材料处交付一次，不再请求模型进行全局合并。
    def merge(refs, text):
        local[refs[0]] = text
        for ref in refs[1:]:
            del local[ref]
        if trace is not None:
            trace["joins"][refs[0]] = refs

    for members in plan.joins:
        if all(p in local for p in members):
            order = sorted(members, key=lambda p: record_time_sort_key(rows[p])) if all(
                rows[p]["time"] for p in members) else members
            merge(members, "\n".join(local[p] for p in order))
    for refs, text in purchase_groups(batch, rows, local):
        merge(refs, text)

    result = []
    for ref in rows:
        if ref in omitted:
            continue
        if ref in local:
            result.append(local[ref])
        elif ref in generated:
            result.extend(generated[ref])
    return result
