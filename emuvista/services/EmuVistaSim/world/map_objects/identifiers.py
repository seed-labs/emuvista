"""Deterministic IDs for map objects. No process-wide counters or location keys."""

import re
from collections import Counter
from unicodedata import normalize


def display_names(objects):
    """Return usable command names in list order without shadowing existing names."""
    names = [" ".join(obj.name.split()) for obj in objects]
    counts = Counter(names)
    used = set(names)
    numbers = Counter()
    for name in names:
        if counts[name] == 1:
            yield name
            continue
        while True:
            numbers[name] += 1
            label = f"{name}{numbers[name]}"
            if label not in used:
                used.add(label)
                yield label
                break


def display_name(obj, peers):
    """Use the same label for a single target as in the full directory."""
    return next(label for peer, label in zip(peers, display_names(peers)) if peer is obj)


def name_id(name: str, fallback: str) -> str:
    """Keep readable Unicode names, replacing command separators and punctuation."""
    if not isinstance(name, str) or not name.strip():
        raise ValueError("名称不能为空。")
    return re.sub(r"\W+", "_", normalize("NFKC", name)).strip("_")[:64] or fallback


def available_id(base: str, used: set[str], next_suffix: dict[str, int] | None = None) -> str:
    candidate = base
    number = next_suffix.get(base, 2) if next_suffix is not None else 2
    while candidate in used:
        candidate = f"{base}_{number}"
        number += 1
    if next_suffix is not None:
        next_suffix[base] = number
    return candidate


def assign_ids(objects, used: set[str], *, strict=False):
    """Reserve explicit IDs first, including suffixes requested later in the list."""
    if len({id(obj) for obj in objects}) != len(objects):
        raise ValueError("同一实例不能重复放置，请创建独立对象。")
    pending = []
    for obj in objects:
        if obj._auto_base:
            pending.append(obj)
        elif obj.id in used:
            if strict:
                raise ValueError(f"ID 重复：{obj.id}")
            pending.append(obj)
        else:
            used.add(obj.id)
    next_suffix = {}
    for obj in pending:
        obj.id = available_id(obj._auto_base or obj.id, used, next_suffix)
        used.add(obj.id)


def bind_items(items, used: set[str]):
    """Reserve identities for the lifetime of this map, including carried items."""
    if any(item._item_ids is not None and item._item_ids is not used for item in items):
        raise ValueError("物品已属于另一张地图。")
    fresh = [item for item in items if item._item_ids is None]
    assign_ids(fresh, used)
    for item in fresh:
        item._item_ids = used
