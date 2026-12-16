"""End-to-end regression suite for the Hearing Aid Product Family showcase."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

from seh import alternatives, codesign, evidence, icd, inspection, linter, viewpoints

REPO = Path(__file__).resolve().parents[1]
HA_ROOT = REPO / "hearing-aid"


def test_reference_hearing_aid_structure_behavior_reconciled_budgets_and_validation() -> None:
    # 1. Reference integrity & native diagrams
    inv = inspection.inspect_project(HA_ROOT)
    assert inv["model"]["name"] == "Hearing Aid Product Family"
    assert inv["checks"]["source_unchanged"] is True
    assert inv["diagram_count"] == 6
    assert all(inv["layers"][k] for k in ("OA", "SA", "LA", "PA"))

    # Archived native Capella 7.1.0 Sirius validation summary matches shipped base_digest with 0 errors
    val_summary = json.loads((HA_ROOT / "validation/native-validation-summary.json").read_text(encoding="utf-8"))
    ctx = evidence.model_context(HA_ROOT)
    assert val_summary["model_digest"] == ctx["base_digest"]
    assert val_summary["status"] == "no_errors"
    assert val_summary["after"]["Error"] == 0

    # 2. Native behavioral views: 28 Capabilities, 6 Scenarios, 7-Mode State Machine, 0 issues
    vp_data, vp_issues = viewpoints.extract(ctx)
    assert vp_issues == []
    assert len(vp_data["capabilities"]) == 28
    assert len(vp_data["scenarios"]) == 6
    assert len(vp_data["machines"]) == 1
    sm = next(iter(vp_data["machines"].values()))
    assert len(sm["states"]) == 8  # Initial + 7 operating modes
    assert len(sm["transitions"]) == 13

    # 3. Automated 16-rule Arcadia quality lint: spotless 100/100 Grade A
    lint_rep = linter.lint_project(HA_ROOT, records_path=Path("needs/hearing-aid.json"), fail_on="warning", min_score=100)
    assert lint_rep["passed"] is True
    assert lint_rep["score"] == 100
    assert lint_rep["grade"] == "A"
    assert lint_rep["counts"]["total"] == 0

    # 4. Reconciled 4-node HW/SW co-design: exact 3.0 / 5.0 / 8.0 ms match with parametric budgets!
    cd_rep = codesign.evaluate_project(HA_ROOT, Path("decisions/hearing-aid-resources.json"), fail_on="warning")
    assert cd_rep["passed"] is True
    assert cd_rep["counts"]["total"] == 0
    assert cd_rep["summary"]["nodes"] == 4
    assert cd_rep["summary"]["links"] == 3
    assert cd_rep["chains"]["EVERYDAY-BYPASS-FRAME"]["total_ms"] == 3.0
    assert cd_rep["chains"]["MVDR-SPEECH-FRAME"]["total_ms"] == 5.0
    assert cd_rep["chains"]["DNN-SPEECH-FRAME"]["total_ms"] == 8.0

    # 5. Automated ICD: 7 ExchangeItems, 100% of LA (12/12) and PA (15/15) typed, 3 PhysicalLinks
    records = json.loads((HA_ROOT / "needs/hearing-aid.json").read_text(encoding="utf-8"))
    assert len(records["needs"]) == 8
    assert len(records["requirements"]) == 12
    icd_rep = icd.extract_icd(HA_ROOT, records=records)
    assert icd_rep["summary"]["exchange_item_count"] == 7
    assert icd_rep["summary"]["by_layer"]["LA"]["untyped_functional_exchanges"] == 0
    assert icd_rep["summary"]["by_layer"]["PA"]["untyped_functional_exchanges"] == 0
    assert icd_rep["summary"]["physical_link_count"] == 3

    # 6. Ephemeral 3-alternative structural comparison
    alt_rep = alternatives.compare_alternatives(
        HA_ROOT,
        records_path=Path("needs/hearing-aid.json"),
        proposals=[
            ("alt-a", Path("proposals/cr001-alt-a-unallocated.json")),
            ("alt-b", Path("proposals/cr001-alt-b-dsp-software.json")),
            ("alt-c", Path("proposals/cr001-alt-c-afe-assisted.json")),
        ],
    )
    assert alt_rep["passed"] is True
    assert alt_rep["advisory_ranking"][-1] == "alt-a"


def test_full_showcase_pipeline_diff_direction_cr001_costs_and_verification(tmp_path: Path) -> None:
    out = tmp_path / "showcase-run"
    proc = subprocess.run(
        [sys.executable, str(HA_ROOT / "scripts/run_demo.py"), "--output", str(out)],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "100/100 (Grade A" in proc.stdout

    # P0.5: Refusing to overwrite an existing --output directory
    overwrite = subprocess.run(
        [sys.executable, str(HA_ROOT / "scripts/run_demo.py"), "--output", str(out)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert overwrite.returncode != 0

    # P0.1: Semantic diff direction is strictly reference -> cr001-alt-c (+2 added functions, 0 removed!)
    exp = out / "reports/explorer"
    diff = json.loads((exp / "semantic-diff.json").read_text(encoding="utf-8"))
    assert diff["before_label"] == "reference"
    assert diff["after_label"] == "cr001-alt-c"
    assert diff["summary"]["added_elements"] == 2
    assert diff["summary"]["removed_elements"] == 0
    assert diff["summary"]["added_relations"] == 4
    assert diff["summary"]["removed_relations"] == 0
    assert {e["name"] for e in diff["added_elements"]} == {"Cancel acoustic feedback", "Run ASIC feedback filter"}

    # P0.3: CR-001 costed comparison proves Alt B (100/100 lint) FAILS co-design (CD-001, CD-003), while Alt C PASSES!
    cr001 = json.loads((out / "reports/cr001-comparison.json").read_text(encoding="utf-8"))
    assert cr001["alt_a_unallocated"]["lint_score"] < 100
    assert cr001["alt_b_dsp_software"]["lint_score"] == 100
    assert cr001["alt_b_dsp_software"]["codesign_passed"] is False
    assert {"CD-001", "CD-003"} <= set(cr001["alt_b_dsp_software"]["finding_codes"])
    assert cr001["alt_b_dsp_software"]["dnn_latency_ms"] == 10.5
    assert cr001["alt_c_afe_assisted"]["lint_score"] == 100
    assert cr001["alt_c_afe_assisted"]["codesign_passed"] is True
    assert cr001["alt_c_afe_assisted"]["codesign_errors"] == 0
    assert cr001["alt_c_afe_assisted"]["dnn_latency_ms"] == 8.5

    # P0.4: 7/12 requirements (8/13 criteria) formally recorded as passed; 5/12 acoustic/hardware lab items honestly kept not_run!
    vplan = json.loads((exp / "verification-plan.json").read_text(encoding="utf-8"))
    assert vplan["counts"]["passed"] == 7
    assert vplan["counts"]["not_run"] == 5
    assert sum(1 for c in vplan["criteria"] if c["status"] == "passed") == 8
    assert sum(1 for c in vplan["criteria"] if c["status"] == "not_run") == 5
    assert vplan["requirements"]["REQ-MODE-02"] == "passed"
    assert vplan["requirements"]["REQ-FIT-02"] == "passed"
    assert vplan["requirements"]["REQ-FIT-01"] == "not_run"
    assert vplan["requirements"]["REQ-TIME-01"] == "not_run"

    # Trade study (Phase F Pareto + 4 deterministic sweeps) & ICD & ReqIF artifacts present
    trade = json.loads((exp / "trade-report.json").read_text(encoding="utf-8"))
    assert len(trade["candidates"]) == 12
    assert (exp / "trade-report.md").exists()
    assert len(trade["pareto"]["frontier_ids"]) == 3
    assert len(trade["sensitivity_sweeps"]) == 4
    sw_share = next(sw for sw in trade["sensitivity_sweeps"] if sw["id"] == "neural-dnn-duty-share")
    assert sw_share["first_infeasible_points"]["Neural / Base cell / Base RAM"]["sample_value"] == 55.0
    assert sw_share["first_infeasible_points"]["Neural / Base cell / Base RAM"]["last_feasible_value"] == 50.0
    sw_lat = next(sw for sw in trade["sensitivity_sweeps"] if sw["id"] == "dnn-latency-margin")
    assert sw_lat["first_infeasible_points"]["Neural / Larger cell / Base RAM"]["sample_value"] == 10.5
    assert (out / "reports/icd/ICD.md").exists()
    assert (out / "reports/hearing-aid.reqif").exists()

    # Explorer JS compiles cleanly with Node.js
    node = shutil.which("node")
    if node:
        html = (exp / "index.html").read_text(encoding="utf-8")
        scripts = re.findall(r"<script>(.*?)</script>", html, flags=re.DOTALL)
        assert scripts
        js_file = tmp_path / "explorer_check.mjs"
        js_file.write_text(max(scripts, key=len), encoding="utf-8")
        chk = subprocess.run([node, "--check", str(js_file)], capture_output=True, text=True, check=False)
        assert chk.returncode == 0, f"Explorer JS syntax error: {chk.stderr}"
