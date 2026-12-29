"""观察模块。Observation 管理单个居民的轮次和别名，comprehend_batch 理解已有感知结果。"""


from .comprehension import comprehend_batch
from .observation import Observation

__all__ = ["Observation", "comprehend_batch"]
