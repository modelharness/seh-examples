# 11 — Federated Capella + SysML v2 Subsystems & Change Impact Loop

This opt-in extension demonstrates **cross-model systems engineering** across the
Hearing Aid Product Family Capella reference model (`2139d45547fb3d48033e518adc125dfed6fdb6129968757aa7db91aed7bebeca`)
and two versioned SysML v2 subsystem models:

| Subsystem ID | SysML v2 / KerML Source | Refines Capella PA Node | Bound Capella PA Ports |
|---|---|---|---|
| `subsys:audio_dsp` | `federation/subsystems/audio_dsp/{dsp_types.kerml, audio_dsp.sysml}` *(also verified as `.kpar` archive)* | `Audio DSP` (`99920ecc-fd3c-5707-b91a-d5b7877462db`) | `d93b2ca6-d3de-4762-b313-6ac32f7dfe0c` (`AlignedAudioFrame :> AudioFrame`), `e4f9f8ee-37a4-4a01-b264-0e7c1f34649a` (`CompensatedAudio`) |
| `subsys:neural_npu` | `federation/subsystems/neural_npu/neural_npu.sysml` | `Neural Accelerator (NPU)` (`bd0d6f2c-eb8c-574b-86d2-76acbda569b8`) | `ac00f6bb-1f54-4f8b-8b33-8b50c555d628` (`AudioFrame`), `28ac16de-03df-4162-8bb0-3dd743b6b1be` (`EnhancedCandidate`) |

> **Reference preservation:** The original Capella model (`hearing-aid/model/`), `config/model.toml`,
> `proposals/`, and CR-001 remain 100% untouched. Federation is mounted strictly opt-in inside
> fresh staged copies created by `run_federated_demo.py`.

## Compatible Core Revision & Installation

The federated showcase is pinned and verified against `modelharness/seh@8da201a`
(Python `3.13`, `capellambse == 0.8.1`), which includes Milestone 1 (`INT-01..INT-03`),
Milestone 2 (`SYS-11..SYS-13`), R1–R7 integrity gates, per-mode multi-node capacity evaluation,
and clean-room **KerML Phase A + B** (SI/ISQ dimensional algebra, `:>`/`:>>` inheritance,
subtype-aware `FED-002`, `.kpar` archive mounts, and safe `calc` / `assert constraint` evaluation).

```powershell
python -m pip install -r requirements.txt
```

> SysML v2 support in SEH remains explicitly labeled **experimental**. Independent OMG SysML v2
> validation, native Capella 7.1.0 validation, and live Eclipse SysON checks are tracked separately as `not_run`.

## One-Command Demonstration

Run from the companion repository root (`seh-examples/`), supplying a brand-new output directory:

```bash
python hearing-aid/federation/scripts/run_federated_demo.py --output tmp-federated-demo
```

