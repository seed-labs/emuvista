"""Optional batched text-model enrichment for raw OSM inputs."""

import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from .base_map import write_atomic
from .enrichment import (
    PROMPT,
    SURFACE_PROMPT,
    apply_profiles,
    building_inputs,
    collect_predictions,
    parse_profiles,
    parse_surface_descriptions,
    surface_inputs,
)

MAX_REPAIRS = 2


@dataclass(frozen=True)
class ModelEnrichment:
    cache: Path
    env_file: Path | None = None
    batch_size: int = 8
    region: str | None = None

    def __post_init__(self):
        if type(self.batch_size) is not int or self.batch_size < 1:
            raise ValueError("每批地物数量必须为正整数。")

    def buildings(self, elements, name):
        profiles = request_batches(building_inputs(elements), self.env_file, self.batch_size,
                                   self.cache / "buildings", region=self.region or name, group="buildings",
                                   label="建筑", prompt=PROMPT, parse=parse_profiles)
        apply_profiles(elements, profiles)

    def surfaces(self, surfaces, elements, name):
        return request_batches(surface_inputs(surfaces, elements), self.env_file, self.batch_size,
                               self.cache / "surfaces", region=self.region or name, group="surfaces",
                               label="地表", prompt=SURFACE_PROMPT, parse=parse_surface_descriptions)


def settings(env_file):
    config = {}
    if env_file:
        if not env_file.is_file():
            raise ValueError(f"找不到配置文件 {env_file}")
        try:
            from dotenv import dotenv_values
        except ImportError:
            raise ValueError("读取 .env 需要 python-dotenv，请安装仓库 requirements.txt 中的依赖。") from None
        config = dotenv_values(env_file, interpolate=False)
    config.update(os.environ)
    names = ("LLM_BASE_URL", "LLM_MODEL", "LLM_API_KEY")
    values = [(config.get(name) or "").strip() for name in names]
    if not all(values):
        raise ValueError("请通过环境变量或 --env-file 设置 LLM_BASE_URL、LLM_MODEL 和 LLM_API_KEY。")
    return values


def complete(url, key, payload):
    request = Request(url, data=payload, headers={
        "Content-Type": "application/json", "Authorization": f"Bearer {key}",
    })
    try:
        with urlopen(request, timeout=180) as response:
            result = json.load(response)
    except HTTPError as error:
        raise ValueError(f"模型接口 HTTP {error.code}，请检查配置和服务状态。") from None
    return result["choices"][0]["message"]["content"]


def model_payload(model, prompt, region, group, batch):
    context = json.dumps({"region": region, group: batch}, ensure_ascii=False)
    return json.dumps({
        "model": model, "temperature": 0, "response_format": {"type": "json_object"},
        "messages": [{"role": "system", "content": prompt}, {"role": "user", "content": context}],
    }, ensure_ascii=False).encode()


def request_batches(inputs, env_file, batch_size, cache, *, region, group, label, prompt, parse):
    if not inputs:
        return {}
    url, model, key = settings(env_file)
    url = url.rstrip("/") + "/chat/completions"
    ids = list(inputs)
    results = {}
    for start in range(0, len(ids), batch_size):
        batch = {i: inputs[i] for i in ids[start:start + batch_size]}
        # Keep the original request as the cache key, even when a repair is needed.
        payload = model_payload(model, prompt, region, group, batch)
        digest = hashlib.sha256(url.encode() + payload).hexdigest()
        path = cache / f"{digest}.json"
        cached = path.is_file()
        print(f"{label} {start + 1}–{start + len(batch)}/{len(ids)} · {'缓存' if cached else model}", flush=True)
        content = path.read_text(encoding="utf-8") if cached else complete(url, key, payload)
        accepted = {}
        pending = collect_predictions(group, batch, content, accepted)
        repairs = 0
        while pending:
            missing = "；".join(f"{i} {','.join(item.get('missing', ['description']))}"
                               for i, item in pending.items())
            if repairs >= MAX_REPAIRS:
                raise ValueError(f"{label}补问 {repairs} 次后仍缺少有效字段：{missing}")
            repairs += 1
            print(f"{label} 补问 {repairs}/{MAX_REPAIRS} · {missing}", flush=True)
            instruction = ("逐项填写每栋建筑 missing 中的所有字段，不重复 existing。即使信息有限，也请根据已有属性做合理估计。"
                           if group == "buildings" else "逐项返回每个地表 ID 对应的中文描述字符串。")
            repair_prompt = f"{prompt}\n第 {repairs} 次补问。上次回答有遗漏或格式错误。{instruction}"
            reply = complete(url, key, model_payload(model, repair_prompt, region, group, pending))
            pending = collect_predictions(group, pending, reply, accepted)
        content = json.dumps(accepted, ensure_ascii=False)
        results.update(parse(batch, content))
        if not cached or repairs:
            write_atomic(path, content)
    return results
