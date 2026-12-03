from dataclasses import dataclass, field
from typing import Any, Dict


@dataclass(frozen=True)
class BondedClauseTelemetryPoint:
    clause_id: str
    cst_obs_val: float
    cst_obs_unit: str
    cst_schema_ver: str
    cst_sampled_at: str
    cst_arrived_at: str
    cst_exp_arm: str = ""
    cst_arm_impr: int = 0
    cst_arm_fail: int = 0

    def serialize_cst_point(self) -> Dict[str, Any]:
        return {
            "clause_id": self.clause_id,
            "raw_value": self.cst_obs_val,
            "unit": self.cst_obs_unit,
            "schema_ver": self.cst_schema_ver,
            "sampled_at": self.cst_sampled_at,
            "ingested_at": self.cst_arrived_at,
            "arm": self.cst_exp_arm,
            "exposures": self.cst_arm_impr,
            "failures": self.cst_arm_fail,
        }


@dataclass(frozen=True)
class BondedClauseResolvedSignal:
    clause_id: str
    cst_canon_val: float
    cst_obs_unit: str
    cst_zscore: float
    cst_src_kind: str
    cst_schema_ver: str
    cst_fb_reason: str = ""
    cst_decay: float = 1.0

    def serialize_cst_signal(self) -> Dict[str, Any]:
        return {
            "clause_id": self.clause_id,
            "canonical_value": round(self.cst_canon_val, 6),
            "unit": self.cst_obs_unit,
            "z_score": round(self.cst_zscore, 6),
            "source_kind": self.cst_src_kind,
            "schema_ver": self.cst_schema_ver,
            "fallback_reason": self.cst_fb_reason,
            "decay_factor": round(self.cst_decay, 6),
        }


@dataclass(frozen=True)
class BondedClauseGuardrailSummary:
    cst_ctrl_n: int = 0
    cst_trt_n: int = 0
    cst_trt_fail: int = 0
    cst_chi2: float = 0.0
    cst_fail_rate: float = 0.0
    cst_breached: bool = False
    cst_breach_msg: str = ""

    def serialize_cst_guardrail(self) -> Dict[str, Any]:
        return {
            "control_exposures": self.cst_ctrl_n,
            "treatment_exposures": self.cst_trt_n,
            "treatment_failures": self.cst_trt_fail,
            "srm_chi2": round(self.cst_chi2, 6),
            "failure_rate": round(self.cst_fail_rate, 6),
            "breached": self.cst_breached,
            "breach_reason": self.cst_breach_msg,
        }


@dataclass(frozen=True)
class BondedClauseSignalBundle:
    cst_tel_gen: int
    cst_active_schema: str
    cst_signals: Dict[str, BondedClauseResolvedSignal] = field(default_factory=dict)
    cst_guardrail: BondedClauseGuardrailSummary = field(default_factory=BondedClauseGuardrailSummary)

    def serialize_cst_bundle(self) -> Dict[str, Any]:
        return {
            "telemetry_generation": self.cst_tel_gen,
            "active_schema": self.cst_active_schema,
            "signals": {k: v.serialize_cst_signal() for k, v in sorted(self.cst_signals.items())},
            "guardrail": self.cst_guardrail.serialize_cst_guardrail(),
        }
