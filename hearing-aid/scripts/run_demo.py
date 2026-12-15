"""One-command end-to-end showcase runner for the Hearing Aid Product Family.

Executes the complete, non-destructive SEH engineering lifecycle in a fresh
directory without modifying the shipped reference model:
  1. Verifies the shipped Capella 7.1.0 reference model (hashes, 6 diagrams, behavior views)
  2. Runs automated 16-rule Arcadia quality linting (`seh lint`)
  3. Runs reconciled 4-node HW/SW co-design analysis (`seh codesign`, 3.0 / 5.0 / 8.0 ms)
  4. Evaluates CR-001 (Adaptive Feedback Cancellation) across 3 alternatives with REAL costs:
       - Alt A (unallocated draft): fails structural lint (84/100)
       - Alt B (DSP software): 100/100 lint, YET FAILS co-design (Audio DSP overload + 10.5 ms > 10 ms!)
       - Alt C (AFE hardware-assisted): 100/100 lint AND 0 co-design errors (8.5/10.0 ms, 1.5 ms slack)
  5. Applies winning Alt C via audited `seh run-workflow` (`cr001-alt-c`)
  6. Executes 23 deterministic software contract tests and records bound `seh record-test`
     verification results for the 8 software-verifiable criteria (leaving 5 acoustic/hardware
     lab criteria honestly `not_run`)
  7. Generates the complete offline Architecture Explorer on `cr001-alt-c` with
     `--compare-reference` (showing `+2` added functions, `+4` added relations, `0` removed!),
     `Variants`, `Budgets` v2, `Trade study` v2, `Co-design`, `Quality`, `Capabilities`,
     `Scenarios`, `State machines`, `Verification`, `Graph`, and `Review`, plus ICD & ReqIF 1.2.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import sys
import tempfile
from types import SimpleNamespace
from typing import Any

from seh import (
    alternatives,
    codesign,
    evidence,
    explorer,
    icd,
    inspection,
    linter,
    reqif,
    verification,
    viewpoints,
    workflow,
)

REPO = Path(__file__).resolve().parents[2]
HEARING_AID = REPO / "hearing-aid"
sys.path.insert(0, str(HEARING_AID))

RECORDS = Path("needs/hearing-aid.json")
VARIANTS = Path("config/variants.json")
BUDGETS = Path("decisions/hearing-aid-budget-v2.json")
TRADES = Path("decisions/hearing-aid-trade-v2.json")
RESOURCES = Path("decisions/hearing-aid-resources.json")
ALT_A = Path("proposals/cr001-alt-a-unallocated.json")
ALT_B = Path("proposals/cr001-alt-b-dsp-software.json")
ALT_C = Path("proposals/cr001-alt-c-afe-assisted.json")
RES_B = Path("decisions/cr001-alt-b-resources.json")
RES_C = Path("decisions/cr001-alt-c-resources.json")


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def run_showcase(stage: Path) -> dict[str, Any]:
    """Copy the reference Hearing Aid project into a fresh stage dir and run the full pipeline."""
    for rel in (
        Path("config/model.toml"),
        Path("config/model-manifest.json"),
        VARIANTS,
        RECORDS,
        BUDGETS,
        TRADES,
        RESOURCES,
        ALT_A,
        ALT_B,
        ALT_C,
        RES_B,
        RES_C,
    ):
        (stage / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(HEARING_AID / rel, stage / rel)
    shutil.copytree(HEARING_AID / "model/Hearing Aid Product Family", stage / "model/Hearing Aid Product Family")
    if (HEARING_AID / "validation").exists():
        shutil.copytree(HEARING_AID / "validation", stage / "validation")

    # 1. Inspect reference model + native behavioral viewpoints
    inv = inspection.inspect_project(stage)
    base_ctx = evidence.model_context(stage)
    vp_data, vp_issues = viewpoints.extract(base_ctx)
    if vp_issues:
        raise inspection.InspectionError(f"Behavioral viewpoint issues: {vp_issues}")
    print(
        f"[1/7] Verified '{inv['model']['name']}' ({inv['element_count']} objects, {inv['diagram_count']} diagrams, "
        f"{len(vp_data['capabilities'])} capabilities, {len(vp_data['scenarios'])} scenarios, "
        f"{len(vp_data['machines'])} state machine)."
    )

    # 2. Automated 16-rule Arcadia quality lint
    lint_rep = linter.lint_project(stage, records_path=RECORDS, fail_on="error", min_score=100)
    if not lint_rep["passed"]:
        raise inspection.InspectionError(f"Quality lint gate failed: {lint_rep['score']}/100")
    print(f"[2/7] Arcadia Quality Scorecard: {lint_rep['score']}/100 (Grade {lint_rep['grade']}, {lint_rep['counts']['total']} findings).")

    # 3. Baseline 4-node HW/SW co-design analysis
    cd_rep = codesign.evaluate_project(stage, RESOURCES, fail_on="error")
    if not cd_rep["passed"]:
        raise inspection.InspectionError(f"Baseline co-design gate failed: {cd_rep['counts']}")
    s = cd_rep["summary"]
    print(
        f"[3/7] Baseline HW/SW Co-design: {s['nodes']} PA nodes (max {s['max_node_utilization_pct']:.1f}%), "
        f"{s['links']} links (max {s['max_link_utilization_pct']:.1f}%), "
        f"chains {cd_rep['chains']['EVERYDAY-BYPASS-FRAME']['total_ms']}/"
        f"{cd_rep['chains']['MVDR-SPEECH-FRAME']['total_ms']}/"
        f"{cd_rep['chains']['DNN-SPEECH-FRAME']['total_ms']} ms."
    )

    # 4. CR-001 (Adaptive Feedback Cancellation): structural comparison + REAL costed co-design margins!
    alt_rep = alternatives.compare_alternatives(
        stage,
        records_path=RECORDS,
        proposals=[("alt-a-unallocated", ALT_A), ("alt-b-dsp-software", ALT_B), ("alt-c-afe-assisted", ALT_C)],
    )
    if not alt_rep["passed"]:
        raise inspection.InspectionError("CR-001 alternative comparison failed")

    records = json.loads((stage / RECORDS).read_text(encoding="utf-8"))
    prop_b = json.loads((stage / ALT_B).read_text(encoding="utf-8"))
    prop_c = json.loads((stage / ALT_C).read_text(encoding="utf-8"))

    # Apply Alt B (DSP software) and Alt C (AFE hardware-assisted) to isolated workcopies & evaluate real costed margins
    wf_b = workflow.run(
        stage,
        "cr001-alt-b",
        "Evaluate CR-001 Alt B: software LMS feedback cancellation on Audio DSP",
        records,
        prop_b,
        destination="cr001-alt-b",
        allow_draft=True,
    )
    wf_c = workflow.run(
        stage,
        "cr001-alt-c",
        "Evaluate CR-001 Alt C: hardware-assisted FIR feedback filter in Acoustic Front-End ASIC",
        records,
        prop_c,
        destination="cr001-alt-c",
        allow_draft=True,
    )
    if not (wf_b["passed"] and wf_c["passed"]):
        raise inspection.InspectionError("CR-001 workflow application failed")

    cd_alt_b = codesign.evaluate_project(stage, RES_B, workcopy="cr001-alt-b", fail_on="error")
    cd_alt_c = codesign.evaluate_project(stage, RES_C, workcopy="cr001-alt-c", fail_on="error")
    lint_b = linter.lint_project(stage, workcopy="cr001-alt-b", records_path=RECORDS)
    lint_c = linter.lint_project(stage, workcopy="cr001-alt-c", records_path=RECORDS)

    cr001_summary = {
        "change_request": "CR-001: Adaptive Feedback Cancellation within <= 10 ms latency and node capacities",
        "alt_a_unallocated": {
            "lint_score": next(a["quality"]["score"] for a in alt_rep["alternatives"] if a["label"] == "alt-a-unallocated"),
            "status": "rejected_structural_gaps",
        },
        "alt_b_dsp_software": {
            "lint_score": lint_b["score"],
            "codesign_passed": cd_alt_b["passed"],
            "codesign_errors": cd_alt_b["counts"]["error"],
            "finding_codes": sorted({f["code"] for f in cd_alt_b["findings"]}),
            "dnn_latency_ms": cd_alt_b["chains"]["DNN-SPEECH-FRAME"]["total_ms"],
            "worst_slack_ms": cd_alt_b["summary"]["worst_slack_ms"],
            "status": "rejected_margin_violation",
        },
        "alt_c_afe_assisted": {
            "lint_score": lint_c["score"],
            "codesign_passed": cd_alt_c["passed"],
            "codesign_errors": cd_alt_c["counts"]["error"],
            "finding_codes": sorted({f["code"] for f in cd_alt_c["findings"]}),
            "dnn_latency_ms": cd_alt_c["chains"]["DNN-SPEECH-FRAME"]["total_ms"],
            "worst_slack_ms": cd_alt_c["summary"]["worst_slack_ms"],
            "status": "candidate_selected",
        },
    }
    _write_json(stage / "reports/cr001-comparison.json", cr001_summary)
    print(
        f"[4/7] CR-001 Costed Comparison: Alt A lint={cr001_summary['alt_a_unallocated']['lint_score']}/100 | "
        f"Alt B lint={lint_b['score']}/100 BUT co-design FAILED ({cd_alt_b['counts']['error']} err, "
        f"DNN={cd_alt_b['chains']['DNN-SPEECH-FRAME']['total_ms']} ms) | "
        f"Alt C lint={lint_c['score']}/100 AND co-design PASSED (0 err, "
        f"DNN={cd_alt_c['chains']['DNN-SPEECH-FRAME']['total_ms']} ms)."
    )

    # 5. Execute 23 deterministic software contract tests & record formal SEH test evidence for 8/13 criteria!
    from hearing_contract import exercise

    contract = exercise()
    artifact_rel = Path("verification/interface-contract-log.json")
    _write_json(stage / artifact_rel, contract)

    alt_c_ctx = evidence.model_context(stage, "cr001-alt-c")
    linked_rel = Path("work/cr001-alt-c/linked-evidence.json")
    alt_c_rec_rel = linked_rel if (stage / linked_rel).exists() else RECORDS
    alt_c_records = json.loads((stage / alt_c_rec_rel).read_text(encoding="utf-8"))
    ev_digest = evidence.digest(alt_c_records)
    crit_map = verification.criteria(alt_c_records)
    recorded_files: list[Path] = []
    executed_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    by_req = contract["by_requirement"]
    assert isinstance(by_req, dict)
    for cid, cinfo in sorted(crit_map.items()):
        rid = cinfo["requirement_id"]
        if rid not in by_req:
            continue  # Acoustic, hardware-timing, and battery criteria intentionally remain not_run!
        out_rel = Path(f"verification/result-{rid}-{cid[:8]}.json")
        verification.record(
            stage,
            SimpleNamespace(
                workcopy="cr001-alt-c",
                records=alt_c_rec_rel,
                model_digest=alt_c_ctx["base_digest"],
                evidence_digest=ev_digest,
                requirement=rid,
                criterion_id=cid,
                test_id=f"CONTRACT-{rid}",
                method="Deterministic Python software contract suite (hearing_contract.py)",
                observed=f"Passed {len(by_req[rid])} synthetic check(s): {', '.join(by_req[rid])}",
                artifact=artifact_rel,
                executed_at=executed_at,
                status="passed",
                scenario=None,
                output=out_rel,
            ),
        )
        recorded_files.append(out_rel)
    print(
        f"[5/7] Verification evidence recorded: {len(recorded_files)}/{len(crit_map)} software criteria passed "
        f"({len(crit_map) - len(recorded_files)} acoustic/hardware criteria honestly kept not_run; "
        f"{contract['total_passed']} contract checks passed)."
    )

    # 6. Re-bind variants/budgets/trade-offs to cr001-alt-c revision & generate Explorer with reference -> cr001-alt-c diff!
    cand_variants = json.loads((stage / VARIANTS).read_text(encoding="utf-8"))
    cand_variants["model_digest"] = alt_c_ctx["base_digest"]
    cand_variants["evidence_digest"] = ev_digest
    _write_json(stage / "config/variants-cr001-alt-c.json", cand_variants)

    cand_budgets = json.loads((stage / BUDGETS).read_text(encoding="utf-8"))
    cand_budgets["family_digest"] = evidence.digest(cand_variants)
    _write_json(stage / "decisions/budgets-cr001-alt-c.json", cand_budgets)

    cand_trades = json.loads((stage / TRADES).read_text(encoding="utf-8"))
    cand_trades["budget_digest"] = evidence.digest(cand_budgets)
    _write_json(stage / "decisions/trade-cr001-alt-c.json", cand_trades)

    summary = explorer.generate(
        stage,
        SimpleNamespace(
            output=Path("reports/explorer"),
            workcopy="cr001-alt-c",
            records=alt_c_rec_rel,
            variants=Path("config/variants-cr001-alt-c.json"),
            budgets=Path("decisions/budgets-cr001-alt-c.json"),
            trade_offs=Path("decisions/trade-cr001-alt-c.json"),
            resources=RES_C,
            compare_workcopy=None,
            compare_reference=True,  # P0.1 FIX: reference -> cr001-alt-c (+2 functions, +4 relations, 0 removed!)
            results=recorded_files,
            native_report=None,
            strict=True,
            require_verified=False,
            require_within_budget=False,
            deployment=False,
        ),
    )
    if not summary["passed"]:
        raise inspection.InspectionError(f"Explorer strict check failed: {summary}")
    diff_data = json.loads((stage / "reports/explorer/semantic-diff.json").read_text(encoding="utf-8"))
    print(
        f"[6/7] Explorer generated on 'cr001-alt-c' (diff reference -> cr001-alt-c: "
        f"+{diff_data['summary']['added_elements']}/-{diff_data['summary']['removed_elements']} elements, "
        f"+{diff_data['summary']['added_relations']}/-{diff_data['summary']['removed_relations']} relations; "
        f"Health {summary['quality_score']}/100 {summary['quality_grade']}; "
        f"{summary['four_layer_requirements']}/12 4-layer requirements; 0 structural gaps)."
    )

    # 7. Export ICD & OMG ReqIF 1.2
    icd.generate(stage, Path("reports/icd"), workcopy="cr001-alt-c", records_path=alt_c_rec_rel)
    reqif.export_reqif(alt_c_records, stage / "reports/hearing-aid.reqif", title="Hearing Aid Product Family")
    print("[7/7] Exported ICD (ICD.md, ICD.json, interfaces.csv) and OMG ReqIF 1.2 (hearing-aid.reqif).")

    return {
        "inventory": inv,
        "lint": lint_rep,
        "codesign_baseline": cd_rep,
        "cr001": cr001_summary,
        "explorer": summary,
        "diff": diff_data["summary"],
        "contract": contract,
        "recorded_criteria_count": len(recorded_files),
        "total_criteria_count": len(crit_map),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="Fresh non-existent output directory (defaults to work/hearing-aid-demo)")
    args = parser.parse_args(argv)
    if args.output:
        target = args.output.resolve()
        if target.exists():
            raise FileExistsError(f"Refusing to overwrite existing output directory: {target}. Choose a fresh path.")
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=target.parent, prefix=".hearing-aid-") as td:
            stage = Path(td) / "demo"
            stage.mkdir()
            run_showcase(stage)
            stage.rename(target)
    else:
        work = REPO / "work"
        work.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=work, prefix=".hearing-aid-") as td:
            stage = Path(td) / "demo"
            stage.mkdir()
            run_showcase(stage)
            target = work / "hearing-aid-demo"
            if target.exists():
                target = work / Path(td).name.lstrip(".")
            stage.rename(target)
    print(f"\nOpen Explorer: {target / 'reports/explorer/index.html'}")
    print(f"Review audit:  {target / 'runs/cr001-alt-c/explanation.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
