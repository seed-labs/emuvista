"""记忆基础层（Infrastructure）提供记录、存储和检索工具。

核心问题
    一条经历进入记忆库后，怎样把它找回来？

模块作用
    本文件只导出下面用到的类型。应用层的 Memory 负责创建库和检索器，按顺序调用它们。
    可以从 models.py 开始读，再按写入或查询的需要进入其他文件。


一、输入示例

    Alice 记住了一条承诺。为便于复现，这里给每段文字相同的测试向量。

    unit = MemoryUnit("m1", "episodic", "Bob 答应采购点心，预算 20 元。",
                      title="点心采购", entities=(Entity("person", "Bob"),),
                      occurred_at="08:01", updated_at="08:01", importance=0.7)
    store = MemoryStore()
    search = MemorySearch(embed=lambda texts: [[1.0, 0.0] for _ in texts])


二、方法与处理流程

    写入 · application/memory.py 的 retain() 分两步写入记录
        ├── saved = store.updated([unit]) 在新库保存记录和版本
        └── search.refresh(store, saved) 更新检索向量，原有索引失效
        ↓
    读取 · 有三种用途
        ├── search.event_candidates() 给每条新线索找可接续的旧事
        ├── search.recall() 查相关经历与认识，返回带排名的 SearchHit
        └── search.graph_for(saved).neighbors("m1") 查看 MemoryGraph 中的直接关系
            └── Link 记录每条关系的两个端点、类型和权重


三、输出示例

    hits = search.recall(saved, "点心采购")
    本例返回一个命中，浮点数显示至五位小数。

    [SearchHit(unit=unit, ranks={"vector": 1, "keyword": 1},
               rrf_score=0.03279, similarity=1.0, bm25=2.67357)]

    saved.versions == {"m1": 1}，原 store.units 仍然为空。


四、关键设计说明

    如何读这个分数？
        这里的向量是固定的，1.0 只能说明测试向量相同。排名融合见 ranking.py。
        认知层要在看到候选后再判断能否接续，基础层不会替它改写事件。
"""

from .graph import MemoryGraph
from .models import Entity, Link, MemoryUnit
from .ranking import SearchHit
from .search import MemorySearch
from .store import MemoryStore

__all__ = ["Entity", "Link", "MemoryUnit", "MemoryGraph", "MemorySearch", "MemoryStore", "SearchHit"]
