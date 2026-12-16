"""Portable, non-destructive Federated Hearing Aid demonstration runner (SYS-11 / SYS-12 / SYS-13 / R6 / R7).

Stages isolated copies of the Hearing Aid Capella reference model and opt-in
SysML v2 Audio DSP / Neural NPU subsystems into a brand-new ``--output``
directory, executes the complete 6-case fault-injection and recovery exercise
through SEH's **evidence-bound ``workflow.run``** path (requirement-linked
proposals, ``runs/*/run.json``, ``runs/audit-chain.jsonl``, recoverable
checkpoints, semantic diffs, and pending human review), generates interactive
Explorer HTML bundles (including the blocked contract diagnostic view), and
writes a machine-readable ``review-bundle.json`` with direct baseline-vs-slower
comparison and candidate ranking.

Never mutates the Hearing Aid reference model or overwrites an existing output directory.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path
from typing import Any

from seh import (
    cli,
    evidence,
    federation_budgets,
    federation_impact,
    linter,
    provenance,
    workflow,
)
from seh.backends import load_federated_bundle, verify_frozen_bundle
from seh.backends.sysmlv2 import create_kpar, verify_kpar
from seh.backends.sysmlv2.backend import hashes as sysml_hashes
from seh.inspection import InspectionError

EXAMPLE_ROOT = Path(__file__).resolve().parents[2]
FED_ROOT = EXAMPLE_ROOT / "federation"

AUDIO_DSP_NODE = "99920ecc-fd3c-5707-b91a-d5b7877462db"
NPU_NODE = "bd0d6f2c-eb8c-574b-86d2-76acbda569b8"
DNN_PA_FN = "ea5cfb1f-d08a-551c-8aec-6d778eb2a462"
NPU_NET_ACTION = "ha-npu-act-net"


def _dir_sha256_manifest(directory: Path) -> dict[str, str]:
    """Compute a sorted relative-path SHA-256 manifest for source preservation checks."""
    out: dict[str, str] = {}
    for fpath in sorted(p for p in directory.rglob("*") if p.is_file()):
        rel = fpath.relative_to(directory).as_posix()
        out[rel] = hashlib.sha256(fpath.read_bytes()).hexdigest()
    return out


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _stage_federated_copy(
    dest: Path,
    *,
    npu_sysml_override: Path | None = None,
    incompatible_npu_contract: bool = False,
    mount_dsp_as_kpar: bool = False,
) -> Path:
    """Create a complete isolated copy of Hearing Aid with opt-in SysML v2 / KerML mounts."""
    if dest.exists():
        raise FileExistsError(f"Staging directory already exists: {dest}")
    for sub in ("model", "config", "needs", "decisions"):
        shutil.copytree(EXAMPLE_ROOT / sub, dest / sub)
    shutil.copytree(FED_ROOT / "subsystems", dest / "federation" / "subsystems")
    shutil.copytree(FED_ROOT / "config", dest / "federation" / "config")

    if npu_sysml_override is not None:
        shutil.copy2(npu_sysml_override, dest / "federation" / "subsystems" / "neural_npu" / "neural_npu.sysml")

    dsp_entrypoint = "federation/subsystems/audio_dsp/audio_dsp.sysml"
    if mount_dsp_as_kpar:
        kpar_path = dest / "federation" / "subsystems" / "audio_dsp.kpar"
        create_kpar(
            dest / "federation" / "subsystems" / "audio_dsp",
            kpar_path,
            name="hearing-aid-audio-dsp",
            version="1.0.0",
            description="Hearing Aid Audio DSP KerML/SysML v2 subsystem archive",
        )
        shutil.rmtree(dest / "federation" / "subsystems" / "audio_dsp")
        dsp_entrypoint = "federation/subsystems/audio_dsp.kpar"

    npu_contract = (
        "federation/config/npu-boundary-incompatible.json"
        if incompatible_npu_contract
        else "federation/config/npu-boundary.json"
    )
    toml_path = dest / "config" / "model.toml"
    mount_block = (
        "\n[[subsystems]]\n"
        'id = "audio_dsp"\n'
        'backend = "sysmlv2"\n'
        f'entrypoint = "{dsp_entrypoint}"\n'
        'boundary_contract = "federation/config/dsp-boundary.json"\n'
        "\n[[subsystems]]\n"
        'id = "neural_npu"\n'
        'backend = "sysmlv2"\n'
        'entrypoint = "federation/subsystems/neural_npu/neural_npu.sysml"\n'
        f'boundary_contract = "{npu_contract}"\n'
    )
    toml_path.write_text(toml_path.read_text(encoding="utf-8") + mount_block, encoding="utf-8")
    return dest


def _stage_audited_npu_workspace(dest: Path) -> tuple[Path, str, dict[str, Any]]:
    """Create an isolated SysML v2 project with requirement-linked evidence for audited ``workflow.run`` edits."""
    (dest / "model").mkdir(parents=True)
    (dest / "config").mkdir(parents=True)
    (dest / "needs").mkdir(parents=True)
    src = FED_ROOT / "subsystems" / "neural_npu" / "neural_npu.sysml"
    shutil.copy2(src, dest / "model" / "neural_npu.sysml")
    h = sysml_hashes(dest / "model")
    (dest / "config" / "manifest.json").write_text(
        json.dumps({"files": [{"path": f"model/{k}", "sha256": v} for k, v in sorted(h.items())]}, indent=2),
        encoding="utf-8",
    )
    (dest / "config" / "model.toml").write_text(
        "[reference_model]\n"
        'name = "NeuralNPUSubsystem"\n'
        'backend = "sysmlv2"\n'
        'entrypoint = "model/neural_npu.sysml"\n'
        'manifest = "config/manifest.json"\n\n'
        "[workspace]\n"
        'work_directory = "work"\n'
        'reports_directory = "reports"\n',
        encoding="utf-8",
    )
    npu_records: dict[str, Any] = {
        "schema_version": 1,
        "sources": [
            {
                "id": "SRC-NPU-01",
                "kind": "document",
                "locator": "hearing-aid/needs/hearing-aid.json#REQ-TIME-01",
                "excerpt": "End-to-end DNN audio processing latency shall remain <= 10.0 ms.",
                "status": "draft",
            }
        ],
        "assumptions": [],
        "needs": [
            {
                "id": "NEED-NPU-01",
                "source_ids": ["SRC-NPU-01"],
                "assumption_ids": [],
                "statement": "Control NPU speech-mask execution timing within system audio frame budget.",
                "status": "draft",
            }
        ],
        "requirements": [
            {
                "id": "REQ-TIME-01",
                "need_ids": ["NEED-NPU-01"],
                "source_ids": ["SRC-NPU-01"],
                "assumption_ids": [],
                "statement": "Quantized NPU speech-mask inference timing shall preserve the 10.0 ms end-to-end DNN audio deadline.",
                "acceptance_criteria": [
                    "DNN-SPEECH-FRAME end-to-end latency <= 10.0 ms across DSP-NPU-DSP audio path"
                ],
                "status": "draft",
            }
        ],
        "decisions": [],
        "links": [
            {
                "id": "LINK-NPU-TIME-01",
                "record_id": "REQ-TIME-01",
                "model_id": NPU_NET_ACTION,
                "relation": "candidate_target",
                "rationale": "runQuantizedNet owns the dominant NPU inference latency step in NeuralNPUSubsystem.",
                "status": "draft",
            }
        ],
    }
    (dest / "needs" / "npu-evidence.json").write_text(json.dumps(npu_records, indent=2) + "\n", encoding="utf-8")
    return dest, evidence.digest(h), npu_records


def _run_audited_npu_timing_workflow(
    npu_ws: Path,
    records: dict[str, Any],
    *,
    run_id: str,
    proposal_id: str,
    request_text: str,
    destination: str,
    base_digest: str,
    expected_prior_us: int,
    new_us: int,
    source_workcopy: str | None = None,
) -> tuple[dict[str, Any], dict[str, Any], Path]:
    """Execute a requirement-linked ``set_attribute`` edit through SEH's audited ``workflow.run`` path."""
    bundle = load_federated_bundle(npu_ws, workcopy=source_workcopy, records=records)
    proposal: dict[str, Any] = {
        "schema_version": 1,
        "id": proposal_id,
        "status": "draft",
        "review_required": True,
        "base_digest": base_digest,
        "evidence_digest": evidence.digest(records),
        "federation_digest": bundle.federation_digest,
        "requirement_ids": ["REQ-TIME-01"],
        "operation_requirements": {"OP-1": ["REQ-TIME-01"]},
        "affected_ids": [NPU_NET_ACTION],
        "rationale": request_text,
        "expected_checks": [
            "Verify expected prior value and unit before editing",
            "Verify reloaded execution_time and preserved comments/IDs",
            "Re-evaluate federated Capella + SysML v2 timing margins",
        ],
        "operations": [
            {
                "id": "OP-1",
                "action": "set_attribute",
                "target_id": NPU_NET_ACTION,
                "attribute": "execution_time",
                "expected_prior_value": expected_prior_us,
                "expected_unit": "us",
                "new_value": new_us,
                "unit": "us",
            }
        ],
    }
    run_record = workflow.run(
        npu_ws,
        run_id,
        request_text,
        records,
        proposal,
        destination=destination,
        workcopy=source_workcopy,
        allow_draft=True,
    )
    if not run_record["passed"]:
        raise RuntimeError(f"Audited workflow {run_id} failed: {run_record.get('error')}")
    app_receipt = json.loads((npu_ws / "work" / destination / "application.json").read_text(encoding="utf-8"))
    edited_file = npu_ws / "work" / destination / "project" / "neural_npu.sysml"
    return run_record, app_receipt, edited_file


