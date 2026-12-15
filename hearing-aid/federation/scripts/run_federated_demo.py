"""Portable, non-destructive Federated Hearing Aid demonstration runner (SYS-11 / SYS-12 / SYS-13).

Stages isolated copies of the Hearing Aid Capella reference model and opt-in
SysML v2 Audio DSP / Neural NPU subsystems into a brand-new ``--output``
directory, executes the complete 6-case fault-injection and recovery exercise
using SEH's audited ``set_attribute`` SysML v2 writer, generates interactive
Explorer HTML bundles, and writes a machine-readable ``review-bundle.json``.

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

from seh import cli, evidence, federation_budgets, federation_impact, linter
from seh.backends.sysmlv2 import writer as sysml_writer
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


def _stage_federated_copy(
    dest: Path,
    *,
    npu_sysml_override: Path | None = None,
    incompatible_npu_contract: bool = False,
) -> Path:
    """Create a complete isolated copy of Hearing Aid with opt-in SysML v2 mounts."""
    if dest.exists():
        raise FileExistsError(f"Staging directory already exists: {dest}")
    for sub in ("model", "config", "needs", "decisions"):
        shutil.copytree(EXAMPLE_ROOT / sub, dest / sub)
    shutil.copytree(FED_ROOT / "subsystems", dest / "federation" / "subsystems")
    shutil.copytree(FED_ROOT / "config", dest / "federation" / "config")

    if npu_sysml_override is not None:
        shutil.copy2(npu_sysml_override, dest / "federation" / "subsystems" / "neural_npu" / "neural_npu.sysml")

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
        'entrypoint = "federation/subsystems/audio_dsp/audio_dsp.sysml"\n'
        'boundary_contract = "federation/config/dsp-boundary.json"\n'
        "\n[[subsystems]]\n"
        'id = "neural_npu"\n'
        'backend = "sysmlv2"\n'
        'entrypoint = "federation/subsystems/neural_npu/neural_npu.sysml"\n'
        f'boundary_contract = "{npu_contract}"\n'
    )
    toml_path.write_text(toml_path.read_text(encoding="utf-8") + mount_block, encoding="utf-8")
    return dest


def _stage_standalone_npu_workspace(dest: Path) -> tuple[Path, str]:
    """Create an isolated SysML v2 project for audited ``set_attribute`` edits on ``neural_npu.sysml``."""
    (dest / "model").mkdir(parents=True)
    (dest / "config").mkdir(parents=True)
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
    return dest, evidence.digest(h)


def _apply_npu_timing_edit(
    npu_ws: Path,
    *,
    proposal_id: str,
    destination: str,
    base_digest: str,
    expected_prior_us: int,
    new_us: int,
    source_workcopy: str | None = None,
) -> tuple[dict[str, Any], Path]:
    """Apply a narrow audited ``set_attribute`` proposal to ``ha-npu-act-net.execution_time``."""
    proposal = {
        "schema_version": 1,
        "id": proposal_id,
        "status": "draft",
        "base_digest": base_digest,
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
    receipt = sysml_writer.apply_sysmlv2_proposal(
        npu_ws,
        None,
        proposal,
        destination,
        source_workcopy=source_workcopy,
        allow_draft=True,
        standalone=True,
    )
    edited_file = npu_ws / "work" / destination / "project" / "neural_npu.sysml"
    return receipt, edited_file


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
        "affected_variants": impact_report["affected_variants"],
        "unaffected_variants": impact_report["unaffected_variants"],
        "impact": impact_report,
        "budget_evaluation": budget_report,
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

    # 1. Stage standalone SysML v2 edit workspace for audited set_attribute proposals
    npu_ws, npu_base_digest = _stage_standalone_npu_workspace(output_dir / "npu-edit-workspace")
    boundary_receipt, boundary_sysml = _apply_npu_timing_edit(
        npu_ws,
        proposal_id="HA-NPU-BOUNDARY-6MS",
        destination="boundary-6ms",
        base_digest=npu_base_digest,
        expected_prior_us=2300,
        new_us=4300,  # 1200 + 4300 + 500 = 6000 us = 6.0 ms -> 10.0 ms total (0.0 ms margin)
    )
    slower_receipt, slower_sysml = _apply_npu_timing_edit(
        npu_ws,
        proposal_id="HA-NPU-SLOWER-6P5MS",
        destination="slower-6p5ms",
        base_digest=npu_base_digest,
        expected_prior_us=2300,
        new_us=4800,  # 1200 + 4800 + 500 = 6500 us = 6.5 ms -> 10.5 ms total (-0.5 ms violation)
    )
    restore_receipt, restored_sysml = _apply_npu_timing_edit(
        npu_ws,
        proposal_id="HA-NPU-RESTORE-4MS",
        destination="restored-4ms",
        base_digest=slower_receipt["after_digest"],
        expected_prior_us=4800,
        new_us=2300,  # Restores exact 4.0 ms baseline
        source_workcopy="slower-6p5ms",
    )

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

    # 3. Generate interactive Explorer bundles (baseline + slower candidate) with Federation accessible tables
    for label, cdir in (("explorer-baseline", case_baseline_dir), ("explorer-slower", case_slower_dir)):
        rc = cli.main(
            [
                "explore",
                "--project-root",
                str(cdir),
                "--records",
                "needs/hearing-aid.json",
                "--variants",
                "config/variants.json",
                "--budgets",
                "decisions/hearing-aid-budget-v2.json",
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
        )
        if rc != 0:
            raise RuntimeError(f"Explorer generation failed for {label} (exit {rc})")
        shutil.copytree(cdir / "reports" / label, output_dir / label)

    # 4. Verify reference files stayed 100% immutable
    ref_capella_after = _dir_sha256_manifest(EXAMPLE_ROOT / "model")
    ref_sysml_after = _dir_sha256_manifest(FED_ROOT / "subsystems")
    source_preserved = (ref_capella_before == ref_capella_after) and (ref_sysml_before == ref_sysml_after)

    slower_diff = json.loads((npu_ws / "work" / "slower-6p5ms" / "semantic-diff.json").read_text(encoding="utf-8"))
    comment_preserved = "baseline quantized mask network targets 4.0 ms" in slower_sysml.read_text(encoding="utf-8")

    # 5. Assemble portable, machine-readable review bundle (zero workstation paths!)
    review_bundle: dict[str, Any] = {
        "schema_version": 1,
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
                "affected_variants": res_slower["affected_variants"],
                "unaffected_variants": res_slower["unaffected_variants"],
                "decision": "REQ-TIME-01_predicted_violation",
            },
            "missing_dnn_contribution": {
                "status": res_missing["budget_status"],
                "dnn_chain": res_missing["chains"]["DNN-SPEECH-FRAME"],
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
        "impact_paths_slower_candidate": {
            "changed_element_id": res_slower["impact"]["changed_element_id"],
            "changed_model_id": res_slower["impact"]["changed_model_id"],
            "witness_paths": res_slower["impact"]["witness_paths"],
            "affected_criteria": res_slower["impact"]["affected_criteria"],
            "evidence_separation_note": res_slower["impact"]["evidence_separation_note"],
        },
        "budget_contributions_slower": res_slower["budget_evaluation"]["contributions"],
        "sysml_edit_receipts": {
            "boundary_6ms": {
                "proposal_id": boundary_receipt["proposal_id"],
                "base_digest": boundary_receipt["base_digest"],
                "after_digest": boundary_receipt["after_digest"],
                "outcomes": boundary_receipt["outcomes"],
            },
            "slower_6p5ms": {
                "proposal_id": slower_receipt["proposal_id"],
                "base_digest": slower_receipt["base_digest"],
                "after_digest": slower_receipt["after_digest"],
                "outcomes": slower_receipt["outcomes"],
                "semantic_diff_summary": slower_diff["summary"],
            },
            "restore_4ms": {
                "proposal_id": restore_receipt["proposal_id"],
                "base_digest": restore_receipt["base_digest"],
                "after_digest": restore_receipt["after_digest"],
                "restored_to_base_digest": restore_receipt["after_digest"] == npu_base_digest,
            },
        },
        "artifacts": {
            "explorer_baseline": "explorer-baseline/index.html",
            "explorer_slower": "explorer-slower/index.html",
            "federation_report_slower": "explorer-slower/federation-report.json",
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
        print(f"  Missing DNN:   status={cases['missing_dnn_contribution']['status']} (total={cases['missing_dnn_contribution']['dnn_chain']['total_ms']})")
        print(f"  Incompat PCM:  status={bundle['binding_diagnostics']['incompatible_pcm_status']}")
        print(f"  Restored DNN:  {cases['restored_dnn_4p0ms']['dnn_chain']['total_ms']} ms (digest match={cases['restored_dnn_4p0ms']['federation_digest_matches_baseline']})")
        print(f"  Sources preserved: {bundle['source_preservation']['all_sources_preserved']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
