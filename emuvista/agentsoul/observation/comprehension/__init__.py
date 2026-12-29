"""感知结果 → 本轮事项描述。"""

from .comprehension import comprehend_batch
from .model.batching import BATCH_CHARS, BATCH_RECORDS
from .model.prompt import STRUCTURED_INSTRUCTIONS as INSTRUCTIONS
from .routing import GROUP_CHARS, SHORT_CHARS

__all__ = ["comprehend_batch", "BATCH_CHARS", "BATCH_RECORDS", "GROUP_CHARS", "SHORT_CHARS", "INSTRUCTIONS"]
