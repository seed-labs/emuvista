"""Index template IDs across category files once per process."""

import json
from copy import deepcopy
from functools import cache
from pathlib import Path


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"重复的键 {key!r}")
        result[key] = value
    return result


def read_object(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique)
    except ValueError as exc:
        raise ValueError(f"{path}: {exc}") from exc
    if not isinstance(data, dict):
        raise TypeError(f"{path} 需要以 JSON 对象保存数据。")
    return data


@cache
def _index(directory: Path) -> dict:
    records = {}
    for path in sorted(directory.glob("*.json")):
        for key, record in read_object(path).items():
            if not key.strip() or not isinstance(record, dict):
                raise ValueError(f"{path} 中的素材 {key!r} 无效。")
            if key in records:
                raise ValueError(f"{path} 中的素材 ID {key!r} 与 {records[key][0]} 重复。")
            records[key] = path, record
    return records


def load_record(category: str, key: str) -> dict:
    entries = _index(Path(__file__).parent / category)
    if key not in entries:
        raise ValueError(f"找不到 {category} 素材 {key!r}。")
    return deepcopy(entries[key][1])
