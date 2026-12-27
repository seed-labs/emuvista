"""V0.3 认知层调度本轮观察。参考材料的来源和选取规则留在这一层。"""

from ..observation import Observation
from ..observation.comprehension import BATCH_CHARS, BATCH_RECORDS, GROUP_CHARS, SHORT_CHARS
from ..observation.perception import PerceptionResult
from ..persona import Persona


def persona_reference(persona: Persona | None, batch: PerceptionResult) -> str | None:
    """保留姓名和背景。只说明本轮明确出现的本人账号，保留服务和实例范围。"""
    if persona is None or not batch.records:
        return None
    lines = []
    if persona.name:
        lines.append(f"我的名字是{persona.name}。")
    accounts = set()
    for index, row in enumerate(batch.records):
        if index in batch.transient_indices:
            continue
        source = row["source"]
        details = row.get("details", {})
        instance = details.get("instance")
        if instance is not None and not isinstance(instance, str):
            continue
        scope = (source, instance)
        if scope in accounts or not persona.account(source, instance=instance):
            continue
        roles = (details.get(k) for k in ("from", "to", "author", "post_author", "boosted_by", "contact"))
        for identifier in (*row["persons"], *roles):
            if persona.is_self(source, identifier, instance=instance):
                channel = f"{source}（{instance}）" if instance else source
                lines.append(f"我的 {channel} 账号是 {identifier}。")
                accounts.add(scope)
                break
    if persona.background:
        lines.append(f"我的背景资料如下。\n{persona.background}")
    return "\n".join(lines) or None


class ObservationCoordinator:
    """每位居民初始化一次。根据调用方需要，选择一种理解流程处理本轮输入。"""

    def __init__(self, observer: Observation, *, persona: Persona | dict | None = None):
        self.observer = observer
        self.persona = Persona(persona) if isinstance(persona, dict) else persona
        if self.persona is not None and not isinstance(self.persona, Persona):
            raise TypeError("persona 应为 Persona、字典或 None")

    def comprehend(self, current_time: str, result=None, *, trace=None,
                   short_chars=SHORT_CHARS, group_chars=GROUP_CHARS, prompt_format="natural",
                   batch_records=BATCH_RECORDS, batch_chars=BATCH_CHARS) -> list[str]:
        """独立运行新版感知与理解，不推进记忆或人物状态。"""
        with self.observer.perception_round(result) as (batch, aliases):
            reference = persona_reference(self.persona, batch)
            return self.observer.understand(current_time, batch, aliases=aliases, reference=reference,
                                            trace=trace, short_chars=short_chars, group_chars=group_chars,
                                            prompt_format=prompt_format, batch_records=batch_records,
                                            batch_chars=batch_chars)

    def observe_round(self, current_time: str, result=None, *, trace=None):
        """完整更新复用一次感知。文字、临时反馈和可选的已知人物线索分开交付。"""
        with self.observer.perception_round(result) as (batch, aliases):
            reference = persona_reference(self.persona, batch)
            items = self.observer.understand(current_time, batch, aliases=aliases, reference=reference,
                                             trace=trace)
            if trace is not None:
                # 独立回放可记录请求原文。完整更新不持有带 Persona 的模型消息。
                plan = trace["observation"]["comprehension"]
                for request in [plan, *plan["batches"]]:
                    request.pop("model_input", None)
                    request.pop("model_output", None)
            people = {}
            mine = set()
            for source, instance, ident in batch.participants():
                if self.persona and self.persona.is_self(source, ident, instance=instance):
                    mine.add(ident)
                else:
                    people[ident] = None
            # 自然语言里未必保留实例范围。重名标识不能把本人和另一实例的账号合在一起。
            people = tuple(ident for ident in people if ident not in mine)
            return items, batch.action_feedback, people

    def legacy_events(self, current_time: str, result=None, *, trace=None):
        """为沿用事件接口的完整更新提供同一份参考材料。"""
        with self.observer.perception_round(result) as (batch, aliases):
            reference = persona_reference(self.persona, batch)
            return self.observer.legacy_events(current_time, batch, aliases=aliases, reference=reference,
                                               trace=trace)