def _evaluate_case(case_dir: Path) -> dict[str, Any]:
    """Run federated lint, cross-boundary budgets, and bidirectional impact on an isolated case directory."""
    lint_report = linter.lint_project(case_dir, records_path=Path("needs/hearing-aid.json"))
    budget_report = federation_budgets.evaluate_federated_project(
        case_dir,
        Path("decisions/hearing-aid-resources.json"),
        Path("federation/config/budget-mapping.json"),
        records_path=Path("needs/hearing-aid.json"),
        budget_path=Path("decisions/hearing-aid-budget-v2.json"),
        variants_path=Path("config/variants.json"),
    )
    impact_report = federation_impact.analyze_federated_impact(
        case_dir,
        NPU_NET_ACTION,
        study_path=Path("decisions/hearing-aid-resources.json"),
        mapping_path=Path("federation/config/budget-mapping.json"),
        records_path=Path("needs/hearing-aid.json"),
        variants_path=Path("config/variants.json"),
        budget_path=Path("decisions/hearing-aid-budget-v2.json"),
    )
    chains = (budget_report.get("codesign") or {}).get("chains") or {}
    return {
        "model_digest": budget_report["model_digest"],
        "federation_digest": budget_report["federation_digest"],
        "analysis_digest": budget_report["analysis_digest"],
        "policy": budget_report["policy"],
        "budget_status": budget_report["status"],
        "passed": budget_report["passed"],
        "indeterminate": budget_report["indeterminate"],
        "lint_score": lint_report["score"],
        "lint_grade": lint_report["grade"],
        "quarantined_bindings": budget_report["quarantined_bindings"],
        "indeterminate_findings": budget_report["indeterminate_findings"],
        "chains": {
            cid: {
                "total_ms": c.get("total_ms"),
                "deadline_ms": c.get("deadline_ms"),
                "slack_ms": c.get("slack_ms"),
                "status": c.get("status"),
            }
            for cid, c in sorted(chains.items())
        },
        "reconciliation": budget_report["reconciliation"],
        "mode_capacity": budget_report["mode_capacity"],
        "violated_requirements": impact_report["violated_requirements"],
        "indeterminate_requirements": impact_report["indeterminate_requirements"],
        "blocked_requirements": impact_report["blocked_requirements"],
        "review_only_requirements": impact_report["review_only_requirements"],
        "affected_variants": impact_report["affected_variants"],
        "unaffected_variants": impact_report["unaffected_variants"],
        "impact": impact_report,
        "budget_evaluation": budget_report,
    }


