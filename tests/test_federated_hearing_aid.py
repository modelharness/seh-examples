"""End-to-end regression suite for the Federated Hearing Aid showcase (SYS-11 / SYS-12 / SYS-13)."""
from __future__ import annotations

import importlib.util
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from seh import federation_budgets

REPO_ROOT = Path(__file__).resolve().parents[1]
DEMO_SCRIPT = REPO_ROOT / "hearing-aid" / "federation" / "scripts" / "run_federated_demo.py"
EXPECTED_CAPELLA_DIGEST = "2139d45547fb3d48033e518adc125dfed6fdb6129968757aa7db91aed7bebeca"
NPU_NODE = "bd0d6f2c-eb8c-574b-86d2-76acbda569b8"


def _load_demo_module():
    spec = importlib.util.spec_from_file_location("ha_federated_demo", DEMO_SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_federated_hearing_aid_six_case_review_loop_and_explorer(tmp_path: Path) -> None:
    """Verify all 6 acceptance cases, FED-002 block, restore recovery, Explorer HTML, and source preservation."""
    demo = _load_demo_module()
    out_dir = tmp_path / "fed-run"

    # Non-destructive check: existing directory must be refused
    existing = tmp_path / "existing-dir"
    existing.mkdir()
    with pytest.raises(FileExistsError):
        demo.run_demo(existing)

    bundle = demo.run_demo(out_dir)

    # Frozen digests & reference preservation
    manifest = bundle["frozen_input_manifest"]
    assert manifest["capella_model_digest"] == EXPECTED_CAPELLA_DIGEST
    assert manifest["baseline_federation_digest"] != manifest["slower_federation_digest"]
    assert manifest["restored_federation_digest"] == manifest["baseline_federation_digest"]
    assert bundle["source_preservation"]["all_sources_preserved"] is True
    assert bundle["source_preservation"]["manual_comments_preserved_on_edit"] is True
    assert bundle["source_preservation"]["restore_recovered_exact_federation_digest"] is True

    cases = bundle["acceptance_cases"]

    # Case 1: Baseline DNN (4.0 ms = 1200 + 2300 + 500 us -> 8.0 ms end-to-end, +2.0 ms margin)
    base = cases["baseline_dnn_4p0ms"]
    assert base["dnn_chain"]["total_ms"] == pytest.approx(8.0)
    assert base["dnn_chain"]["slack_ms"] == pytest.approx(2.0)
    assert base["dnn_chain"]["status"] == "met"
    assert base["everyday_chain"]["total_ms"] == pytest.approx(3.0)
    assert base["everyday_chain"]["slack_ms"] == pytest.approx(2.0)
    assert base["mvdr_chain"]["total_ms"] == pytest.approx(5.0)
    assert base["mvdr_chain"]["slack_ms"] == pytest.approx(5.0)
    assert all(r["status"] == "reconciled" for r in base["reconciliation"])
    assert base["mode_capacity"]["DNN"]["resident"]["ram_kib"] == pytest.approx(256.0)
    assert base["mode_capacity"]["DNN"]["active_scratch"]["ram_kib"] == pytest.approx(128.0)

    # Case 2: Boundary DNN (6.0 ms -> 10.0 ms end-to-end, 0.0 ms inclusive margin)
    bnd = cases["boundary_dnn_6p0ms"]
    assert bnd["dnn_chain"]["total_ms"] == pytest.approx(10.0)
    assert bnd["dnn_chain"]["slack_ms"] == pytest.approx(0.0)
    assert bnd["dnn_chain"]["status"] == "met"

    # Case 3, 4, 5: Slower DNN (6.5 ms -> 10.5 ms, -0.5 ms REQ-TIME-01 violation; Everyday & MVDR unchanged!)
    slow = cases["slower_dnn_6p5ms"]
    assert slow["dnn_chain"]["total_ms"] == pytest.approx(10.5)
    assert slow["dnn_chain"]["slack_ms"] == pytest.approx(-0.5)
    assert slow["dnn_chain"]["status"] == "missed"
    assert slow["everyday_chain"]["total_ms"] == pytest.approx(3.0)
    assert slow["everyday_chain"]["slack_ms"] == pytest.approx(2.0)
    assert slow["mvdr_chain"]["total_ms"] == pytest.approx(5.0)
    assert slow["mvdr_chain"]["slack_ms"] == pytest.approx(5.0)
    assert "REQ-TIME-01" in slow["violated_requirements"]
    assert {v["variant_id"] for v in slow["affected_variants"]} == {"Neural", "Flex"}
    assert {v["variant_id"] for v in slow["unaffected_variants"]} == {"Essential"}
    flex = next(v for v in slow["affected_variants"] if v["variant_id"] == "Flex")
    assert "MVDR" in flex["retained_unaffected_modes"]

    # Witness paths & evidence separation
    imp = bundle["impact_paths_slower_candidate"]
    assert imp["witness_paths"], "Expected ordered witness path from SysML NPU action to Capella PA function"
    assert imp["witness_paths"][0]["target_id"] == demo.DNN_PA_FN
    assert imp["affected_criteria"]
    assert bundle["verification_status"]["engineering_approval"] == "pending"
    assert bundle["verification_status"]["native_capella_validation"] == "not_run"

    # Case 6: Missing DNN contribution -> explicit unknown / indeterminate
    miss = cases["missing_dnn_contribution"]
    assert miss["status"] == "indeterminate"
    assert miss["dnn_chain"]["status"] == "unknown"
    assert miss["dnn_chain"]["total_ms"] is None

    # Incompatible PCM boundary contract -> FED-002 quarantine stops dependent budgets!
    bdiag = bundle["binding_diagnostics"]
    assert bdiag["incompatible_pcm_status"] == "blocked_by_boundary_contract"
    assert any(q["code"] == "FED-002" for q in bdiag["incompatible_pcm_quarantined"])
    assert any(f["code"] == "FB-001" for f in bdiag["incompatible_pcm_findings"])

    # Restore recovery -> exact 8.0 ms (+2.0 ms) and matching federation digest
    rest = cases["restored_dnn_4p0ms"]
    assert rest["dnn_chain"]["total_ms"] == pytest.approx(8.0)
    assert rest["dnn_chain"]["slack_ms"] == pytest.approx(2.0)
    assert rest["federation_digest_matches_baseline"] is True
    assert bundle["sysml_edit_receipts"]["restore_4ms"]["restored_to_base_digest"] is True

    # Verify review-bundle.json contains zero private workstation paths
    bundle_text = (out_dir / "review-bundle.json").read_text(encoding="utf-8")
    for forbidden in ("C:\\Work", "C:/Work", "Users\\pm", "Users/pm", "p.mannerheim"):
        assert forbidden not in bundle_text

    # Verify Explorer HTML accessible Federation table and JS syntax
    html_text = (out_dir / "explorer-slower" / "index.html").read_text(encoding="utf-8")
    assert "federationView()" in html_text
    assert '<th scope="col">' in html_text
    assert manifest["slower_federation_digest"] in html_text
    assert (out_dir / "explorer-slower" / "federation-report.json").is_file()

    node = shutil.which("node")
    if node:
        scripts = re.findall(r"<script(?![^>]*type=)[^>]*>(.*?)</script>", html_text, flags=re.DOTALL)
        assert scripts
        js_file = tmp_path / "ha_explorer_check.mjs"
        js_file.write_text(max(scripts, key=len), encoding="utf-8")
        chk = subprocess.run([node, "--check", str(js_file)], check=False, capture_output=True, text=True)
        assert chk.returncode == 0, f"Explorer JS syntax error: {chk.stderr}"
    else:
        assert sys.version_info >= (3, 13)


def test_federated_hearing_aid_npu_capacity_under_at_and_above_usable(tmp_path: Path) -> None:
    """SYS-12: Verify NPU compute capacity under (140), at usable (153.0 = 180*0.85), in reserve (160), and over (185)."""
    demo = _load_demo_module()
    base_sysml = (REPO_ROOT / "hearing-aid" / "federation" / "subsystems" / "neural_npu" / "neural_npu.sysml").read_text(
        encoding="utf-8"
    )

    def eval_compute(mmacs: int, fail_on: str) -> dict:
        tag = f"npu-{mmacs}-{fail_on}"
        mod_file = tmp_path / f"{tag}.sysml"
        mod_file.write_text(
            base_sysml.replace("attribute compute_load = 140 [MMAC/s];", f"attribute compute_load = {mmacs} [MMAC/s];"),
            encoding="utf-8",
        )
        staged = demo._stage_federated_copy(tmp_path / tag, npu_sysml_override=mod_file)
        return federation_budgets.evaluate_federated_project(
            staged,
            Path("decisions/hearing-aid-resources.json"),
            Path("federation/config/budget-mapping.json"),
            records_path=Path("needs/hearing-aid.json"),
            fail_on=fail_on,
        )

    r_under = eval_compute(140, "warning")
    r_at = eval_compute(153, "warning")
    r_res = eval_compute(160, "warning")
    r_over = eval_compute(185, "error")

    assert r_under["codesign"]["nodes"][NPU_NODE]["resources"]["compute_mmac_s"]["status"] == "within"
    assert r_at["codesign"]["nodes"][NPU_NODE]["resources"]["compute_mmac_s"]["load"] == pytest.approx(153.0)
    assert r_at["codesign"]["nodes"][NPU_NODE]["resources"]["compute_mmac_s"]["status"] == "within"
    assert r_res["codesign"]["nodes"][NPU_NODE]["resources"]["compute_mmac_s"]["status"] == "reserve"
    assert r_res["passed"] is False
    assert r_over["codesign"]["nodes"][NPU_NODE]["resources"]["compute_mmac_s"]["status"] == "over"
    assert r_over["passed"] is False
