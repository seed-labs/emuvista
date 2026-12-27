"""本轮原始输入 → 规范记录、身份线索和记录之间的关系。"""

from .extraction import EXTRACTION_INSTRUCTIONS, extract_records_with_llm, tool_source
from .formatting import format_record, validate_extracted_records
from .input_processing import OBSERVATION_TYPES, classify_input, is_empty_result, process_input, template_details
from .perception import (
    PerceptionResult, collect_records, extract_and_format, legacy_records,
    prepare_observations, record_time_sort_key,
)

__all__ = [
    "PerceptionResult", "extract_and_format", "format_record", "validate_extracted_records",
    "collect_records", "legacy_records", "prepare_observations", "record_time_sort_key",
    "classify_input", "is_empty_result", "process_input", "template_details", "tool_source",
    "EXTRACTION_INSTRUCTIONS", "OBSERVATION_TYPES", "extract_records_with_llm",
]