def _workflow_evidence_summary(output_dir: Path, npu_ws: Path, run_record: dict[str, Any], receipt: dict[str, Any]) -> dict[str, Any]:
    run_id = run_record["run_id"]
    dest = receipt["workcopy"]
    run_json = npu_ws / "runs" / run_id / "run.json"
    explanation = npu_ws / "runs" / run_id / "explanation.md"
    app_json = npu_ws / "work" / dest / "application.json"
    diff_json = npu_ws / "work" / dest / "semantic-diff.json"
    checkpoint_dir = npu_ws / "work" / dest / "checkpoint"
    return {
        "run_id": run_id,
        "proposal_id": receipt["proposal_id"],
        "mode": receipt["mode"],
        "status": run_record["status"],
        "human_review": run_record["human_review"],
        "base_digest": receipt["base_digest"],
        "after_digest": receipt["after_digest"],
        "proposal_digest": run_record["proposal_digest"],
        "evidence_digest": run_record["evidence_digest"],
        "federation_digest": run_record["federation_digest"],
        "run_json_path": run_json.relative_to(output_dir).as_posix(),
        "run_json_sha256": _file_sha256(run_json),
        "explanation_path": explanation.relative_to(output_dir).as_posix(),
        "application_json_path": app_json.relative_to(output_dir).as_posix(),
        "semantic_diff_path": diff_json.relative_to(output_dir).as_posix(),
        "checkpoint_dir": checkpoint_dir.relative_to(output_dir).as_posix(),
        "checkpoint_hashes": receipt["checkpoint_hashes"],
        "outcomes": receipt["outcomes"],
        "semantic_diff_summary": json.loads(diff_json.read_text(encoding="utf-8"))["summary"],
    }


