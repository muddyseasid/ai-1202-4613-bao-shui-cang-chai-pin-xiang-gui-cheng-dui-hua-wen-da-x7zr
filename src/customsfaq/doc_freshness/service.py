import sqlite3
from typing import Any, Dict, List, Sequence

from customsfaq.clause_corpus.contracts import BondedClauseCatalogItem
from customsfaq.doc_freshness.contracts import BondedClauseSignalBundle, BondedClauseTelemetryPoint
from customsfaq.doc_freshness.revision_feed import (
    cst_compute_srm_guardrail,
    cst_convert_to_canonical_unit,
    cst_resolve_point_in_time_signals,
)


class BondedClauseTelemetryService:
    def __init__(self, cst_conn: sqlite3.Connection) -> None:
        self._cst_conn = cst_conn

    def current_cst_tel_gen(self) -> int:
        cst_row = self._cst_conn.execute(
            "SELECT cst_generation FROM cst_edition_ledger WHERE cst_domain_slot = ?",
            ("telemetry",),
        ).fetchone()
        return int(cst_row[0]) if cst_row else 1

    def active_cst_schema(self) -> str:
        cst_row = self._cst_conn.execute(
            "SELECT cst_state_json FROM cst_runtime_state WHERE cst_state_key = ?",
            ("cst_telemetry_schema",),
        ).fetchone()
        return str(cst_row[0]) if cst_row else "v2"

    def list_cst_points(self) -> List[BondedClauseTelemetryPoint]:
        cst_rows = self._cst_conn.execute(
            "SELECT clause_id, cst_obs_val, cst_obs_unit, cst_schema_ver, cst_sampled_at, cst_arrived_at, cst_exp_arm, cst_arm_impr, cst_arm_fail "
            "FROM cst_telemetry_feed ORDER BY cst_sampled_at ASC, cst_arrived_at ASC"
        ).fetchall()
        return [
            BondedClauseTelemetryPoint(
                clause_id=r[0],
                cst_obs_val=float(r[1]),
                cst_obs_unit=r[2],
                cst_schema_ver=r[3],
                cst_sampled_at=r[4],
                cst_arrived_at=r[5],
                cst_exp_arm=r[6],
                cst_arm_impr=int(r[7]),
                cst_arm_fail=int(r[8]),
            )
            for r in cst_rows
        ]

    def ingest_cst_point(self, cst_payload: Dict[str, Any], cst_at: str) -> Dict[str, Any]:
        cst_tid = str(cst_payload.get("clause_id", cst_payload.get("item_id", ""))).strip()
        cst_u = str(cst_payload.get("unit", "score")).strip()
        cst_sv = str(cst_payload.get("schema_ver", "v2")).strip()
        cst_sa = str(cst_payload.get("sampled_at", cst_at)).strip()
        cst_ia = str(cst_payload.get("ingested_at", cst_at)).strip()
        cst_rv = float(cst_payload.get("value", cst_payload.get("raw_value", 0.0)))
        cst_cv, cst_cu = cst_convert_to_canonical_unit(cst_rv, cst_u)
        cst_arm = str(cst_payload.get("arm", "")).strip()
        cst_exp = int(cst_payload.get("exposures", 0))
        cst_fl = int(cst_payload.get("failures", 0))
        if not cst_tid:
            raise ValueError("CST_MISSING_TELEMETRY_ID")
        with self._cst_conn:
            self._cst_conn.execute(
                "INSERT INTO cst_telemetry_feed "
                "(clause_id, cst_obs_val, cst_obs_unit, cst_schema_ver, cst_sampled_at, cst_arrived_at, cst_exp_arm, cst_arm_impr, cst_arm_fail) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (cst_tid, cst_rv, cst_u, cst_sv, cst_sa, cst_ia, cst_arm, cst_exp, cst_fl),
            )
            self._cst_conn.execute(
                "INSERT INTO cst_runtime_state (cst_state_key, cst_state_json, cst_updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(cst_state_key) DO UPDATE SET cst_state_json=excluded.cst_state_json, cst_updated_at=excluded.cst_updated_at",
                ("cst_telemetry_schema", cst_sv, cst_at),
            )
            self._cst_conn.execute(
                "UPDATE cst_edition_ledger SET cst_generation = cst_generation + 1, cst_updated_at = ? WHERE cst_domain_slot = ?",
                (cst_at, "telemetry"),
            )
        return {
            "clause_id": cst_tid,
            "canonical_value": cst_cv,
            "canonical_unit": cst_cu,
            "schema_ver": cst_sv,
            "telemetry_generation": self.current_cst_tel_gen(),
        }

    def resolve_cst_bundle(self, clause_docs: Sequence[BondedClauseCatalogItem], cst_at: str) -> BondedClauseSignalBundle:
        cst_readings = self.list_cst_points()
        cst_res = cst_resolve_point_in_time_signals(clause_docs, cst_readings, cst_at)
        cst_grd = cst_compute_srm_guardrail(cst_readings, cst_at)
        return BondedClauseSignalBundle(
            cst_tel_gen=self.current_cst_tel_gen(),
            cst_active_schema=self.active_cst_schema(),
            cst_signals=cst_res,
            cst_guardrail=cst_grd,
        )
