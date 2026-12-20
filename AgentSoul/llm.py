"""AgentSoul 各模块共享的聊天模型接口。"""
import json
from typing import Callable, Optional, Sequence


class LLM:
    def __init__(self, generate: Callable[..., str]):
        """接收共享的生成函数。函数读取消息和可选的输出格式，返回模型回复文本。"""
        self._generate = generate

    def _request(self, messages: Sequence[dict], *, response_format: Optional[dict] = None) -> str:
        content = self._generate(messages, response_format=response_format)
        if not isinstance(content, str) or not content.strip():
            raise ValueError("模型未返回有效文本")
        return content

    def generate_text(self, messages) -> str:
        return self._request(messages)

    def generate_json(self, messages, *, schema=None, trace=None) -> dict:
        """向模型说明模块要求的 JSON Schema，返回字典，由模块校验具体字段。"""
        if schema is not None:
            instruction = "请按以下 JSON Schema 输出一个 JSON 对象：\n" + json.dumps(schema, ensure_ascii=False)
            messages = list(messages)
            if messages and messages[0]["role"] == "system" and isinstance(messages[0]["content"], str):
                messages[0] = dict(messages[0], content=messages[0]["content"] + "\n\n" + instruction)
            else:
                messages.insert(0, {"role": "system", "content": instruction})
        if trace is not None:
            trace["prompt_chars"] = {m["role"]: len(m["content"]) for m in messages}
        content = self._request(messages, response_format={"type": "json_object"})
        result = json.loads(content)
        if not isinstance(result, dict):
            raise ValueError("模型输出必须是 JSON 对象")
        return result


LLMClient = LLM  # 兼容已有的导入路径
