"""模型接口（LLM）在模块与宿主的文本生成函数之间转换数据。

核心问题
    不同模块怎样要求不同的 JSON 格式，同时复用同一个模型连接？

模块作用
    封装宿主提供的 generate 函数，处理输出格式、空回复和 JSON 对象解析。


一、输入示例

    messages = [{"role": "user", "content": "读取当前状态"}]
    schema = {"type": "object", "properties": {"ready": {"type": "boolean"}}}
    llm = LLM(generate)


二、方法与处理流程

    __init__() 保存宿主注入的生成函数
    generate_json(messages, schema=schema)
        ├── _with_output_schema() 复制要改动的消息，追加或插入格式说明
        ├── _request() 以 json_object 格式请求非空文本
        └── json.loads() 解析并检查顶层是字典
    generate_text() 直接通过 _request() 获取文本


三、输出示例

    当宿主返回 '{"ready": true}' 时，generate_json() 返回 {"ready": True}。
    原 messages 保持不变。


四、关键设计说明

    Schema 给模型说明字段要求。各业务模块仍要自己检查取值范围、来源编号和字段间的关系。
"""

from datetime import datetime, timezone
import inspect
import json
import os
from threading import current_thread
from time import monotonic
import traceback
from uuid import uuid4
from typing import Callable, Optional, Sequence


def _with_output_schema(messages, schema):
    """复制要改动的系统消息，避免调用方复用历史消息时反复追加约束。"""
    instruction = "请按以下 JSON Schema 输出一个 JSON 对象：\n" + json.dumps(schema, ensure_ascii=False)
    messages = list(messages)
    if messages and messages[0]["role"] == "system" and isinstance(messages[0]["content"], str):
        messages[0] = dict(messages[0], content=messages[0]["content"] + "\n\n" + instruction)
    else:
        messages.insert(0, {"role": "system", "content": instruction})
    return messages


def template_options(generate, settings):
    """旧宿主可以只接收 response_format。在调用前检查，避免因 TypeError 重发请求。"""
    if settings is not None:
        try:
            params = inspect.signature(generate).parameters
        except (TypeError, ValueError):
            return {}
        if "chat_template_kwargs" in params or any(p.kind == p.VAR_KEYWORD for p in params.values()):
            return {"chat_template_kwargs": settings}
    return {}


class LLM:
    def __init__(self, generate: Callable[..., str]):
        """接收共享的生成函数。函数读取消息和可选的输出格式，返回模型回复文本。"""
        self._generate = generate

    def _request(self, messages: Sequence[dict], *, response_format: Optional[dict] = None,
                 chat_template_kwargs=None) -> str:
        options = template_options(self._generate, chat_template_kwargs)
        content = self._generate(messages, response_format=response_format, **options)
        if not isinstance(content, str) or not content.strip():
            raise ValueError("模型未返回有效文本")
        return content

    def generate_text(self, messages) -> str:
        return self._request(messages)

    def generate_json(self, messages, *, schema=None, trace=None, chat_template_kwargs=None) -> dict:
        """向模型说明模块要求的 JSON Schema，返回字典，由模块校验具体字段。"""
        if schema is not None:
            messages = _with_output_schema(messages, schema)
        if trace is not None:
            trace["prompt_chars"] = {m["role"]: len(m["content"]) for m in messages}
        content = self._request(messages, response_format={"type": "json_object"},
                                chat_template_kwargs=chat_template_kwargs)
        result = json.loads(content)
        if not isinstance(result, dict):
            raise ValueError("模型输出必须是 JSON 对象")
        return result


def _request_stage():
    """Name the AgentSoul operation that called the shared model client."""
    for frame, _ in traceback.walk_stack(None):
        module = frame.f_globals.get('__name__', '')
        if module.startswith(__package__ + '.') and module != __name__ and frame.f_code.co_name != 'ask':
            # Keep E99 stage names stable across the observation package split.
            name = module.removeprefix(__package__ + '.')
            name = {'observation.perception.extraction': 'observation.perception',
                    'observation.legacy.belief': 'observation.belief',
                    'observation.legacy.event': 'observation.event'}.get(name, name)
            return name + '.' + frame.f_code.co_name
    return 'llm'


def _record_request(path, event):
    # Never write prompts, generated text, headers or exception messages.
    try:
        with open(path, 'a', encoding='utf-8') as stream:
            stream.write(json.dumps(event) + '\n')
    except OSError:
        pass  # Diagnostics must not turn a successful request into a failed observation.


def resident_llm():
    """使用宿主提供的模型配置发送 AgentSoul 的 JSON 请求。"""
    import requests

    endpoints = {
        'openai': 'https://api.openai.com/v1',
        'groq': 'https://api.groq.com/openai/v1',
        'deepseek-official': 'https://api.deepseek.com',
    }
    client = requests.Session()
    client.trust_env = False

    def generate(messages, *, response_format, chat_template_kwargs=None):
        url = os.environ.get('LLM_BASE_URL') or endpoints[os.environ['LLM_PROVIDER']]
        log = os.environ.get('EMUVISTA_AGENT_LOG')
        if log:
            event = {
                'event': 'soul_request', 'run_id': os.environ['EMUVISTA_RUN_ID'],
                'timestamp': datetime.now(timezone.utc).isoformat(), 'request_id': uuid4().hex,
                'stage': _request_stage(), 'background': current_thread().name.startswith('soul-memory'),
                'input_chars': sum(len(m['content']) for m in messages), 'status': 'running',
            }
            _record_request(log, event)
        start = monotonic()
        try:
            payload = {'model': os.environ['LLM_MODEL'], 'messages': messages, 'response_format': response_format}
            if chat_template_kwargs is not None:
                payload['chat_template_kwargs'] = chat_template_kwargs
            # Limit connection setup only. A model may take more than 120 s to produce its response.
            response = client.post(
                url.rstrip('/') + '/chat/completions', timeout=(120, None),
                headers={'Authorization': 'Bearer ' + os.environ['LLM_API_KEY']},
                json=payload,
            )
            if log:
                event['http_status'] = response.status_code
            response.raise_for_status()
            data = response.json()
            choice = data['choices'][0]
            content = choice['message']['content']
            if log:
                usage = data.get('usage') or {}
                event.update(status='success', finish_reason=choice.get('finish_reason'),
                             input_tokens=usage.get('prompt_tokens'), output_tokens=usage.get('completion_tokens'))
            return content
        except Exception as error:
            if log:
                event.update(status='error', error=type(error).__name__)
            raise
        finally:
            if log:
                event.update(elapsed_ms=round((monotonic() - start) * 1000),
                             completed_at=datetime.now(timezone.utc).isoformat())
                _record_request(log, event)

    return LLM(generate)
