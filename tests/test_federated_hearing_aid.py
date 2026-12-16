"""End-to-end regression suite for the Federated Hearing Aid showcase (SYS-11/12/13 & R1-R7)."""
from __future__ import annotations

import copy
import importlib.util
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from seh import evidence, federation_budgets, federation_impact
from seh.backends import load_federated_bundle

REPO_ROOT = Path(__file__).resolve().parents[1]
DEMO_SCRIPT = REPO_ROOT / "hearing-aid" / "federation" / "scripts" / "run_federated_demo.py"
EXPECTED_CAPELLA_DIGEST = "2139d45547fb3d48033e518adc125dfed6fdb6129968757aa7db91aed7bebeca"
NPU_NODE = "bd0d6f2c-eb8c-574b-86d2-76acbda569b8"
DNN_PA_FN = "ea5cfb1f-d08a-551c-8aec-6d778eb2a462"


def _load_demo_module():
    spec = importlib.util.spec_from_file_location("ha_federated_demo", DEMO_SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _find_headless_browser() -> str | None:
    for candidate in (
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        shutil.which("chromium"),
        shutil.which("google-chrome"),
        shutil.which("msedge"),
    ):
        if candidate and Path(candidate).is_file():
            return str(candidate)
    return None


def _render_dom_headless(browser: str, html_path: Path, fragment: str, tmp_path: Path, tag: str) -> str:
    ud = tmp_path / f"edge-profile-{tag}"
    ud.mkdir(parents=True, exist_ok=True)
    uri = html_path.resolve().as_uri() + f"#{fragment}"
    cmd = [browser, "--headless=new", "--disable-gpu", "--no-first-run", f"--user-data-dir={ud}"]
    if sys.platform.startswith("linux"):
        cmd.append("--no-sandbox")
    cmd.extend(["--dump-dom", uri])
    res = subprocess.run(cmd, check=False, capture_output=True, timeout=30)
    stderr_text = res.stderr.decode("utf-8", errors="replace") if res.stderr else ""
    assert res.returncode == 0, f"Headless browser render failed (rc={res.returncode}): {stderr_text}"
    assert res.stdout is not None and len(res.stdout) > 0, f"Empty browser stdout; stderr={stderr_text}"
    return res.stdout.decode("utf-8")


def test_federated_hearing_aid_six_case_audited_loop_comparison_and_browser(tmp_path: Path) -> None:
    """Verify all 6 cases, R6 audited workflow records, R7 comparison/ranking, FED-002 block, and live browser DOM."""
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

    # R6: Real audited workflow records (NOT standalone_unlinked!) with 3 run.json + verified audit chain + pending review
    aw = bundle["audited_workflow_records"]
    assert aw["audit_chain_verified"] is True
    assert aw["audit_chain_entries"] >= 3
    run_jsons = list((out_dir / "npu-edit-workspace").rglob("run.json"))
    assert len(run_jsons) == 3
    for key in ("boundary_6ms", "slower_6p5ms", "restore_4ms"):
        rec = aw[key]
        assert rec["mode"] == "audited_engineering"
        assert rec["status"] == "experiment_applied"
        assert rec["human_review"] == "pending"
        assert (out_dir / rec["run_json_path"]).is_file()
        assert (out_dir / rec["explanation_path"]).is_file()
        assert (out_dir / rec["application_json_path"]).is_file()
        assert (out_dir / rec["semantic_diff_path"]).is_file()
        assert (out_dir / rec["checkpoint_dir"]).is_dir()
    assert aw["restore_4ms"]["restored_to_base_digest"] is True

    cases = bundle["acceptance_cases"]

    # Case 1: Baseline DNN (8.0 ms, +2.0 ms) + multi-product v2 reconciliation
    base = cases["baseline_dnn_4p0ms"]
    assert base["dnn_chain"]["total_ms"] == pytest.approx(8.0)
    assert base["dnn_chain"]["slack_ms"] == pytest.approx(2.0)
    assert base["dnn_chain"]["status"] == "met"
    assert base["everyday_chain"]["total_ms"] == pytest.approx(3.0)
    assert base["mvdr_chain"]["total_ms"] == pytest.approx(5.0)
    assert all(r["status"] == "reconciled" for r in base["reconciliation"])
    assert len([r for r in base["reconciliation"] if r["mode"] == "DNN"]) == 2  # Flex AND Neural!
    assert base["mode_capacity"]["DNN"]["resident"]["ram_kib"] == pytest.approx(256.0)
    assert base["mode_capacity"]["DNN"]["active_scratch"]["ram_kib"] == pytest.approx(128.0)

    # Case 2: Boundary DNN (10.0 ms, 0.0 ms inclusive)
    bnd = cases["boundary_dnn_6p0ms"]
    assert bnd["dnn_chain"]["total_ms"] == pytest.approx(10.0)
    assert bnd["dnn_chain"]["slack_ms"] == pytest.approx(0.0)
    assert bnd["dnn_chain"]["status"] == "met"

    # Case 3, 4, 5: Slower DNN (10.5 ms, -0.5 ms REQ-TIME-01 violation; Everyday & MVDR unchanged!)
    slow = cases["slower_dnn_6p5ms"]
    assert slow["dnn_chain"]["total_ms"] == pytest.approx(10.5)
    assert slow["dnn_chain"]["slack_ms"] == pytest.approx(-0.5)
    assert slow["dnn_chain"]["status"] == "missed"
    assert slow["everyday_chain"]["total_ms"] == pytest.approx(3.0)
    assert slow["mvdr_chain"]["total_ms"] == pytest.approx(5.0)
    assert list(slow["violated_requirements"].keys()) == ["REQ-TIME-01"]
    assert slow["indeterminate_requirements"] == {}
    assert {v["variant_id"] for v in slow["affected_variants"]} == {"Neural", "Flex"}
    assert {v["variant_id"] for v in slow["unaffected_variants"]} == {"Essential"}
    flex = next(v for v in slow["affected_variants"] if v["variant_id"] == "Flex")
    assert "MVDR" in flex["retained_unaffected_modes"]

    # R5: Complete witness paths through PA function, chain, requirement, criterion, and variant!
    imp = bundle["impact_paths_slower_candidate"]
    wp_kinds = {w["target_kind"] for w in imp["witness_paths"]}
    assert {"system_function", "latency_chain", "requirement", "acceptance_criterion", "product_variant"} <= wp_kinds
    assert bundle["verification_status"]["engineering_approval"] == "pending"
    assert bundle["verification_status"]["native_capella_validation"] == "not_run"

    # Case 6 (R5): Missing DNN contribution -> indeterminate (NOT violated!), partial_result=True
    miss = cases["missing_dnn_contribution"]
    assert miss["status"] == "indeterminate"
    assert miss["dnn_chain"]["status"] == "unknown"
    assert miss["dnn_chain"]["total_ms"] is None
    assert miss["violated_requirements"] == {}
    assert "REQ-TIME-01" in miss["indeterminate_requirements"]
    assert miss["partial_result"] is True

    # R3: Incompatible PCM contract blocks dependent budgets AND fails Explorer --strict with exit 1!
    bdiag = bundle["binding_diagnostics"]
    assert bdiag["incompatible_pcm_status"] == "blocked_by_boundary_contract"
    assert bdiag["incompatible_explorer_strict_exit_code"] == 1
    assert any(q["code"] == "FED-002" for q in bdiag["incompatible_pcm_quarantined"])
    assert any(f["code"] == "FB-001" for f in bdiag["incompatible_pcm_findings"])

    # R7: Direct baseline-vs-slower comparison & candidate ranking excludes indeterminate/blocked!
    cmp = bundle["baseline_vs_slower_comparison"]
    assert cmp["end_to_end_delta"]["latency_delta_ms"] == pytest.approx(2.5)
    assert cmp["end_to_end_delta"]["margin_delta_ms"] == pytest.approx(-2.5)
    assert cmp["recovery_verified"] is True
    assert cmp["variant_eligibility_under_slower"]["Essential"]["eligible"] is True
    assert cmp["variant_eligibility_under_slower"]["Neural"]["eligible"] is False
    excluded_ids = {c["candidate_id"] for c in cmp["candidate_ranking"]["excluded_from_passing_ranking"]}
    passing_ids = {c["candidate_id"] for c in cmp["candidate_ranking"]["passing_ranked"]}
    failing_ids = {c["candidate_id"] for c in cmp["candidate_ranking"]["failing_candidates"]}
    assert excluded_ids == {"missing_dnn_contribution", "incompatible_pcm", "boundary_dnn_6p0ms"}
    assert passing_ids == {"baseline_dnn_4p0ms", "restored_dnn_4p0ms"}
    assert failing_ids == {"slower_dnn_6p5ms"}
    assert not (passing_ids & excluded_ids)

    # KerML Phase A + B showcase assertions (.kerml + .kpar mount, subtype FED-002, calc & assert constraints)
    kerml = bundle["kerml_showcase"]
    assert kerml["multifile_kerml_sources"] == ["audio_dsp.sysml", "dsp_types.kerml"]
    assert kerml["kpar_checksums_verified"] is True
    assert kerml["kpar_parity_with_loose_files"] is True
    assert kerml["kpar_drift_pre_check_passed"] is True
    assert kerml["kpar_drift_detected"] is True
    assert kerml["subtype_boundary_verified"] is True
    assert kerml["dsp_derived_power_mw"] == pytest.approx(1.8)
    assert kerml["dsp_derived_power_unit"] == "mW"
    assert kerml["dsp_calc_latency_ms"] == pytest.approx(1.8)
    assert kerml["npu_calc_latency_baseline_ms"] == pytest.approx(4.0)
    assert kerml["npu_calc_latency_slower_ms"] == pytest.approx(6.5)
    assert kerml["npu_stage_target_baseline"] == "passed"
    assert kerml["npu_stage_target_slower"] == "failed"
    assert all(
        c["status"] == "passed" for c in kerml["baseline_subsystem_constraints"] if c["asserted"]
    )

    # Phase F showcase assertions: Pareto frontier, 4 deterministic sweeps, and scoped federated gating!
    pf = bundle["phase_f_trade_summary"]
    assert pf["candidate_count"] == 12
    assert len(pf["baseline_pareto_frontier"]) == 3
    assert pf["baseline_profile_leaders"]["Neural access"] == ["Neural / Larger cell / Base RAM"]
    assert pf["slower_neural_access_status"] == "no_feasible_option"
    assert pf["slower_profile_leaders"]["Affordability"] == ["Essential / Base cell / Base RAM"]
    assert pf["incompatible_all_profiles_ineligible"] is True
    assert pf["sweep_ids"] == [
        "neural-dnn-duty-share",
        "dnn-latency-margin",
        "battery-cell-energy",
        "dnn-scratch-sram",
    ]
    assert pf["neural_dnn_share_first_infeasible"]["sample_value"] == pytest.approx(55.0)
    assert pf["neural_dnn_share_first_infeasible"]["last_feasible_value"] == pytest.approx(50.0)
    assert (out_dir / "explorer-baseline" / "trade-report.md").is_file()

    # Verify review-bundle.json contains zero private workstation paths
    bundle_text = (out_dir / "review-bundle.json").read_text(encoding="utf-8")
    for forbidden in ("C:\\Work", "C:/Work", "Users\\pm", "Users/pm", "p.mannerheim"):
        assert forbidden not in bundle_text

    # Verify Explorer HTML syntax
    slower_html_path = out_dir / "explorer-slower" / "index.html"
    assert (out_dir / "explorer-incompatible" / "index.html").is_file()
    html_text = slower_html_path.read_text(encoding="utf-8")
    assert "federationView()" in html_text
    assert '<th scope="col">' in html_text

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


def test_federated_hearing_aid_headless_browser_dom_utf8(tmp_path: Path) -> None:
    """Item 3 & R7: Real headless browser DOM render decoded explicitly as UTF-8; explicit pytest.skip if unavailable."""
    browser = _find_headless_browser()
    if not browser:
        pytest.skip("No headless Chromium/Edge browser available on this host")
    demo = _load_demo_module()
    out_dir = tmp_path / "browser-run"
    demo.run_demo(out_dir)

    dom_slow = _render_dom_headless(browser, out_dir / "explorer-slower" / "index.html", "Federation", tmp_path, "slow")
    assert "<h2>Federated cross-model analysis</h2>" in dom_slow
    assert "10.5 ms" in dom_slow
    assert "REQ-TIME-01" in dom_slow
    assert '<th scope="col">' in dom_slow
    assert "ENGINEERING ASSESSMENT: FAILED" in dom_slow

    dom_blk = _render_dom_headless(
        browser, out_dir / "explorer-incompatible" / "index.html", "Federation", tmp_path, "blk"
    )
    assert "ENGINEERING ASSESSMENT: BLOCKED" in dom_blk
    assert "Quarantined boundary contracts" in dom_blk
    assert "FED-002" in dom_blk

    dom_trade = _render_dom_headless(
        browser, out_dir / "explorer-baseline" / "index.html", "Trade%20study", tmp_path, "trade"
    )
    assert "Pareto frontier" in dom_trade
    assert "Deterministic sensitivity sweeps" in dom_trade
    assert "Neural DNN duty share" in dom_trade


def test_p2_review_probes_converted_to_mandatory_assertions(tmp_path: Path) -> None:
    """R1/R2/R5: Mandatory assertions for every diagnostic probe (seconds, extra-mode, reversed, budget-only, without-map, without-net, reverse witness, schema)."""
    demo = _load_demo_module()
    out_dir = tmp_path / "probes"
    demo.run_demo(out_dir)

    root = out_dir / "case-slower-6p5ms"
    study = json.loads((root / "decisions/hearing-aid-resources.json").read_bytes())
    mapping = json.loads((root / "federation/config/budget-mapping.json").read_bytes())
    records = json.loads((root / "needs/hearing-aid.json").read_bytes())
    variants = json.loads((root / "config/variants.json").read_bytes())
    budget = json.loads((root / "decisions/hearing-aid-budget-v2.json").read_bytes())
    bundle = load_federated_bundle(root, records=records)

    def run_eval(m_spec: dict, b_spec: dict) -> dict:
        return federation_budgets.evaluate_federated_codesign(
            bundle,
            study,
            m_spec,
            budget_spec=b_spec,
            variants_spec=variants,
            evidence_digest=evidence.digest(records),
            variants_digest=evidence.digest(variants),
        )

    ctrl = run_eval(copy.deepcopy(mapping), copy.deepcopy(budget))
    assert ctrl["passed"] is False
    assert ctrl["codesign"]["chains"]["DNN-SPEECH-FRAME"]["total_ms"] == pytest.approx(10.5)

    # Probe 1 (seconds): changing target_unit to 's' or 'us' MUST preserve exact 10.5 ms failure!
    for unit in ("s", "us"):
        m_u = copy.deepcopy(mapping)
        next(r for r in m_u["mappings"] if r["id"] == "HA-MAP-NPU-LATENCY")["target_unit"] = unit
        r_u = run_eval(m_u, copy.deepcopy(budget))
        assert r_u["passed"] is False
        assert r_u["codesign"]["chains"]["DNN-SPEECH-FRAME"]["total_ms"] == pytest.approx(10.5)

    # Probe 2 & 3 (extra-mode & reversed): undeclared OFF rejected identically regardless of mapping order!
    m_extra = copy.deepcopy(mapping)
    row = next(r for r in m_extra["mappings"] if r["id"] == "HA-MAP-NPU-LATENCY")
    extra = copy.deepcopy(row)
    extra.update(id="review-extra-mode", mode="OFF", contributions=extra["contributions"][:1])
    m_extra["mappings"].append(extra)
    m_rev = copy.deepcopy(m_extra)
    m_rev["mappings"].reverse()
    r_extra = run_eval(m_extra, copy.deepcopy(budget))
    r_rev = run_eval(m_rev, copy.deepcopy(budget))
    assert r_extra["passed"] is False and r_rev["passed"] is False
    assert r_extra["codesign"]["chains"]["DNN-SPEECH-FRAME"]["total_ms"] is None
    assert r_rev["codesign"]["chains"]["DNN-SPEECH-FRAME"]["total_ms"] is None

    # Probe 4 (budget-only): Flex DNN=111 changes analysis_digest AND reports both Flex & Neural separately!
    b_mod = copy.deepcopy(budget)
    b_mod["products"]["Flex"]["modes"]["DNN"]["latency_ms"] = 111
    r_bmod = run_eval(copy.deepcopy(mapping), b_mod)
    assert r_bmod["analysis_digest"] != ctrl["analysis_digest"]
    dnn_rec = {r["product"]: r["parametric_ms"] for r in r_bmod["reconciliation"] if r["mode"] == "DNN"}
    assert dnn_rec == {"Flex": 111.0, "Neural": 8.0}

    # Probe 5 & 6 (without-net & without-map): MUST fail indeterminate (total_ms=None), NEVER false-pass!
    m_nonet = copy.deepcopy(mapping)
    row_nn = next(r for r in m_nonet["mappings"] if r["id"] == "HA-MAP-NPU-LATENCY")
    row_nn["contributions"] = [c for c in row_nn["contributions"] if c["element_id"] != "ha-npu-act-net"]
    r_nonet = run_eval(m_nonet, copy.deepcopy(budget))
    assert r_nonet["passed"] is False
    assert r_nonet["indeterminate"] is True
    assert r_nonet["codesign"]["chains"]["DNN-SPEECH-FRAME"]["total_ms"] is None

    m_nomap = copy.deepcopy(mapping)
    m_nomap["mappings"] = [r for r in m_nomap["mappings"] if r["id"] != "HA-MAP-NPU-LATENCY"]
    r_nomap = run_eval(m_nomap, copy.deepcopy(budget))
    assert r_nomap["passed"] is False
    assert r_nomap["indeterminate"] is True
    assert r_nomap["codesign"]["chains"]["DNN-SPEECH-FRAME"]["total_ms"] is None

    # Probe 7 (reverse witness from PA function): non-empty witness paths back to SysML contributors & forward to variants!
    rev_imp = federation_impact.analyze_federated_impact(
        root,
        DNN_PA_FN,
        study_path=Path("decisions/hearing-aid-resources.json"),
        mapping_path=Path("federation/config/budget-mapping.json"),
        records_path=Path("needs/hearing-aid.json"),
        variants_path=Path("config/variants.json"),
        budget_path=Path("decisions/hearing-aid-budget-v2.json"),
    )
    assert {w["target_id"] for w in rev_imp["witness_paths"]} >= {"ha-npu-act-net", "DNN-SPEECH-FRAME", "REQ-TIME-01", "Neural", "Flex"}

    # Probe 8 (proposal schema accepts federation_digest)
    prop = json.loads((REPO_ROOT / "hearing-aid/proposals/cr001-alt-b-dsp-software.json").read_bytes())
    assert evidence.schema_errors({**prop, "federation_digest": bundle.federation_digest}, "proposal") == []

    # Probe 9 (review-48defd8.py): Two-mode overload on NPU MUST NOT be masked by Capella's 70 MMAC/s estimate,
    # and Flex DNN=111 on an otherwise passing baseline graph MUST be excluded from recommendation!
    base_root = out_dir / "case-baseline"
    base_study = json.loads((base_root / "decisions/hearing-aid-resources.json").read_bytes())
    base_map = json.loads((base_root / "federation/config/budget-mapping.json").read_bytes())
    base_budget = json.loads((base_root / "decisions/hearing-aid-budget-v2.json").read_bytes())
    base_bundle = load_federated_bundle(base_root, records=records)

    b_dis = copy.deepcopy(base_budget)
    b_dis["products"]["Flex"]["modes"]["DNN"]["latency_ms"] = 111.0
    r_dis = federation_budgets.evaluate_federated_codesign(base_bundle, base_study, base_map, budget_spec=b_dis)
    assert r_dis["graph_feasible"] is True
    assert r_dis["reconciliation_status"] == "disagreement"
    assert r_dis["recommendation_eligible"] is False
    assert any(e["product"] == "Flex" and e["mode"] == "DNN" for e in r_dis["excluded_from_recommendation"])

    s_ov = copy.deepcopy(base_study)
    s_ov["function_demands"][DNN_PA_FN]["demand"]["compute_mmac_s"] = 70.0
    s_ov["node_capacities"][NPU_NODE]["capacity"]["compute_mmac_s"] = 120.0
    m_ov = copy.deepcopy(base_map)
    comp_map = next(r for r in m_ov["mappings"] if r["id"] == "HA-MAP-NPU-COMPUTE")
    extra_ov = copy.deepcopy(comp_map)
    extra_ov.update(id="HA-MAP-NPU-OTHER", mode="MVDR")
    m_ov["mappings"].append(extra_ov)
    r_ov = federation_budgets.evaluate_federated_codesign(base_bundle, s_ov, m_ov, budget_spec=base_budget, fail_on="error")
    assert r_ov["passed"] is False
    assert r_ov["codesign"]["nodes"][NPU_NODE]["resources"]["compute_mmac_s"]["status"] == "over"
    assert r_ov["codesign"]["nodes"][NPU_NODE]["resources"]["compute_mmac_s"]["margin"] == pytest.approx(-38.0)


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
