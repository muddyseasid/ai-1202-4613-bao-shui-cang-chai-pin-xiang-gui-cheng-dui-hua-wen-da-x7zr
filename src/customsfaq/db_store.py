"""保税仓拆拼箱规程对话问答 SQLite WAL 持久化存储层。"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Dict, Optional, Tuple

DEFAULT_CST_DB_REL = Path("data/customsfaq_ledger.sqlite3")
CST_EDITION_SLOTS: Tuple[str, ...] = ("lexicon", "catalog", "restriction", "telemetry")


def resolve_cst_db_path(explicit_path: Optional[str] = None) -> Path:
    """按参数与环境变量 CUSTOMSFAQ_DB_PATH 解析 SQLite 数据库文件路径。"""
    raw_path = explicit_path or os.environ.get("CUSTOMSFAQ_DB_PATH", "").strip()
    if raw_path:
        return Path(raw_path).expanduser()
    return DEFAULT_CST_DB_REL


def _build_cst_schema_statements() -> Tuple[str, ...]:
    """构造保税仓拆拼箱规程对话问答所需的 9 张业务与版本台账表 DDL。"""
    return (
        """
        CREATE TABLE IF NOT EXISTS cst_edition_ledger (
            cst_domain_slot TEXT PRIMARY KEY,
            cst_generation INTEGER NOT NULL,
            cst_updated_at TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS cst_lexicon_rules (
            cst_rule_id TEXT PRIMARY KEY,
            cst_alias_src TEXT NOT NULL,
            cst_canon_dst TEXT NOT NULL,
            cst_rule_prio INTEGER NOT NULL,
            cst_equiv_grp TEXT NOT NULL,
            cst_eff_start TEXT NOT NULL,
            cst_eff_end TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS cst_active_clauses (
            clause_id TEXT PRIMARY KEY,
            clause_title TEXT NOT NULL,
            bonded_zone TEXT NOT NULL,
            clause_code TEXT NOT NULL,
            clause_tags_json TEXT NOT NULL,
            clause_trust_score REAL NOT NULL,
            cst_base_score REAL NOT NULL,
            clause_exp_pos INTEGER NOT NULL,
            clause_is_new INTEGER NOT NULL,
            cst_win_start TEXT NOT NULL,
            cst_win_end TEXT NOT NULL,
            clause_meta_json TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS cst_staged_clauses (
            cst_batch_id TEXT NOT NULL,
            clause_id TEXT NOT NULL,
            cst_snapshot_json TEXT NOT NULL,
            cst_updated_at TEXT NOT NULL,
            PRIMARY KEY (cst_batch_id, clause_id)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS cst_catalog_snapshots (
            cst_generation INTEGER PRIMARY KEY,
            cst_source_action TEXT NOT NULL,
            cst_updated_at TEXT NOT NULL,
            cst_snapshot_json TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS cst_restriction_rules (
            clause_id TEXT NOT NULL,
            cst_block_reason TEXT NOT NULL,
            cst_win_start TEXT NOT NULL,
            cst_win_end TEXT NOT NULL,
            cst_is_blocked INTEGER NOT NULL,
            PRIMARY KEY (clause_id, cst_win_start)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS cst_telemetry_feed (
            clause_id TEXT NOT NULL,
            cst_obs_val REAL NOT NULL,
            cst_obs_unit TEXT NOT NULL,
            cst_schema_ver TEXT NOT NULL,
            cst_sampled_at TEXT NOT NULL,
            cst_arrived_at TEXT NOT NULL,
            cst_exp_arm TEXT NOT NULL,
            cst_arm_impr INTEGER NOT NULL,
            cst_arm_fail INTEGER NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS cst_issued_receipts (
            cst_receipt_id TEXT PRIMARY KEY,
            cst_issued_at TEXT NOT NULL,
            cst_query_text TEXT NOT NULL,
            cst_outcome_code TEXT NOT NULL,
            cst_editions_json TEXT NOT NULL,
            cst_edition_digest TEXT NOT NULL,
            cst_result_ids_json TEXT NOT NULL,
            cst_feedback_cnt INTEGER NOT NULL DEFAULT 0,
            cst_owner_user_id TEXT NOT NULL DEFAULT ''
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS cst_runtime_state (
            cst_state_key TEXT PRIMARY KEY,
            cst_state_json TEXT NOT NULL,
            cst_updated_at TEXT NOT NULL
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_cst_tel_item ON cst_telemetry_feed (clause_id, cst_sampled_at)",
        "CREATE INDEX IF NOT EXISTS idx_cst_rest_item ON cst_restriction_rules (clause_id, cst_is_blocked)",
    )


class CustomsRagLedger:
    """管理保税仓拆拼箱规程对话问答的 SQLite WAL 连接、表结构初始化与状态统计。"""

    def __init__(self, db_path: Path) -> None:
        self.cst_db_path = Path(db_path)
        self.cst_db_path.parent.mkdir(parents=True, exist_ok=True)
        self._cst_conn: sqlite3.Connection = sqlite3.connect(
            str(self.cst_db_path),
            check_same_thread=False,
            timeout=15.0,
        )
        self._cst_conn.execute("PRAGMA journal_mode=WAL")
        self._cst_conn.execute("PRAGMA synchronous=NORMAL")
        self._cst_conn.execute("PRAGMA foreign_keys=ON")
        self._cst_conn.execute("PRAGMA busy_timeout=5000")
        self.initialize_cst_schema()

    @property
    def connection(self) -> sqlite3.Connection:
        return self._cst_conn

    def initialize_cst_schema(self, init_at: str = "2026-12-01T00:00:00Z") -> None:
        with self._cst_conn:
            for ddl_sql in _build_cst_schema_statements():
                self._cst_conn.execute(ddl_sql)
            # 旧快照库升级：回执归属审单员列后补（新库 DDL 已含该列）。
            cst_rcpt_cols = {str(r[1]) for r in self._cst_conn.execute("PRAGMA table_info(cst_issued_receipts)")}
            if "cst_owner_user_id" not in cst_rcpt_cols:
                self._cst_conn.execute(
                    "ALTER TABLE cst_issued_receipts ADD COLUMN cst_owner_user_id TEXT NOT NULL DEFAULT ''"
                )
            for slot_name in CST_EDITION_SLOTS:
                self._cst_conn.execute(
                    "INSERT OR IGNORE INTO cst_edition_ledger (cst_domain_slot, cst_generation, cst_updated_at) VALUES (?, ?, ?)",
                    (slot_name, 1, init_at),
                )

    def fetch_cst_counts(self) -> Dict[str, int]:
        """返回关键表当前记录数，用于健康检查与运维巡检。"""
        table_map = {
            "lexicon_rules": "cst_lexicon_rules",
            "clauses": "cst_active_clauses",
            "staged_rows": "cst_staged_clauses",
            "snapshots": "cst_catalog_snapshots",
            "restrictions": "cst_restriction_rules",
            "telemetry_points": "cst_telemetry_feed",
            "receipts": "cst_issued_receipts",
        }
        counts: Dict[str, int] = {}
        for label, tbl_name in table_map.items():
            row = self._cst_conn.execute(f"SELECT COUNT(1) FROM {tbl_name}").fetchone()
            counts[label] = int(row[0]) if row else 0
        return counts

    def read_cst_journal_mode(self) -> str:
        row = self._cst_conn.execute("PRAGMA journal_mode").fetchone()
        return str(row[0]).lower() if row else "unknown"

    def close(self) -> None:
        if self._cst_conn is not None:
            self._cst_conn.close()