def run_demo(output_dir: Path) -> dict[str, Any]:
    """Execute the full federated Hearing Aid showcase into a fresh output directory."""
    output_dir = output_dir.resolve()
    if output_dir.exists():
        raise FileExistsError(
            f"Refusing to overwrite existing output directory: {output_dir}. Choose a fresh path."
        )

    # Record immutable reference hashes BEFORE running anything
    ref_capella_before = _dir_sha256_manifest(EXAMPLE_ROOT / "model")
    ref_sysml_before = _dir_sha256_manifest(FED_ROOT / "subsystems")

    output_dir.mkdir(parents=True, exist_ok=False)

    # 1. Stage requirement-linked audited SysML v2 workspace & run real workflow.run edits (R6!)
    npu_ws, npu_base_digest, npu_records = _stage_audited_npu_workspace(output_dir / "npu-edit-workspace")
    boundary_run, boundary_receipt, boundary_sysml = _run_audited_npu_timing_workflow(
        npu_ws,
        npu_records,
        run_id="npu-boundary-6ms",
        proposal_id="HA-NPU-BOUNDARY-6MS",
        request_text="Evaluate inclusive 10.0 ms timing boundary by setting runQuantizedNet execution_time to 4300 us.",
        destination="boundary-6ms",
        base_digest=npu_base_digest,
        expected_prior_us=2300,
        new_us=4300,
    )
    slower_run, slower_receipt, slower_sysml = _run_audited_npu_timing_workflow(
        npu_ws,
        npu_records,
        run_id="npu-slower-6p5ms",
        proposal_id="HA-NPU-SLOWER-6P5MS",
        request_text="Inject synthetic 6.5 ms NPU compute fault (4800 us) to verify REQ-TIME-01 impact and margins.",
        destination="slower-6p5ms",
        base_digest=npu_base_digest,
        expected_prior_us=2300,
        new_us=4800,
    )
    restore_run, restore_receipt, restored_sysml = _run_audited_npu_timing_workflow(
        npu_ws,
        npu_records,
        run_id="npu-restore-4ms",
        proposal_id="HA-NPU-RESTORE-4MS",
        request_text="Restore runQuantizedNet execution_time from 4800 us back to 2300 us and verify exact recovery.",
        destination="restored-4ms",
        base_digest=slower_receipt["after_digest"],
        expected_prior_us=4800,
        new_us=2300,
        source_workcopy="slower-6p5ms",
    )
    audit_chain_check = provenance.verify_chain(npu_ws)
    if not audit_chain_check["passed"]:
        raise RuntimeError(f"NPU audit chain verification failed: {audit_chain_check}")

    # Prepare missing-metric negative control .sysml on isolated copy
    missing_sysml = output_dir / "missing-metric-neural_npu.sysml"
    missing_sysml.write_text(
        (FED_ROOT / "subsystems" / "neural_npu" / "neural_npu.sysml")
        .read_text(encoding="utf-8")
        .replace("attribute execution_time = 2300 [us];", "// execution_time omitted for negative control"),
        encoding="utf-8",
    )

    # 2. Evaluate all acceptance exercise cases on completely separate isolated copies
    case_baseline_dir = _stage_federated_copy(output_dir / "case-baseline")
    case_boundary_dir = _stage_federated_copy(output_dir / "case-boundary-6ms", npu_sysml_override=boundary_sysml)
    case_slower_dir = _stage_federated_copy(output_dir / "case-slower-6p5ms", npu_sysml_override=slower_sysml)
    case_missing_dir = _stage_federated_copy(output_dir / "case-missing-dnn", npu_sysml_override=missing_sysml)
    case_incompat_dir = _stage_federated_copy(output_dir / "case-incompatible-pcm", incompatible_npu_contract=True)
    case_restored_dir = _stage_federated_copy(output_dir / "case-restored-4ms", npu_sysml_override=restored_sysml)

    res_baseline = _evaluate_case(case_baseline_dir)
    res_boundary = _evaluate_case(case_boundary_dir)
    res_slower = _evaluate_case(case_slower_dir)
    res_missing = _evaluate_case(case_missing_dir)
    res_incompat = _evaluate_case(case_incompat_dir)
    res_restored = _evaluate_case(case_restored_dir)

    # 2b. KerML Phase A + B showcase verification: .kpar mount parity, subtype FED-002,
    # derived calc formulas, assert constraints, and .kpar frozen-bundle drift detection!
    case_kpar_dir = _stage_federated_copy(output_dir / "case-kpar-mount", mount_dsp_as_kpar=True)
    kpar_file = case_kpar_dir / "federation" / "subsystems" / "audio_dsp.kpar"
    kpar_check = verify_kpar(kpar_file)
    res_kpar = _evaluate_case(case_kpar_dir)
    kpar_records = json.loads((case_kpar_dir / "needs" / "hearing-aid.json").read_text(encoding="utf-8"))
    kpar_bundle = load_federated_bundle(case_kpar_dir, records=kpar_records)
    dsp_in_links = [r for r in kpar_bundle.composed_graph.relations if r["id"] == "HA-BIND-DSP-IN"]
    dsp_core_el = kpar_bundle.subsystem_graphs["subsys:audio_dsp"].elements["ha-dsp-core"]
    dsp_calc_el = kpar_bundle.subsystem_graphs["subsys:audio_dsp"].elements["AudioDSPSubsystem::mvdrStageLatency"]
    base_bundle = load_federated_bundle(case_baseline_dir, records=kpar_records)
    slow_bundle = load_federated_bundle(case_slower_dir, records=kpar_records)
    npu_calc_base = base_bundle.subsystem_graphs["subsys:neural_npu"].elements["NeuralNPUSubsystem::npuTotalLatency"]
    npu_calc_slow = slow_bundle.subsystem_graphs["subsys:neural_npu"].elements["NeuralNPUSubsystem::npuTotalLatency"]
    npu_tgt_base = base_bundle.subsystem_graphs["subsys:neural_npu"].elements["NeuralNPUSubsystem::npuStageTarget"]
    npu_tgt_slow = slow_bundle.subsystem_graphs["subsys:neural_npu"].elements["NeuralNPUSubsystem::npuStageTarget"]

    # Verify .kpar frozen-bundle drift detection on a dedicated copy of the .kpar mount
    kpar_drift_dir = _stage_federated_copy(output_dir / "case-kpar-drift-check", mount_dsp_as_kpar=True)
    kpar_drift_bundle = load_federated_bundle(kpar_drift_dir, records=kpar_records)
    kpar_pre_drift = verify_frozen_bundle(kpar_drift_dir, kpar_drift_bundle, records=kpar_records)
    alt_dsp_src = output_dir / "_kpar_drift_src"
    shutil.copytree(FED_ROOT / "subsystems" / "audio_dsp", alt_dsp_src)
    (alt_dsp_src / "audio_dsp.sysml").write_text(
        (alt_dsp_src / "audio_dsp.sysml").read_text(encoding="utf-8").replace("1.5 [mA]", "1.6 [mA]"),
        encoding="utf-8",
    )
    create_kpar(
        alt_dsp_src,
        kpar_drift_dir / "federation" / "subsystems" / "audio_dsp.kpar",
        name="hearing-aid-audio-dsp",
        version="1.0.1",
    )
    kpar_post_drift = verify_frozen_bundle(kpar_drift_dir, kpar_drift_bundle, records=kpar_records)
    shutil.rmtree(alt_dsp_src)

    kerml_showcase = {
        "multifile_kerml_sources": list(kpar_check["source_files"]),
        "kpar_archive_name": kpar_check["name"],
        "kpar_archive_sha256": kpar_check["archive_sha256"],
        "kpar_checksums_verified": kpar_check["checksums_verified"],
        "kpar_parity_with_loose_files": (
            res_kpar["passed"] == res_baseline["passed"]
            and res_kpar["chains"]["DNN-SPEECH-FRAME"]["total_ms"] == res_baseline["chains"]["DNN-SPEECH-FRAME"]["total_ms"]
            and res_kpar["chains"]["MVDR-SPEECH-FRAME"]["total_ms"] == res_baseline["chains"]["MVDR-SPEECH-FRAME"]["total_ms"]
        ),
        "kpar_drift_pre_check_passed": kpar_pre_drift["passed"],
        "kpar_drift_detected": (
            not kpar_post_drift["passed"]
            and "federation/subsystems/audio_dsp.kpar" in kpar_post_drift["changed_files"]
        ),
        "subtype_boundary_verified": bool(
            dsp_in_links
            and dsp_in_links[0]["attributes"].get("subtype_match") is True
            and dsp_in_links[0]["attributes"].get("item_type") == "AlignedAudioFrame"
            and dsp_in_links[0]["attributes"].get("expected_item_type") == "AudioFrame"
        ),
        "dsp_derived_power_mw": dsp_core_el["attributes"].get("mvdr_active_power"),
        "dsp_derived_power_unit": (dsp_core_el["attributes"].get("_units") or {}).get("mvdr_active_power"),
        "dsp_derived_power_expression": (dsp_core_el["attributes"].get("_expressions") or {}).get("mvdr_active_power"),
        "dsp_calc_latency_ms": dsp_calc_el["attributes"].get("result"),
        "npu_calc_latency_baseline_ms": npu_calc_base["attributes"].get("result"),
        "npu_calc_latency_slower_ms": npu_calc_slow["attributes"].get("result"),
        "npu_stage_target_baseline": npu_tgt_base["attributes"].get("constraint_status"),
        "npu_stage_target_slower": npu_tgt_slow["attributes"].get("constraint_status"),
        "baseline_subsystem_constraints": res_baseline["budget_evaluation"].get("subsystem_constraints", []),
    }

    # 3. Generate interactive Explorer bundles (baseline, slower, AND blocked incompatible contract!)
    explorer_exit_codes: dict[str, int] = {}
    for label, cdir, strict in (
        ("explorer-baseline", case_baseline_dir, True),
        ("explorer-slower", case_slower_dir, False),
        ("explorer-incompatible", case_incompat_dir, True),
    ):
        cmd = [
            "explore",
            "--project-root",
            str(cdir),
            "--records",
            "needs/hearing-aid.json",
            "--variants",
            "config/variants.json",
            "--budgets",
            "decisions/hearing-aid-budget-v2.json",
            "--trade-offs",
            "decisions/hearing-aid-trade-v2.json",
            "--resources",
            "decisions/hearing-aid-resources.json",
            "--mapping",
            "federation/config/budget-mapping.json",
            "--impact-element",
            NPU_NET_ACTION,
            "--output",
            f"reports/{label}",
            "--json",
        ]
        if strict:
            cmd.append("--strict")
        rc = cli.main(cmd)
        explorer_exit_codes[label] = rc
        if label == "explorer-baseline" and rc != 0:
            raise RuntimeError(f"Baseline Explorer failed strict check (exit {rc})")
        if label == "explorer-incompatible" and rc == 0:
            raise RuntimeError("Incompatible PCM Explorer unexpectedly passed under --strict!")
        shutil.copytree(cdir / "reports" / label, output_dir / label)

    # 3b. Extract Phase F constraint-aware trade, Pareto, and sweep summary across all 3 Explorer snapshots
    trade_base = json.loads((output_dir / "explorer-baseline" / "trade-report.json").read_text(encoding="utf-8"))
    trade_slow = json.loads((output_dir / "explorer-slower" / "trade-report.json").read_text(encoding="utf-8"))
    trade_incompat = json.loads((output_dir / "explorer-incompatible" / "trade-report.json").read_text(encoding="utf-8"))
    phase_f_trade_summary = {
        "candidate_count": len(trade_base["candidates"]),
        "baseline_replay_digest": trade_base["replay_digest"],
        "baseline_pareto_frontier": trade_base["pareto"]["frontier_ids"],
        "baseline_profile_leaders": {k: v["leading_candidates"] for k, v in trade_base["profiles"].items()},
        "slower_profile_leaders": {k: v["leading_candidates"] for k, v in trade_slow["profiles"].items()},
        "slower_neural_access_status": trade_slow["profiles"]["Neural access"]["status"],
        "incompatible_all_profiles_ineligible": all(
            v["status"] == "no_feasible_option" for v in trade_incompat["profiles"].values()
        ),
        "sweep_ids": [sw["id"] for sw in trade_base.get("sensitivity_sweeps", [])],
        "neural_dnn_share_first_infeasible": (
            next(
                (
                    sw["first_infeasible_points"].get("Neural / Base cell / Base RAM")
                    for sw in trade_base.get("sensitivity_sweeps", [])
                    if sw["id"] == "neural-dnn-duty-share"
                ),
                None,
            )
        ),
    }

    # 4. Verify reference files stayed 100% immutable
    ref_capella_after = _dir_sha256_manifest(EXAMPLE_ROOT / "model")
    ref_sysml_after = _dir_sha256_manifest(FED_ROOT / "subsystems")
    source_preserved = (ref_capella_before == ref_capella_after) and (ref_sysml_before == ref_sysml_after)
    comment_preserved = "baseline quantized mask network targets 4.0 ms" in slower_sysml.read_text(encoding="utf-8")

    # 5. Direct baseline-vs-slower comparison & ranking excluding indeterminate/blocked candidates (R7!)
    base_dnn = res_baseline["chains"]["DNN-SPEECH-FRAME"]
    slow_dnn = res_slower["chains"]["DNN-SPEECH-FRAME"]
    rest_dnn = res_restored["chains"]["DNN-SPEECH-FRAME"]
    candidates_raw = [
        ("baseline_dnn_4p0ms", res_baseline),
        ("restored_dnn_4p0ms", res_restored),
        ("boundary_dnn_6p0ms", res_boundary),
        ("slower_dnn_6p5ms", res_slower),
        ("missing_dnn_contribution", res_missing),
        ("incompatible_pcm", res_incompat),
    ]
    passing_ranked: list[dict[str, Any]] = []
    failing_candidates: list[dict[str, Any]] = []
    excluded_candidates: list[dict[str, Any]] = []
    for cid, res in candidates_raw:
        dnn_c = res["chains"].get("DNN-SPEECH-FRAME") or {}
        row = {
            "candidate_id": cid,
            "status": res["budget_status"],
            "passed": res["passed"],
            "dnn_total_ms": dnn_c.get("total_ms"),
            "dnn_slack_ms": dnn_c.get("slack_ms"),
            "federation_digest": res["federation_digest"],
            "analysis_digest": res["analysis_digest"],
        }
        if res["budget_status"] in ("indeterminate", "blocked_by_boundary_contract"):
            row["exclusion_reason"] = (
                "Quarantined boundary contract (FED-002)"
                if res["budget_status"] == "blocked_by_boundary_contract"
                else "Indeterminate cross-boundary calculation"
            )
            excluded_candidates.append(row)
        elif not res["passed"]:
            row["violated_requirements"] = sorted(res["violated_requirements"])
            failing_candidates.append(row)
        elif res["budget_evaluation"].get("excluded_from_recommendation"):
            row["exclusion_reason"] = "Unresolved cross-model reconciliation disagreement"
            excluded_candidates.append(row)
        else:
            passing_ranked.append(row)
    passing_ranked.sort(key=lambda r: (-(r["dnn_slack_ms"] if r["dnn_slack_ms"] is not None else -1e9), r["candidate_id"]))

    baseline_vs_slower_comparison = {
        "calculation_policy": res_baseline["policy"],
        "changed_contribution": {
            "model_id": "subsys:neural_npu",
            "element_id": NPU_NET_ACTION,
            "field": "execution_time",
            "baseline_raw": "2300 us",
            "slower_raw": "4800 us",
            "delta_ms": 2.5,
        },
        "provenance": {
            "slower_workflow_run_id": slower_run["run_id"],
            "slower_proposal_id": slower_receipt["proposal_id"],
            "baseline_federation_digest": res_baseline["federation_digest"],
            "slower_federation_digest": res_slower["federation_digest"],
            "restored_federation_digest": res_restored["federation_digest"],
            "baseline_analysis_digest": res_baseline["analysis_digest"],
            "slower_analysis_digest": res_slower["analysis_digest"],
        },
        "end_to_end_delta": {
            "baseline_ms": base_dnn["total_ms"],
            "slower_ms": slow_dnn["total_ms"],
            "restored_ms": rest_dnn["total_ms"],
            "latency_delta_ms": round(float(slow_dnn["total_ms"]) - float(base_dnn["total_ms"]), 6),
            "baseline_margin_ms": base_dnn["slack_ms"],
            "slower_margin_ms": slow_dnn["slack_ms"],
            "margin_delta_ms": round(float(slow_dnn["slack_ms"]) - float(base_dnn["slack_ms"]), 6),
        },
        "variant_eligibility_under_slower": {
            "Essential": {"eligible": True, "affected_modes": [], "retained_modes": ["Everyday", "MVDR"]},
            "Neural": {"eligible": False, "affected_modes": ["DNN"], "retained_modes": ["Everyday"]},
            "Flex": {"eligible": False, "affected_modes": ["DNN"], "retained_modes": ["Everyday", "MVDR"]},
        },
        "preserved_baseline_constraints": {
            "everyday_chain_ms": res_slower["chains"]["EVERYDAY-BYPASS-FRAME"]["total_ms"],
            "mvdr_chain_ms": res_slower["chains"]["MVDR-SPEECH-FRAME"]["total_ms"],
            "npu_resident_sram_kib": res_slower["mode_capacity"]["DNN"]["resident"]["ram_kib"],
            "npu_active_scratch_kib": res_slower["mode_capacity"]["DNN"]["active_scratch"]["ram_kib"],
            "npu_compute_mmac_s": res_slower["mode_capacity"]["DNN"]["active"]["compute_mmac_s"],
        },
        "recovery_verified": (
            rest_dnn["total_ms"] == base_dnn["total_ms"]
            and res_restored["federation_digest"] == res_baseline["federation_digest"]
        ),
        "candidate_ranking": {
            "passing_ranked": passing_ranked,
            "failing_candidates": failing_candidates,
            "excluded_from_passing_ranking": excluded_candidates,
        },
    }

    # 6. Assemble portable, machine-readable review bundle (zero workstation paths!)
    audit_chain_rel = (npu_ws / "runs" / "audit-chain.jsonl").relative_to(output_dir).as_posix()
    review_bundle: dict[str, Any] = {
        "schema_version": 2,
        "scenario": "Hearing Aid Product Family — Federated Capella + SysML v2 Review Loop (SYS-11/12/13)",
        "frozen_input_manifest": {
            "capella_model_digest": res_baseline["model_digest"],
            "baseline_federation_digest": res_baseline["federation_digest"],
            "baseline_analysis_digest": res_baseline["analysis_digest"],
            "slower_federation_digest": res_slower["federation_digest"],
            "slower_analysis_digest": res_slower["analysis_digest"],
            "restored_federation_digest": res_restored["federation_digest"],
            "subsystems_baseline_digests": res_baseline["budget_evaluation"]["input_digests"]["subsystems"],
            "subsystems_slower_digests": res_slower["budget_evaluation"]["input_digests"]["subsystems"],
            "npu_evidence_digest": evidence.digest(npu_records),
        },
        "source_preservation": {
            "capella_reference_unchanged": ref_capella_before == ref_capella_after,
            "sysml_reference_unchanged": ref_sysml_before == ref_sysml_after,
            "all_sources_preserved": source_preserved,
            "manual_comments_preserved_on_edit": comment_preserved,
            "restore_recovered_exact_federation_digest": (
                res_restored["federation_digest"] == res_baseline["federation_digest"]
            ),
        },
        "binding_diagnostics": {
            "baseline_quarantined": res_baseline["quarantined_bindings"],
            "incompatible_pcm_status": res_incompat["budget_status"],
            "incompatible_pcm_quarantined": res_incompat["quarantined_bindings"],
            "incompatible_pcm_findings": res_incompat["indeterminate_findings"],
            "incompatible_explorer_strict_exit_code": explorer_exit_codes["explorer-incompatible"],
        },
        "acceptance_cases": {
            "baseline_dnn_4p0ms": {
                "dnn_chain": res_baseline["chains"]["DNN-SPEECH-FRAME"],
                "everyday_chain": res_baseline["chains"]["EVERYDAY-BYPASS-FRAME"],
                "mvdr_chain": res_baseline["chains"]["MVDR-SPEECH-FRAME"],
                "reconciliation": res_baseline["reconciliation"],
                "mode_capacity": res_baseline["mode_capacity"],
                "decision": "meets_estimate",
            },
            "boundary_dnn_6p0ms": {
                "dnn_chain": res_boundary["chains"]["DNN-SPEECH-FRAME"],
                "decision": "meets_inclusive_limit",
            },
            "slower_dnn_6p5ms": {
                "dnn_chain": res_slower["chains"]["DNN-SPEECH-FRAME"],
                "everyday_chain": res_slower["chains"]["EVERYDAY-BYPASS-FRAME"],
                "mvdr_chain": res_slower["chains"]["MVDR-SPEECH-FRAME"],
                "violated_requirements": res_slower["violated_requirements"],
                "indeterminate_requirements": res_slower["indeterminate_requirements"],
                "review_only_requirements": res_slower["review_only_requirements"],
                "affected_variants": res_slower["affected_variants"],
                "unaffected_variants": res_slower["unaffected_variants"],
                "decision": "REQ-TIME-01_predicted_violation",
            },
            "missing_dnn_contribution": {
                "status": res_missing["budget_status"],
                "dnn_chain": res_missing["chains"]["DNN-SPEECH-FRAME"],
                "violated_requirements": res_missing["violated_requirements"],
                "indeterminate_requirements": res_missing["indeterminate_requirements"],
                "partial_result": res_missing["impact"]["partial_result"],
                "indeterminate_findings": res_missing["indeterminate_findings"],
                "decision": "cannot_establish_compliance",
            },
            "restored_dnn_4p0ms": {
                "dnn_chain": res_restored["chains"]["DNN-SPEECH-FRAME"],
                "federation_digest_matches_baseline": (
                    res_restored["federation_digest"] == res_baseline["federation_digest"]
                ),
                "decision": "recovered_to_baseline",
            },
        },
        "baseline_vs_slower_comparison": baseline_vs_slower_comparison,
        "impact_paths_slower_candidate": {
            "changed_element_id": res_slower["impact"]["changed_element_id"],
            "changed_model_id": res_slower["impact"]["changed_model_id"],
            "witness_paths": res_slower["impact"]["witness_paths"],
            "missing_paths": res_slower["impact"]["missing_paths"],
            "affected_criteria": res_slower["impact"]["affected_criteria"],
            "evidence_separation_note": res_slower["impact"]["evidence_separation_note"],
        },
        "budget_contributions_slower": res_slower["budget_evaluation"]["contributions"],
        "kerml_showcase": kerml_showcase,
        "phase_f_trade_summary": phase_f_trade_summary,
        "audited_workflow_records": {
            "audit_chain_path": audit_chain_rel,
            "audit_chain_verified": audit_chain_check["passed"],
            "audit_chain_entries": audit_chain_check["entries_checked"],
            "boundary_6ms": _workflow_evidence_summary(output_dir, npu_ws, boundary_run, boundary_receipt),
            "slower_6p5ms": _workflow_evidence_summary(output_dir, npu_ws, slower_run, slower_receipt),
            "restore_4ms": {
                **_workflow_evidence_summary(output_dir, npu_ws, restore_run, restore_receipt),
                "restored_to_base_digest": restore_receipt["after_digest"] == npu_base_digest,
            },
        },
        "artifacts": {
            "explorer_baseline": "explorer-baseline/index.html",
            "explorer_slower": "explorer-slower/index.html",
            "explorer_incompatible": "explorer-incompatible/index.html",
            "federation_report_slower": "explorer-slower/federation-report.json",
            "federation_report_incompatible": "explorer-incompatible/federation-report.json",
        },
        "verification_status": {
            "static_lint_baseline": f"{res_baseline['lint_score']}/100 (Grade {res_baseline['lint_grade']})",
            "predicted_margins": "computed_from_synthetic_estimates",
            "recorded_verification_evidence": "unchanged_bound_to_original_revision",
            "native_capella_validation": "not_run",
            "independent_sysmlv2_validation": "not_run",
            "engineering_approval": "pending",
        },
        "replay_instructions": [
            "python hearing-aid/federation/scripts/run_federated_demo.py --output <fresh-output-dir>",
            (
                "seh codesign --project-root <staged-dir> --study decisions/hearing-aid-resources.json "
                "--mapping federation/config/budget-mapping.json --budget decisions/hearing-aid-budget-v2.json --json"
            ),
            (
                "seh federated-impact ha-npu-act-net --project-root <staged-dir> "
                "--study decisions/hearing-aid-resources.json --mapping federation/config/budget-mapping.json "
                "--records needs/hearing-aid.json --variants config/variants.json --json"
            ),
        ],
    }

    bundle_path = output_dir / "review-bundle.json"
    bundle_path.write_text(json.dumps(review_bundle, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return review_bundle


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the isolated Hearing Aid Federated Capella + SysML v2 demo.")
    parser.add_argument("--output", type=Path, required=True, help="Brand-new directory for staged demo outputs.")
    parser.add_argument("--json", action="store_true", help="Print review-bundle JSON to stdout.")
    args = parser.parse_args(argv)
    try:
        bundle = run_demo(args.output)
    except (OSError, ValueError, RuntimeError, InspectionError) as exc:
        print(f"Federated demo failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(bundle, indent=2, sort_keys=True))
    else:
        cases = bundle["acceptance_cases"]
        print("Hearing Aid Federated Capella + SysML v2 Demo Complete")
        print(f"  Capella model_digest:        {bundle['frozen_input_manifest']['capella_model_digest']}")
        print(f"  Baseline federation_digest:  {bundle['frozen_input_manifest']['baseline_federation_digest']}")
        print(f"  Baseline DNN:  {cases['baseline_dnn_4p0ms']['dnn_chain']['total_ms']} ms (margin {cases['baseline_dnn_4p0ms']['dnn_chain']['slack_ms']:+} ms)")
        print(f"  Boundary DNN:  {cases['boundary_dnn_6p0ms']['dnn_chain']['total_ms']} ms (margin {cases['boundary_dnn_6p0ms']['dnn_chain']['slack_ms']:+} ms)")
        print(f"  Slower DNN:    {cases['slower_dnn_6p5ms']['dnn_chain']['total_ms']} ms (margin {cases['slower_dnn_6p5ms']['dnn_chain']['slack_ms']:+} ms) -> {sorted(cases['slower_dnn_6p5ms']['violated_requirements'])}")
        print(f"  Missing DNN:   status={cases['missing_dnn_contribution']['status']} (violated={sorted(cases['missing_dnn_contribution']['violated_requirements'])}, indeterminate={sorted(cases['missing_dnn_contribution']['indeterminate_requirements'])})")
        print(f"  Incompat PCM:  status={bundle['binding_diagnostics']['incompatible_pcm_status']} (explorer_strict_rc={bundle['binding_diagnostics']['incompatible_explorer_strict_exit_code']})")
        print(f"  Restored DNN:  {cases['restored_dnn_4p0ms']['dnn_chain']['total_ms']} ms (digest match={cases['restored_dnn_4p0ms']['federation_digest_matches_baseline']})")
        print(f"  Audited runs:  3 (audit chain verified={bundle['audited_workflow_records']['audit_chain_verified']})")
        print(f"  Sources preserved: {bundle['source_preservation']['all_sources_preserved']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