The runner:
1. Stages isolated copies (refusing to overwrite any existing directory).
2. Replaces Capella's `Estimate neural speech mask` (`ea5cfb1f-d08a-551c-8aec-6d778eb2a462`) `4.0 ms` estimate with the sum of three sequential SysML v2 steps (`1200 us + 2300 us + 500 us = 4.0 ms`), preserving both `0.4 ms` NPU interconnect traversals once and the remaining `4.0 ms` of the chain (`8.0 ms` total, reconciled per-product against `hearing-aid-budget-v2.json`).
3. Executes all three NPU timing edits (`boundary-6ms`, `slower-6p5ms`, `restored-4ms`) through SEH's **evidence-bound `workflow.run`** path (`needs/npu-evidence.json`, `REQ-TIME-01`, `runs/*/run.json`, `runs/audit-chain.jsonl`, `explanation.md`, recoverable `checkpoint/`, `"mode": "audited_engineering"`, and `human_review.status == "pending"`).
4. Runs negative controls for missing DNN contribution (`indeterminate`, zero `violated_requirements`, `partial_result=True`) and incompatible boundary PCM item (`LegacyPcmStream` vs `AudioFrame`, triggering `FED-002` quarantine, stopping dependent calculations via `FB-001`, and failing `seh explore --strict` with exit code `1`).
5. Publishes interactive offline Explorer HTML bundles (`explorer-baseline/index.html`, `explorer-slower/index.html`, `explorer-incompatible/index.html`) with an accessible `Federation` table view and a machine-readable `review-bundle.json` containing a direct baseline-vs-slower comparison, candidate ranking (excluding indeterminate/blocked candidates), and a `kerml_showcase` verification summary.
6. Verifies **KerML Phase A + B** end-to-end: multi-file `.kerml` + `.sysml` resolution (`dsp_types.kerml`), subtype-aware `FED-002` (`AlignedAudioFrame :> AudioFrame` accepted with `subtype_match: true`), inherited parametric formula `mvdr_active_power = StagePowerMw(1.2 [V], 1.5 [mA]) = 1.8 [mW]`, in-model `calc` latency totals (`1.8 ms` DSP, `4.0 ms -> 6.5 ms` NPU) and `assert constraint` checks, plus deterministic `.kpar` archive mounting (`audio_dsp.kpar`) with loose-file parity and `verify_frozen_bundle` drift detection.
7. Runs **Phase F constraint-aware variant trade studies, Pareto analysis, and 4 deterministic sensitivity sweeps** (`hearing-aid-trade-v2.json`, emitted as `trade-report.json` + `trade-report.md` and interactive **Trade study** tabs in all 3 Explorers):
   - **Baseline (`8.0 ms` DNN):** 12 candidates evaluated, 3 global Pareto frontier configurations (`Essential / Base cell / Base RAM`, `Essential / Larger cell / Base RAM`, `Flex / Larger cell / Extra RAM`), and 4 bounded sweeps (`neural-dnn-duty-share` confirming the exact `50%` DNN share `16.0 h` boundary / `55%` first infeasible, `dnn-latency-margin` at `10.5 ms`, `battery-cell-energy`, and `dnn-scratch-sram`).
   - **Slower NPU (`10.5 ms` DNN):** Scoped federated gating automatically disqualifies `Neural` and `Flex` (`Neural access` -> `no_feasible_option`) while preserving `Essential / Base cell / Base RAM` as the eligible `Affordability` winner.
   - **Incompatible PCM (`FED-002`):** Quarantined boundary blocks all profiles (`no_feasible_option`) with zero eligible candidates.

### Standalone Phase F CLI Replay
```powershell
seh variant-trade --project-root hearing-aid --records needs/hearing-aid.json --variants config/variants.json --budgets decisions/hearing-aid-budget-v2.json --trade-offs decisions/hearing-aid-trade-v2.json --output tmp-phase-f --json
```

## Expected Quantitative Results (Synthetic Engineering Estimates)

| Case | NPU DNN Step Sum | End-to-End Chain | Margin vs. Deadline | Decision |
|---|---:|---:|---:|---|
| Baseline DNN (`1200 + 2300 + 500 us`) | `4.0 ms` | `8.0 ms` | `+2.0 ms` | Meets estimate (reconciled with v2 budget) |
| Boundary DNN (`1200 + 4300 + 500 us`) | `6.0 ms` | `10.0 ms` | `0.0 ms` | Meets inclusive limit |
| Slower DNN (`1200 + 4800 + 500 us`) | `6.5 ms` | `10.5 ms` | `-0.5 ms` | `REQ-TIME-01` predicted violation |
| Everyday under slower candidate | — | `3.0 ms` | `+2.0 ms` | Unchanged |
| MVDR under slower candidate | `1.8 ms` (DSP) | `5.0 ms` | `+5.0 ms` | Unchanged |
| Missing DNN contribution | `unknown` | `unknown` | `unknown` | Indeterminate (`violated={}`, `partial_result=True`) |
| Incompatible PCM contract (`FED-002`) | blocked | blocked | blocked | Quarantined (`FB-001`, Explorer `--strict` exits `1`) |
| Restored DNN (`4800 -> 2300 us`) | `4.0 ms` | `8.0 ms` | `+2.0 ms` | Exact recovery of baseline `federation_digest` |

### Product Variant Impact Under Slower Candidate (`6.5 ms`)

- **Affected:** `Neural` (DNN mode) and `Flex` (DNN mode; **retains unaffected `MVDR` and `Everyday` modes**).
- **Unaffected:** `Essential` (MVDR + Everyday only).
- **Evidence integrity:** A predicted timing violation flags `REQ-TIME-01` acceptance criteria for rerun without fabricating a measured failing test observation. Prior recorded verification observations remain bound solely to their original revision.
