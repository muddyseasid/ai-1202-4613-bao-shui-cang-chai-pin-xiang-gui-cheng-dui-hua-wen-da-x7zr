"""保税仓拆拼箱规程对话问答基线样例数据与脏场景数据装载器。"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Dict, Optional

DEFAULT_CST_SEED_REL = Path("sample_data/baseline_seed.json")
DEFAULT_CST_DIRTY_REL = Path("sample_data/dirty_scenario.json")


def locate_cst_asset(rel_path: Path) -> Path:
    """从当前工作目录或包上级目录定位样例 JSON 文件。"""
    if rel_path.is_file():
        return rel_path
    pkg_root = Path(__file__).resolve().parents[2]
    candidate = pkg_root / rel_path
    if candidate.is_file():
        return candidate
    raise FileNotFoundError(f"CST_ASSET_NOT_FOUND:{rel_path}")


def load_cst_dirty_bundle(path: Optional[Path] = None) -> Dict[str, Any]:
    """读取脏数据演练包（含脏查询、零结果查询与含坏行的暂存批次）。"""
    target = Path(path) if path is not None else locate_cst_asset(DEFAULT_CST_DIRTY_REL)
    return json.loads(target.read_text(encoding="utf-8"))


def _seed_cst_is_populated(conn: sqlite3.Connection) -> bool:
    row = conn.execute("SELECT COUNT(1) FROM cst_active_clauses").fetchone()
    return bool(row and int(row[0]) > 0)


def load_cst_baseline_seed(
    conn: sqlite3.Connection,
    seed_path: Optional[Path] = None,
    force: bool = False,
) -> Dict[str, Any]:
    """幂等装载保税仓拆拼箱规程对话问答基线词典、主目录、限制项、授权与遥测读数。"""
    if _seed_cst_is_populated(conn) and not force:
        cat_cnt = int(conn.execute("SELECT COUNT(1) FROM cst_active_clauses").fetchone()[0])
        return {"seeded": False, "reason": "already_populated", "clauses_count": cat_cnt}

    target = Path(seed_path) if seed_path is not None else locate_cst_asset(DEFAULT_CST_SEED_REL)
    payload = json.loads(target.read_text(encoding="utf-8"))
    init_at = str(payload.get("seeded_at", "2026-12-01T00:00:00Z"))

    with conn:
        if force:
            for tbl in (
                "cst_lexicon_rules",
                "cst_active_clauses",
                "cst_staged_clauses",
                "cst_catalog_snapshots",
                "cst_restriction_rules",
                "cst_telemetry_feed",
                "cst_issued_receipts",
                "cst_runtime_state",
            ):
                conn.execute(f"DELETE FROM {tbl}")
            for slot in ("lexicon", "catalog", "restriction", "telemetry"):
                conn.execute(
                    "INSERT OR REPLACE INTO cst_edition_ledger (cst_domain_slot, cst_generation, cst_updated_at) VALUES (?, ?, ?)",
                    (slot, 1, init_at),
                )

        for rule in payload.get("lexicon", []):
            conn.execute(
                "INSERT OR REPLACE INTO cst_lexicon_rules "
                "(cst_rule_id, cst_alias_src, cst_canon_dst, cst_rule_prio, cst_equiv_grp, cst_eff_start, cst_eff_end) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    str(rule["rule_id"]),
                    str(rule["source"]),
                    str(rule["canonical"]),
                    int(rule.get("priority", 10)),
                    str(rule.get("equiv_group", "")),
                    str(rule.get("eff_start", "2026-01-01T00:00:00Z")),
                    str(rule.get("eff_end", "2027-01-01T00:00:00Z")),
                ),
            )

        snapshot_items = []
        for row in payload.get("items", []):
            # 基线种子把正文、租户与角色密级直接放在行顶层（与 stage 行契约一致）；
            # 运行时 ACL 与逐字引文统一从 clause_meta_json 读取，这里必须并入 meta，
            # 否则不同密级条目会丢失 tenant/roles 判定并退化为标题引文。
            extra = dict(row.get("extra_meta", {})) if isinstance(row.get("extra_meta"), dict) else {}
            for cst_meta_key in ("passage", "tenant", "roles"):
                if cst_meta_key in row and row[cst_meta_key] is not None:
                    extra[cst_meta_key] = row[cst_meta_key]
            tags = list(row.get("tags", []))
            conn.execute(
                "INSERT OR REPLACE INTO cst_active_clauses "
                "(clause_id, clause_title, bonded_zone, clause_code, clause_tags_json, clause_trust_score, "
                "cst_base_score, clause_exp_pos, clause_is_new, cst_win_start, cst_win_end, clause_meta_json) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    str(row["item_id"]),
                    str(row["title"]),
                    str(row["zone"]),
                    str(row["code"]),
                    json.dumps(tags, ensure_ascii=False),
                    float(row["base_metric"]),
                    float(row["base_score"]),
                    int(row.get("exposure_pos", 1)),
                    1 if row.get("is_new", False) else 0,
                    str(row.get("window_start", "2026-01-01T00:00:00Z")),
                    str(row.get("window_end", "2027-06-01T00:00:00Z")),
                    json.dumps(extra, ensure_ascii=False),
                ),
            )
            snapshot_items.append(
                {
                    "clause_id": str(row["item_id"]),
                    "title": str(row["title"]),
                    "bonded_zone": str(row["zone"]),
                    "spec_code": str(row["code"]),
                    "tags": tags,
                    "clause_trust_score": float(row["base_metric"]),
                    "cst_base_score": float(row["base_score"]),
                    "exposure_pos": int(row.get("exposure_pos", 1)),
                    "is_new": bool(row.get("is_new", False)),
                    "window_start": str(row.get("window_start", "2026-01-01T00:00:00Z")),
                    "window_end": str(row.get("window_end", "2027-06-01T00:00:00Z")),
                    "extra_meta": extra,
                }
            )

        conn.execute(
            "INSERT OR REPLACE INTO cst_catalog_snapshots (cst_generation, cst_source_action, cst_updated_at, cst_snapshot_json) "
            "VALUES (?, ?, ?, ?)",
            (1, "seed_baseline", init_at, json.dumps(snapshot_items, ensure_ascii=False)),
        )

        for rest in payload.get("restrictions", []):
            conn.execute(
                "INSERT OR REPLACE INTO cst_restriction_rules "
                "(clause_id, cst_block_reason, cst_win_start, cst_win_end, cst_is_blocked) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    str(rest["item_id"]),
                    str(rest.get("reason", "CST_HOLD")),
                    str(rest.get("win_start", "2026-01-01T00:00:00Z")),
                    str(rest.get("win_end", "2027-01-01T00:00:00Z")),
                    1 if rest.get("suspended", True) else 0,
                ),
            )

        for grant in payload.get("grants", []):
            uid = str(grant["user_id"]).strip()
            if uid:
                conn.execute(
                    "INSERT OR REPLACE INTO cst_runtime_state (cst_state_key, cst_state_json, cst_updated_at) "
                    "VALUES (?, ?, ?)",
                    (f"cst_grant:{uid}", json.dumps(grant, ensure_ascii=False), init_at),
                )

        for pt in payload.get("telemetry", []):
            conn.execute(
                "INSERT INTO cst_telemetry_feed "
                "(clause_id, cst_obs_val, cst_obs_unit, cst_schema_ver, cst_sampled_at, cst_arrived_at, "
                "cst_exp_arm, cst_arm_impr, cst_arm_fail) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    str(pt["item_id"]),
                    float(pt["value"]),
                    str(pt.get("unit", "score")),
                    str(pt.get("schema_ver", "v2")),
                    str(pt.get("sampled_at", init_at)),
                    str(pt.get("ingested_at", init_at)),
                    str(pt.get("arm", "")),
                    int(pt.get("exposures", 0)),
                    int(pt.get("failures", 0)),
                ),
            )

        conn.execute(
            "INSERT OR REPLACE INTO cst_runtime_state (cst_state_key, cst_state_json, cst_updated_at) VALUES (?, ?, ?)",
            ("cst_telemetry_schema", "v2", init_at),
        )

    return {
        "seeded": True,
        "lexicon_count": len(payload.get("lexicon", [])),
        "clauses_count": len(payload.get("items", [])),
        "restriction_count": len(payload.get("restrictions", [])),
        "telemetry_count": len(payload.get("telemetry", [])),
        "grant_count": len(payload.get("grants", [])),
    }
