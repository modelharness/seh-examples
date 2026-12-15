"""Generate native editable Capella 7.1.0 diagrams (OAB/SAB/LDFB/LAB/PDFB/PAB),
run Sirius-session validation, archive the native validation summary, refresh
all digest-bound artifacts (including CR-001 proposals & costed studies), and
export crisp vector SVGs.

Requires a local Eclipse Capella 7.1.0 runner prepared with SEH's plugins
(`tools/native-diagrams/prepare.ps1`).
"""
from __future__ import annotations

import argparse
import json
import shutil
import tempfile
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid5

import capellambse
from seh import (
    architecture,
    changes,
    diagrams,
    evidence,
    inspection,
    lifecycle,
    workflow,
)

REPO = Path(__file__).resolve().parents[2]
HA_ROOT = REPO / "hearing-aid"
MODEL_NAME = "Hearing Aid Product Family"


def _write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def generate(capella_exe: Path) -> dict[str, object]:
    capella_exe = capella_exe.resolve()
    ids = json.loads((HA_ROOT / "config/ids.json").read_text(encoding="utf-8"))
    records = json.loads((HA_ROOT / "needs/hearing-aid.json").read_text(encoding="utf-8"))

    with tempfile.TemporaryDirectory(prefix="seh-ha-diag-") as td:
        work_root = Path(td) / "ha"
        shutil.copytree(HA_ROOT / "config", work_root / "config")
        shutil.copytree(HA_ROOT / "model", work_root / "model")
        shutil.copytree(HA_ROOT / "needs", work_root / "needs")

        lifecycle.prepare(work_root, "base")
        ctx = evidence.model_context(work_root, "base")
        elems, rels, _ = architecture.project(ctx)

        def layer_exchanges(layer: str) -> list[str]:
            return sorted(r["id"] for r in rels if r["layer"] == layer and r["type"] == "FunctionalExchange")

        def layer_leaf_funcs(layer: str) -> list[str]:
            parents = {e["parent"] for e in elems.values() if e["category"] == "function" and e["parent"] in elems}
            return sorted(
                u for u, e in elems.items()
                if e["layer"] == layer and e["category"] == "function" and u not in parents and e["parent"] in elems
            )

        def layer_comps(layer: str) -> list[str]:
            parents = {e["parent"] for e in elems.values() if e["category"] == "component" and e["parent"] in elems}
            return sorted(
                u for u, e in elems.items()
                if e["layer"] == layer and e["category"] == "component" and u not in parents
            )

        roots = {
            "OA": "d49881fb-9cae-49aa-b6d4-aab32f0e6fb9",
            "SA": "1a77f170-1590-40c5-8b88-2bae9f746c59",
            "LA": "98b79e49-c14f-4d87-ae36-08eaf0be94b1",
            "PA": "105d39ce-f788-42bf-a90e-1c383b18a679",
        }
        arch_roots = {
            "OA": "034cb99b-c9ff-4505-99dd-4258bf624bf5",
            "SA": "df51bf41-b0f7-4c14-9b0a-0065e09438d6",
            "LA": "324a21e8-c454-4683-a878-b2fd94252a90",
            "PA": "2c36d74a-adeb-45bb-b93e-204c61b63174",
        }

        spec = {
            "requirement_ids": ["REQ-FIT-01", "REQ-VOICE-01", "REQ-MODE-01", "REQ-EXT-01"],
            "views": [
                {
                    "key": "oab",
                    "kind": "architecture",
                    "layer": "OA",
                    "title": "Hearing Aid Operational Architecture",
                    "root": arch_roots["OA"],
                    "components": layer_comps("OA"),
                    "functions": layer_leaf_funcs("OA"),
                    "exchanges": layer_exchanges("OA"),
                },
                {
                    "key": "sab",
                    "kind": "architecture",
                    "layer": "SA",
                    "title": "Hearing Aid System Architecture",
                    "root": arch_roots["SA"],
                    "components": layer_comps("SA"),
                    "functions": layer_leaf_funcs("SA"),
                    "exchanges": layer_exchanges("SA"),
                },
                {
                    "key": "ldfb",
                    "kind": "dataflow",
                    "layer": "LA",
                    "title": "Hearing Aid Logical Data Flow",
                    "root": roots["LA"],
                    "exchanges": layer_exchanges("LA"),
                },
                {
                    "key": "lab",
                    "kind": "architecture",
                    "layer": "LA",
                    "title": "Hearing Aid Logical Architecture",
                    "root": arch_roots["LA"],
                    "components": layer_comps("LA"),
                    "functions": layer_leaf_funcs("LA"),
                    "exchanges": layer_exchanges("LA"),
                },
                {
                    "key": "pdfb",
                    "kind": "dataflow",
                    "layer": "PA",
                    "title": "Hearing Aid Physical Data Flow",
                    "root": roots["PA"],
                    "exchanges": layer_exchanges("PA"),
                },
                {
                    "key": "pab",
                    "kind": "architecture",
                    "layer": "PA",
                    "title": "Hearing Aid Physical Architecture",
                    "root": arch_roots["PA"],
                    "components": layer_comps("PA"),
                    "functions": layer_leaf_funcs("PA"),
                    "exchanges": layer_exchanges("PA"),
                    "physical_links": sorted(ids["LINKS"].values()),
                },
            ],
        }
        _write_json(work_root / "proposals/diagrams-spec.json", spec)

        plan_records = json.loads(json.dumps(records))
        needed_uids = set()
        for v in spec["views"]:
            needed_uids.add(v["root"])
            needed_uids.update(v.get("components", []))
            needed_uids.update(v.get("functions", []))
            needed_uids.update(v.get("exchanges", []))
            needed_uids.update(v.get("physical_links", []))
        for uid in sorted(needed_uids):
            if not any(x["model_id"] == uid and x["record_id"] == "REQ-VOICE-01" for x in plan_records["links"]):
                plan_records["links"].append(
                    {
                        "id": f"LINK-DIAG-{len(plan_records['links']) + 1:03d}",
                        "status": "draft",
                        "record_id": "REQ-VOICE-01",
                        "model_id": uid,
                        "relation": "placement",
                        "rationale": "Diagram view scope anchor.",
                    }
                )
        _write_json(work_root / "needs/diag-records.json", plan_records)

        diagrams.plan(
            work_root,
            SimpleNamespace(
                run_id="ha-diag-plan",
                workcopy="base",
                records=Path("needs/diag-records.json"),
                spec=Path("proposals/diagrams-spec.json"),
                request="Generate 6 native Capella 7.1.0 diagrams (OAB/SAB/LDFB/LAB/PDFB/PAB)",
                extend=False,
            ),
        )
        run_inputs = work_root / "runs/ha-diag-plan/inputs"
        wf = workflow.run(
            work_root,
            "ha-diag-apply",
            "Generate and validate 6 native Capella 7.1.0 diagrams",
            json.loads((run_inputs / "evidence.json").read_text(encoding="utf-8")),
            json.loads((run_inputs / "proposal.json").read_text(encoding="utf-8")),
            destination="diagrammed",
            workcopy="base",
            allow_draft=True,
            capella=capella_exe,
            open_session=True,
        )
        if not wf["passed"]:
            raise RuntimeError(f"Diagram workflow failed: {wf}")

        val_comp = json.loads((work_root / wf["native_report"]).read_text(encoding="utf-8"))

        # Stage diagrammed model atomically before replacing reference model
        staged = Path(td) / "verified_model"
        shutil.copytree(work_root / "work/diagrammed/project", staged)
        dest_model = HA_ROOT / "model" / MODEL_NAME
        if dest_model.exists():
            shutil.rmtree(dest_model)
        shutil.copytree(staged, dest_model)

    # Refresh manifest + all digest-bound files in HA_ROOT
    manifest_files = [
        {"path": f"model/{MODEL_NAME}/{k}", "sha256": v}
        for k, v in sorted(inspection.hashes(dest_model).items())
    ]
    _write_json(
        HA_ROOT / "config/model-manifest.json",
        {"capella_version": "7.1.0", "project": MODEL_NAME, "files": manifest_files},
    )

    new_ctx = evidence.model_context(HA_ROOT)
    new_digest = new_ctx["base_digest"]
    ev_digest = evidence.digest(records)

    # Archive sanitized native Capella 7.1.0 validation summary (no local machine paths!)
    _write_json(
        HA_ROOT / "validation/native-validation-summary.json",
        {
            "schema_version": 1,
            "capella_version": "7.1.0",
            "mode": "sirius_open_session",
            "model_digest": new_digest,
            "status": val_comp["status"],
            "before": val_comp["before"],
            "after": val_comp["after"],
            "added": val_comp["added"],
            "removed": val_comp["removed"],
            "introduced_errors": [f for f in val_comp.get("introduced", []) if f.get("level") == "Error"],
            "diagrams_generated": [
                "[OAB] Hearing Aid Operational Architecture",
                "[SAB] Hearing Aid System Architecture",
                "[LDFB] Hearing Aid Logical Data Flow",
                "[LAB] Hearing Aid Logical Architecture",
                "[PDFB] Hearing Aid Physical Data Flow",
                "[PAB] Hearing Aid Physical Architecture",
            ],
            "note": "Generated by Eclipse Capella 7.1.0 Sirius-session validation on the shipped model revision.",
        },
    )

    v_spec = json.loads((HA_ROOT / "config/variants.json").read_text(encoding="utf-8"))
    v_spec["model_digest"] = new_digest
    v_spec["evidence_digest"] = ev_digest
    _write_json(HA_ROOT / "config/variants.json", v_spec)

    b_spec = json.loads((HA_ROOT / "decisions/hearing-aid-budget-v2.json").read_text(encoding="utf-8"))
    b_spec["family_digest"] = evidence.digest(v_spec)
    _write_json(HA_ROOT / "decisions/hearing-aid-budget-v2.json", b_spec)

    t_spec = json.loads((HA_ROOT / "decisions/hearing-aid-trade-v2.json").read_text(encoding="utf-8"))
    t_spec["budget_digest"] = evidence.digest(b_spec)
    _write_json(HA_ROOT / "decisions/hearing-aid-trade-v2.json", t_spec)

    # Update all 3 CR-001 proposals AND recompute deterministic UUID5s in CR-001 costed resource studies!
    base_cd = json.loads((HA_ROOT / "decisions/hearing-aid-resources.json").read_text(encoding="utf-8"))
    pa = ids["PA"]
    for fname in ("cr001-alt-a-unallocated.json", "cr001-alt-b-dsp-software.json", "cr001-alt-c-afe-assisted.json"):
        pf = HA_ROOT / "proposals" / fname
        p = json.loads(pf.read_text(encoding="utf-8"))
        p["base_digest"] = new_digest
        p["evidence_digest"] = ev_digest
        _write_json(pf, p)

    dsp_afc_uid = str(uuid5(changes.NAMESPACE, f"PROP-CR001-B-DSP-SOFTWARE:OP-AFC-PA:{new_digest}"))
    afe_afc_uid = str(uuid5(changes.NAMESPACE, f"PROP-CR001-C-AFE-ASSISTED:OP-AFC-PA:{new_digest}"))

    study_b = json.loads(json.dumps(base_cd))
    study_b["basis"] = "CR-001 Alt B costed study: adds software DSP feedback filter (+28 MMAC/s, +64 KiB, +0.6 mW, +2.5 ms WCET) on Audio DSP."
    study_b["function_demands"][dsp_afc_uid] = {
        "name": "Run DSP feedback filter",
        "demand": {"compute_mmac_s": 28.0, "ram_kib": 64.0, "power_mw": 0.60},
        "wcet_ms": 2.5,
    }
    for cname in ("EVERYDAY-BYPASS-FRAME", "MVDR-SPEECH-FRAME", "DNN-SPEECH-FRAME"):
        fns = study_b["latency_chains"][cname]["functions"]
        fns.insert(fns.index(pa["fgain"]), dsp_afc_uid)
    _write_json(HA_ROOT / "decisions/cr001-alt-b-resources.json", study_b)

    study_c = json.loads(json.dumps(base_cd))
    study_c["basis"] = "CR-001 Alt C costed study: adds hardware-assisted ASIC feedback filter (+6 MMAC/s, +16 KiB, +0.2 mW, +0.5 ms WCET) on Acoustic Front-End ASIC."
    study_c["function_demands"][afe_afc_uid] = {
        "name": "Run ASIC feedback filter",
        "demand": {"compute_mmac_s": 6.0, "ram_kib": 16.0, "power_mw": 0.20},
        "wcet_ms": 0.5,
    }
    for cname in ("EVERYDAY-BYPASS-FRAME", "MVDR-SPEECH-FRAME", "DNN-SPEECH-FRAME"):
        fns = study_c["latency_chains"][cname]["functions"]
        fns.insert(1, afe_afc_uid)
    _write_json(HA_ROOT / "decisions/cr001-alt-c-resources.json", study_c)

    # Export crisp vector SVGs into docs/assets/
    assets = REPO / "docs/assets"
    assets.mkdir(parents=True, exist_ok=True)
    m = capellambse.MelodyModel(dest_model / f"{MODEL_NAME}.aird")
    slug_map = {
        "[OAB] Hearing Aid Operational Architecture": "hearing-aid-oab.svg",
        "[SAB] Hearing Aid System Architecture": "hearing-aid-sab.svg",
        "[LDFB] Hearing Aid Logical Data Flow": "hearing-aid-ldfb.svg",
        "[LAB] Hearing Aid Logical Architecture": "hearing-aid-lab.svg",
        "[PDFB] Hearing Aid Physical Data Flow": "hearing-aid-pdfb.svg",
        "[PAB] Hearing Aid Physical Architecture": "hearing-aid-pab.svg",
    }
    exported = {}
    for d in m.diagrams:
        if d.name in slug_map:
            svg = d.render("svg")
            out = assets / slug_map[d.name]
            out.write_text(svg, encoding="utf-8")
            exported[slug_map[d.name]] = len(svg)

    return {
        "diagrams_count": len(m.diagrams),
        "exported_svgs": exported,
        "native_validation_status": val_comp["status"],
        "native_after_counts": val_comp["after"],
        "base_digest": new_digest,
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--capella", type=Path, required=True)
    args = ap.parse_args()
    print(json.dumps(generate(args.capella), indent=2))
