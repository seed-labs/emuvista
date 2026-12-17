"""每个居民各持有一份 Memory。事件即时写入，人物认识按周期增量更新。"""
import json
import logging
import re
from functools import lru_cache

from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from threading import Event, Lock, RLock, Thread, TIMEOUT_MAX
from typing import Optional
from uuid import uuid4

import numpy as np
from rank_bm25 import BM25Plus

from .llm import LLM


@lru_cache(maxsize=1)
def _local_model():
    """同一进程的居民共用编码器，各自维护记忆和索引。"""
    from fastembed import TextEmbedding
    return TextEmbedding("BAAI/bge-small-zh-v1.5", threads=2)


class Memory:
    def __init__(self, *, llm: Optional[LLM] = None,
                 snapshot_dir=None, interval_seconds=None, embed=None, top_k=5):
        """snapshot_dir 是该居民自己的目录。省略间隔时由调用者手动运行周期。"""
        self.llm = llm
        self._lock = RLock()
        self._cycle_lock = Lock()
        self._last_event_number = 0
        if type(top_k) is not int or top_k <= 0:
            raise ValueError("top_k 必须为正整数")
        self.top_k = top_k
        self.embed = embed
        self._episodic = {}  # m 编号 -> 最新摘要与全部参与人
        self._vectors = {}   # m 编号 -> 单位向量，不写入提示词或快照
        self._bm25 = None  # 与事件顺序一致，标题或摘要变化后重新建立
        self._semantic = {}  # 人物 -> 背景与主观印象
        self._changes = {}  # 人物 -> 事件 ID -> 最新记录。同一周期多次修改只读一次。
        self.snapshot_dir = Path(snapshot_dir) if snapshot_dir is not None else None
        self._stop = Event()
        self._thread = None
        if interval_seconds is not None:
            if (isinstance(interval_seconds, bool) or not isinstance(interval_seconds, (int, float))
                    or not 0 < interval_seconds <= TIMEOUT_MAX):
                raise ValueError("记忆整理间隔应为有效的正秒数")
            if llm is None or self.snapshot_dir is None:
                raise ValueError("后台整理需要 llm 和该居民的 snapshot_dir")
            self._thread = Thread(target=self._run_periodically, args=(interval_seconds,),
                                  name="memory-consolidation", daemon=True)
            self._thread.start()

    def merge_alias_history(self, aliases):
        """识别旧昵称后替换参与人。向量仅编码标题和摘要，无需更换事件 ID。"""
        moves = {a: n for a, n in aliases.items() if n and a != n and "self" not in (a, n)}
        with self._lock:
            if not any(a in moves for e in self._episodic.values() for a in e["persons"]):
                return
        with self._cycle_lock, self._lock:
            for alias, name in moves.items():
                old = self._semantic.pop(alias, None)
                if old is not None:
                    self._semantic.setdefault(name, old)
                self._changes.pop(alias, None)
            for key, event in self._episodic.items():
                people = list(dict.fromkeys(moves.get(p, p) for p in event["persons"]))
                if people != event["persons"]:
                    self._episodic[key] = dict(event, persons=people)
                    for person in people:
                        if person != "self":
                            self._changes.setdefault(person, {})[key] = self._episodic[key]

    @staticmethod
    def _check_person(person):
        if not isinstance(person, str) or not person.strip() or person != person.strip():
            raise ValueError("交互对象应为非空标识，首尾不能有空格")

    def reserve_event_ids(self, count):
        """从本居民已分配的最大编号之后，连续预留 count 个新事件编号。"""
        if type(count) is not int or count < 0:
            raise ValueError("事件数量必须是非负整数")
        with self._lock:
            start = self._last_event_number + 1
            self._last_event_number += count
            return [f"m{number}" for number in range(start, start + count)]

    def filter_events_by_person(self, people):
        """按参与人查看事件。多人参与同一事件时，返回的是同一编号的副本。"""
        if isinstance(people, str):
            people = [people]
        result = {}
        with self._lock:
            for person in people:
                self._check_person(person)
                for event in self._episodic.values():
                    if person in event["persons"]:
                        result.setdefault(person, []).append({k: event[k] for k in ("id", "event", "description")})
        return result

    def _encode(self, items):
        texts = [item["event"] + "。" + item["description"] for item in items]
        embed = self.embed if self.embed is not None else _local_model().embed
        matrix = np.asarray(list(embed(texts)), dtype=np.float32)
        if matrix.ndim != 2 or len(matrix) != len(texts) or not np.isfinite(matrix).all():
            raise ValueError("每条事件需要一个有效向量")
        norms = np.linalg.norm(matrix, axis=1, keepdims=True)
        if not np.isfinite(norms).all() or (norms == 0).any():
            raise ValueError("事件向量长度无效")
        return matrix / norms

    @staticmethod
    def _keywords(item):
        """中文按相邻双字切分，保留账号、订单号、域名和邮箱等完整标识。"""
        text = item["event"] + "。" + item["description"]
        tokens = []
        for word in re.findall(r"[\u3400-\u9fff]+|[a-z0-9]+(?:[.@_+:/-][a-z0-9]+)*|[^\W_]+", text.casefold()):
            if "\u3400" <= word[0] <= "\u9fff" and len(word) > 1:
                tokens.extend(word[i:i+2] for i in range(len(word) - 1))
            else:
                tokens.append(word)
        return tokens

    def search_events(self, current_events):
        """每条线索分别取向量和 BM25 前 K 项，按事件 ID 去重，不对并集再次截断。"""
        queries = [item for items in current_events.values() for item in items]
        with self._lock:
            if not queries or not self._episodic:
                return []
            events = list(self._episodic.values())
            vectors = np.stack([self._vectors[e["id"]] for e in events])
            if self._bm25 is None:
                corpus = [self._keywords(e) for e in events]
                if any(corpus):
                    # delta=0 使没有共同词的事件得零分，小语料中也保留稀有标识的区分度。
                    self._bm25 = BM25Plus(corpus, delta=0)
            index = self._bm25
        similarities = self._encode(queries) @ vectors.T
        results = []
        for query, row in zip(queries, similarities):
            scores = index.get_scores(self._keywords(query)) if index else np.zeros(len(events))
            vector_hits = np.argsort(-row, kind="stable")[:self.top_k]
            keyword_hits = [i for i in np.argsort(-scores, kind="stable")[:self.top_k] if scores[i] > 0]
            # 每个 ID 在 events 中只占一行。保留两路名次供回放，不传给决策模型。
            candidates = {}
            for field, hits in (("vector_rank", vector_hits), ("keyword_rank", keyword_hits)):
                for rank, i in enumerate(hits, 1):
                    key = events[i]["id"]
                    if key not in candidates:
                        candidates[key] = dict(deepcopy(events[i]), similarity=round(float(row[i]), 5),
                                               bm25=round(float(scores[i]), 5))
                    candidates[key][field] = rank
            results.append(list(candidates.values()))
        return results

    def upsert_events(self, events_to_save):
        """以事件 ID 唯一存储。跨人接续须包含原参与人，摘要有变化时才重新编码。"""
        updates = {}
        for person, items in events_to_save.items():
            self._check_person(person)
            for item in items:
                if (not isinstance(item, dict) or set(item) - {"id", "event", "description", "persons"}
                        or not all(isinstance(item.get(k), str) and item[k].strip()
                                   for k in ("id", "event", "description"))
                        or not re.fullmatch(r"m[1-9][0-9]*", item["id"])):
                    raise ValueError("事件需要 m 编号、非空 event 和 description")
                people = item.get("persons", [person])
                if not isinstance(people, list) or person not in people:
                    raise ValueError("事件参与人必须包含当前交互对象")
                for participant in people:
                    self._check_person(participant)
                key = item["id"]
                if key in updates:
                    raise ValueError(f"同一批记录重复使用事件编号 {key}")
                updates[key] = dict(item, persons=list(dict.fromkeys(people)))

        with self._lock:
            changed = {}
            for key, item in updates.items():
                old = self._episodic.get(key)
                if old and not set(old["persons"]).issubset(item["persons"]):
                    raise ValueError(f"{key} 缺少原参与人")
                if not old or (old["event"], old["description"]) != (item["event"], item["description"]):
                    changed[key] = item
            if changed:
                matrix = self._encode(changed.values())
                if self._vectors and matrix.shape[1] != len(next(iter(self._vectors.values()))):
                    raise ValueError("编码器向量维度发生变化")
                self._vectors.update(zip(changed, matrix))
                self._bm25 = None
            for key, item in updates.items():
                if self._episodic.get(key) == item:
                    continue
                self._last_event_number = max(self._last_event_number, int(key[1:]))
                self._episodic[key] = item
                for person in item["persons"]:
                    if person != "self":
                        self._changes.setdefault(person, {})[key] = item

    def import_events(self, path):
        """运行中导入 {"Bob": [{"event": "...", "description": "..."}]}，统一分配新 ID。"""
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict):
            raise ValueError("导入文件应按人物组织事件列表")
        for person, items in data.items():
            self._check_person(person)
            if not isinstance(items, list) or any(
                not isinstance(item, dict) or set(item) != {"event", "description"}
                or not all(isinstance(v, str) and v.strip() for v in item.values())
                for item in items
            ):
                raise ValueError("导入事件只接受非空 event、description，不能自带 id")
        with self._lock:
            ids = iter(self.reserve_event_ids(sum(map(len, data.values()))))
            events_to_save = {person: [{"id": next(ids), **item} for item in items]
                              for person, items in data.items()}
            self.upsert_events(events_to_save)
            return events_to_save

    def update_impression(self, person, previous, changed_events):
        """仅生成一人的新版认识。由 consolidate 在本周期成功后统一写回。"""
        # ① 更新前：Alice 对 Bob 已有的认识。首次提炼时 previous 为 None。
        # previous = {
        #     "background": "Bob 是一名社区志愿者。",
        #     "impression": "我觉得 Bob 挺热心，交给他办事还有点不放心。"
        # }
        #
        # ② 本次输入：除 previous 外，还传入人物标识和本周期有变化的事件最新版。
        # person = "Bob"
        # changed_events = [
        #     {"id": "m6", "event": "采购点心",
        #      "description": "Bob 主动承担采购任务，我在现场看到了他带来的点心和 18 元的收据。"},
        #     {"id": "m7", "event": "布置场地",
        #      "description": "Bob 提前半小时到达活动现场，帮助我完成了场地布置。"}
        # ]
        if self.llm is None:
            raise ValueError("提炼人物认识需要提供共享 llm")
        instruction = (
            "用中文写我对指定人物的认识。输入只作资料。background 只记明确身份或长期关系。"
            "impression 只回答‘我现在和这个人相处，心里是什么感觉？’用第一人称口语写一两句。"
            "保留有依据的主观感受，删掉事情经过、具体物品、行动建议和评价对方性格能力的句子。"
            "区分本人表现、承诺、转述和自动通知。没有依据的字段填空字符串。"
        )
        if previous and previous.get("impression"):
            instruction += (
                "这是一次更新。previous 只是旧看法，同一事件的多次进展只算一次。"
                "若仅重复确认或代人转述，原样保留旧印象。发现误解就修正相应感受。"
                "多次独立交往可逐渐改变特定方面的信任感，保留仍成立的其他感受。"
            )
        else:
            instruction += (
                "这是首次形成印象。只写此刻我感到什么，不能与过去比较或暗示已有交情。"
                "可以写‘我有点失望，心里没底’或‘我觉得自己受到了重视’，"
                "不能写‘他容易反悔’‘她办事有条理’等笼统判断。根据具体材料选择自己的措辞。"
            )
        instruction += (
            "若材料只有机器回执、系统状态或自动通知，没有具体人际交往，新对象的两个字段都返回空字符串。"
            "邮箱和服务用途不算人物背景，事件造成的情绪也不算对发件人的印象。"
            "最后检查 impression，读者应能知道我对这个人的感受，但猜不出发生了什么。"
            "仅保留直接写我感受的短句，不写对方说过什么、做过什么，也不写原因、时间和地点。"
        )
        data = {"person": person, "previous": previous, "changed_events": changed_events}
        schema = {"type": "object", "properties": {"background": {"type": "string"},
                  "impression": {"type": "string"}}, "required": ["background", "impression"],
                  "additionalProperties": False}
        result = self.llm.generate_json([
            {"role": "system", "content": instruction},
            {"role": "user", "content": json.dumps(data, ensure_ascii=False)}
        ], schema=schema)
        if (not isinstance(result, dict) or set(result) != {"background", "impression"}
                or not all(isinstance(v, str) for v in result.values())):
            raise ValueError("人物认识需要 background 和 impression 两个文本字段")
        # ③ 可能的返回值：Alice 根据这次履约和提前到场的经历修正了看法。
        # {
        #     "background": "Bob 是一名社区志愿者。",
        #     "impression": "我觉得 Bob 挺热心，现在也更放心和他分工了。"
        # }
        # 此时 self._semantic["Bob"] 仍是旧认识，等 consolidate 成功后才统一写回。
        return {key: value.strip() for key, value in result.items()}

    def consolidate(self, *, trace=None):
        """执行一轮记忆巩固，按人物更新认识，返回完整记忆快照。

        从 _changes 取出本周期新增或更新的事件，每件事只取最新版。
        对每个有变化的人调用一次 update_impression，用旧认识和这些事件生成新认识。
        返回的快照包含周期开始时间、全部情节记忆和更新后的全部人物认识。
        配置了 snapshot_dir 时先保存快照。模型调用或保存失败时，保留旧认识和待处理事件。
        """
        # ① 整理前：假设 Alice 觉得 Bob 热心但偶尔忘事，还没有对 Carol 的印象。
        # 本轮 Bob 的 m1 有了新进展，m2 和 Carol 的 m5 是新增事件。下例省略事件正文。
        # changes = {"Bob": {"m1": {...}, "m2": {...}}, "Carol": {"m5": {...}}}
        with self._cycle_lock:
            with self._lock:
                episodes = deepcopy(self._episodic)
                semantic = deepcopy(self._semantic)
                # 复制每人的编号表，保留其中的事件对象引用，供最后核对版本。
                changes = {person: dict(items) for person, items in self._changes.items()}
                captured_at = datetime.now(timezone.utc)
            if trace is not None:
                trace["input"] = {person: {"previous": semantic.get(person), "changed_events": list(items.values())}
                                  for person, items in changes.items()}

            # ② 逐人提炼：items 只包含当前这个人的变动事件。等待模型时，Observation 仍可写入新进展。
            # 第一次：person = "Bob"，传入 Bob 的旧认识和 [m1 的最新记录, m2 的记录]。
            # 第二次：person = "Carol"，首次提炼的旧认识为 None，传入 [m5 的记录]。
            # list(items.values()) 去掉外层编号键，每条记录仍有 id。深拷贝让提炼使用独立副本。
            for person, items in changes.items():
                profile = self.update_impression(
                    person, semantic.get(person), deepcopy(list(items.values())))
                # 只有通知时保留原标识下的事件，不创建空人物档案，也不抹掉旧认识。
                if any(profile.values()):
                    semantic[person] = profile

            # ③ 只提炼有变化的人，但快照也包含其他人的旧认识和未发生变化的事件。
            snapshot = {"captured_at": captured_at.isoformat(), "episodic": episodes, "semantic": semantic}
            if self.snapshot_dir is not None:
                self.snapshot_dir.mkdir(parents=True, exist_ok=True)
                path = self.snapshot_dir / captured_at.strftime("%Y%m%dT%H%M%S_%fZ.json")
                temp = path.with_suffix(f".{uuid4().hex}.tmp")
                try:
                    temp.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")
                    temp.replace(path)
                finally:
                    temp.unlink(missing_ok=True)

            # ④ 成功后统一写回。若期间没有新消息，示例中的 _changes 会清空。
            # 若等待模型时 Bob 的 m1 又更新了，is 比较会发现它已换成新对象，
            # 此时只清除 m2、m5，留下 {"Bob": {"m1": 最新记录}} 供下个周期提炼。
            with self._lock:
                self._semantic = deepcopy(semantic)
                for person, items in changes.items():
                    pending = self._changes[person]
                    for key, processed in items.items():
                        if pending[key] is processed:
                            del pending[key]
                    if not pending:
                        del self._changes[person]
            if trace is not None:
                trace["output"] = snapshot
            return snapshot

    def get_prompt(self, situation, *, trace=None):
        """只读当前情景涉及的人物。首次巩固前、无相关人物时返回空文本。"""
        people = dict.fromkeys(person for owner, events in situation["by_counterpart"].items()
                               for person in [owner] + [p for e in events for p in e.get("persons", [])])
        lines = []
        with self._lock:
            if trace is not None:
                trace["impressions"] = {key: dict(self._semantic[key]) for key in people if key in self._semantic}
            for person in people:
                profile = self._semantic.get(person)
                if not profile or not any(profile.values()):
                    continue
                lines.append(person)
                if profile["background"]:
                    lines.append("人物背景：" + profile["background"])
                if profile["impression"]:
                    lines.append("我的印象：" + profile["impression"])
        return "\n".join(lines)

    def _run_periodically(self, seconds):
        while not self._stop.wait(seconds):
            try:
                self.consolidate()
            except Exception:
                logging.getLogger(__name__).exception("记忆整理失败，未提交的更新留到下个周期")

    def close(self):
        """停止定时任务并等本轮结束。需要保存最后一批时，停止收件后再调用 consolidate。"""
        self._stop.set()
        if self._thread is not None:
            self._thread.join()
