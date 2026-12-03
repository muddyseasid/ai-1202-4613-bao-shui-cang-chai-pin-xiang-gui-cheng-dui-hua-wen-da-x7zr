"""保税仓拆拼箱规程对话问答后端服务包。"""

from customsfaq.db_store import CustomsRagLedger, resolve_cst_db_path
from customsfaq.pipeline import CustomsQaPipeline
from customsfaq.seed_loader import load_cst_baseline_seed, load_cst_dirty_bundle

PACKAGE_NAME = "customsfaq"
SERVICE_TITLE = "保税仓拆拼箱规程对话问答"
DEFAULT_PORT = 18252
DEFAULT_ENDPOINT = "/api/v1/answers"
METRIC_FIELD = "clause_trust_score"
METRIC_UNIT = "score"
ALT_METRIC_UNIT = "pct"
ZONE_FIELD = "bonded_zone"
ARCHETYPE_MODE = "dialog_rag"
RESULT_COLLECTION_KEY = "cited_passages"


def describe_cst_package() -> dict[str, object]:
    """返回服务包元信息，便于自检与路由清单核对。"""
    return {
        "package": PACKAGE_NAME,
        "title": SERVICE_TITLE,
        "port": DEFAULT_PORT,
        "endpoint": DEFAULT_ENDPOINT,
        "metric": METRIC_FIELD,
        "unit": METRIC_UNIT,
        "zone_field": ZONE_FIELD,
        "mode": ARCHETYPE_MODE,
    }


__all__ = [
    "ARCHETYPE_MODE",
    "DEFAULT_ENDPOINT",
    "DEFAULT_PORT",
    "METRIC_FIELD",
    "METRIC_UNIT",
    "PACKAGE_NAME",
    "RESULT_COLLECTION_KEY",
    "SERVICE_TITLE",
    "ZONE_FIELD",
    "CustomsRagLedger",
    "CustomsQaPipeline",
    "describe_cst_package",
    "load_cst_baseline_seed",
    "load_cst_dirty_bundle",
    "resolve_cst_db_path",
]
