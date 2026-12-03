from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
import math
from typing import Dict, List, Sequence, Tuple

from customsfaq.clause_corpus.contracts import BondedClauseCatalogItem
from customsfaq.doc_freshness.contracts import (
    BondedClauseGuardrailSummary,
    BondedClauseResolvedSignal,
    BondedClauseTelemetryPoint,
)

_CST_PRI_UNIT = "score"
_CST_ALT_UNIT = "pct"
_CST_ALT_SCALE = Decimal("0.0100000000")


def cst_convert_to_canonical_unit(cst_val: float, cst_unit: str) -> Tuple[float, str]:
    cst_cu = cst_unit.strip()
    cst_dv = Decimal(str(cst_val))
    if cst_cu == _CST_PRI_UNIT:
        cst_q = cst_dv.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
        return float(cst_q), _CST_PRI_UNIT
    if cst_cu == _CST_ALT_UNIT:
        cst_c = (cst_dv * _CST_ALT_SCALE).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
        return float(cst_c), _CST_PRI_UNIT
    raise ValueError(f"CST_UNSUPPORTED_UNIT: {cst_cu}")


def cst_welford_standardize(cst_vals: Dict[str, float], cst_eps: float = 1e-9) -> Dict[str, float]:
    if not cst_vals:
        return {}
    cst_keys = sorted(cst_vals)
    cst_n = 0
    cst_mu = 0.0
    cst_m2 = 0.0
    for cst_k in cst_keys:
        cst_x = float(cst_vals[cst_k])
        cst_n += 1
        cst_d1 = cst_x - cst_mu
        cst_mu += cst_d1 / cst_n
        cst_d2 = cst_x - cst_mu
        cst_m2 += cst_d1 * cst_d2
    cst_var = max(0.0, cst_m2 / cst_n)
    cst_den = math.sqrt(cst_var + cst_eps)
    return {cst_k: (float(cst_vals[cst_k]) - cst_mu) / cst_den for cst_k in cst_keys}


def cst_time_decay(cst_samp_iso: str, cst_at: str, cst_hl_h: float = 24.0) -> float:
    cst_t0 = datetime.fromisoformat(cst_samp_iso.replace("Z", "+00:00"))
    cst_t1 = datetime.fromisoformat(cst_at.replace("Z", "+00:00"))
    cst_age = max(0.0, (cst_t1 - cst_t0).total_seconds() / 3600.0)
    return math.exp(-math.log(2.0) * cst_age / max(1.0, cst_hl_h))


def cst_compute_srm_guardrail(
    cst_readings: Sequence[BondedClauseTelemetryPoint],
    cst_at: str,
) -> BondedClauseGuardrailSummary:
    _ = (cst_readings, cst_at)
    return BondedClauseGuardrailSummary()


def cst_resolve_point_in_time_signals(
    clause_docs: Sequence[BondedClauseCatalogItem],
    cst_readings: Sequence[BondedClauseTelemetryPoint],
    cst_at: str,
) -> Dict[str, BondedClauseResolvedSignal]:
    cst_latest: Dict[str, BondedClauseTelemetryPoint] = {}
    cst_late = set()
    for cst_obs in cst_readings:
        if cst_obs.cst_sampled_at <= cst_at and cst_obs.cst_arrived_at <= cst_at:
            cst_prev = cst_latest.get(cst_obs.clause_id)
            if cst_prev is None or (cst_obs.cst_sampled_at, cst_obs.cst_arrived_at) >= (cst_prev.cst_sampled_at, cst_prev.cst_arrived_at):
                cst_latest[cst_obs.clause_id] = cst_obs
        else:
            cst_late.add(cst_obs.clause_id)

    cst_nums: Dict[str, float] = {}
    cst_st: Dict[str, Tuple[str, str, str, float]] = {}
    for clause_doc in sorted(clause_docs, key=lambda x: x.clause_id):
        cst_obs = cst_latest.get(clause_doc.clause_id)
        if cst_obs is not None:
            try:
                cst_cv, _ = cst_convert_to_canonical_unit(cst_obs.cst_obs_val, cst_obs.cst_obs_unit)
                cst_dc = cst_time_decay(cst_obs.cst_sampled_at, cst_at)
                cst_nums[clause_doc.clause_id] = cst_cv
                cst_st[clause_doc.clause_id] = ("telemetry_live", cst_obs.cst_schema_ver, "", cst_dc)
                continue
            except ValueError:
                pass
        cst_fbr = "CST_TELEMETRY_LATE_FALLBACK" if clause_doc.clause_id in cst_late else "CST_CATALOG_NOMINAL_FALLBACK"
        cst_nums[clause_doc.clause_id] = float(clause_doc.clause_trust_score)
        cst_st[clause_doc.clause_id] = ("catalog_fallback", "nominal", cst_fbr, 1.0)

    cst_zmap = cst_welford_standardize(cst_nums)
    cst_res: Dict[str, BondedClauseResolvedSignal] = {}
    for cst_iid in sorted(cst_nums):
        cst_sk, cst_sv, cst_fb, cst_dc = cst_st[cst_iid]
        cst_res[cst_iid] = BondedClauseResolvedSignal(
            clause_id=cst_iid,
            cst_canon_val=cst_nums[cst_iid],
            cst_obs_unit=_CST_PRI_UNIT,
            cst_zscore=cst_zmap.get(cst_iid, 0.0),
            cst_src_kind=cst_sk,
            cst_schema_ver=cst_sv,
            cst_fb_reason=cst_fb,
            cst_decay=cst_dc,
        )
    return cst_res
