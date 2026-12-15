# 11 — Federated Capella + SysML v2 Subsystems & Change Impact Loop

This opt-in extension demonstrates **cross-model systems engineering** across the
Hearing Aid Product Family Capella reference model (`2139d45547fb3d48033e518adc125dfed6fdb6129968757aa7db91aed7bebeca`)
and two versioned SysML v2 subsystem models:

| Subsystem ID | SysML v2 Source | Refines Capella PA Node | Bound Capella PA Ports |
|---|---|---|---|
| `subsys:audio_dsp` | `federation/subsystems/audio_dsp/audio_dsp.sysml` | `Audio DSP` (`99920ecc-fd3c-5707-b91a-d5b7877462db`) | `d93b2ca6-d3de-4762-b313-6ac32f7dfe0c` (`AudioFrame`), `e4f9f8ee-37a4-4a01-b264-0e7c1f34649a` (`CompensatedAudio`) |
| `subsys:neural_npu` | `federation/subsystems/neural_npu/neural_npu.sysml` | `Neural Accelerator (NPU)` (`bd0d6f2c-eb8c-574b-86d2-76acbda569b8`) | `ac00f6bb-1f54-4f8b-8b33-8b50c555d628` (`AudioFrame`), `28ac16de-03df-4162-8bb0-3dd743b6b1be` (`EnhancedCandidate`) |

> **Reference preservation:** The original Capella model (`hearing-aid/model/`), `config/model.toml`,
> `proposals/`, and CR-001 remain 100% untouched. Federation is mounted strictly opt-in inside
> fresh staged copies created by `run_federated_demo.py`.

## Compatible Core Revision

- Tested against `modelharness/seh` core **Milestone 2 (`SYS-11` / `SYS-12` / `SYS-13`)** (`seh >= 0.2.0`, Python 3.13, `capellambse == 0.8.1`).
- Note: SysML v2 support in SEH remains explicitly labeled **experimental** (zero-dependency recursive-descent parser & resolver; independent OMG SysML v2 and native Capella 7.1.0 validations are tracked separately as `not_run`).

## One-Command Demonstration

Run from the repository root (`seh-examples/`), supplying a brand-new output directory:

```bash
python hearing-aid/federation/scripts/run_federated_demo.py --output tmp-federated-demo
```

The runner:
1. Stages isolated copies (refusing to overwrite any existing directory).
2. Replaces Capella's `Estimate neural speech mask` (`ea5cfb1f-d08a-551c-8aec-6d778eb2a462`) `4.0 ms` estimate with the sum of three sequential SysML v2 steps (`1200 us + 2300 us + 500 us = 4.0 ms`), preserving both `0.4 ms` NPU interconnect traversals once and the remaining `4.0 ms` of the chain (`8.0 ms` total, reconciled against `hearing-aid-budget-v2.json`).
3. Applies audited narrow SysML v2 `set_attribute` proposals (verifying prior value, unit, comment preservation, and post-write reload) to inject the boundary (`6.0 ms`) and slower (`6.5 ms`) DNN timing faults, and restores back to `4.0 ms`.
4. Runs negative controls for missing DNN contribution (`unknown`) and incompatible boundary PCM item (`LegacyPcmStream` vs `AudioFrame`, triggering `FED-002` quarantine and stopping dependent calculations via `FB-001`).
5. Publishes interactive offline Explorer HTML bundles (`explorer-baseline/index.html`, `explorer-slower/index.html`) with an accessible `Federation` table view and a machine-readable `review-bundle.json`.

## Expected Quantitative Results (Synthetic Engineering Estimates)

| Case | NPU DNN Step Sum | End-to-End Chain | Margin vs. Deadline | Decision |
|---|---:|---:|---:|---|
| Baseline DNN (`1200 + 2300 + 500 us`) | `4.0 ms` | `8.0 ms` | `+2.0 ms` | Meets estimate (reconciled with v2 budget) |
| Boundary DNN (`1200 + 4300 + 500 us`) | `6.0 ms` | `10.0 ms` | `0.0 ms` | Meets inclusive limit |
| Slower DNN (`1200 + 4800 + 500 us`) | `6.5 ms` | `10.5 ms` | `-0.5 ms` | `REQ-TIME-01` predicted violation |
| Everyday under slower candidate | — | `3.0 ms` | `+2.0 ms` | Unchanged |
| MVDR under slower candidate | `1.8 ms` (DSP) | `5.0 ms` | `+5.0 ms` | Unchanged |
| Missing DNN contribution | `unknown` | `unknown` | `unknown` | Indeterminate — cannot establish compliance |
| Incompatible PCM contract (`FED-002`) | blocked | blocked | blocked | Quarantined — dependent budgets stopped (`FB-001`) |
| Restored DNN (`4800 -> 2300 us`) | `4.0 ms` | `8.0 ms` | `+2.0 ms` | Exact recovery of baseline `federation_digest` |

### Product Variant Impact Under Slower Candidate (`6.5 ms`)

- **Affected:** `Neural` (DNN mode) and `Flex` (DNN mode; **retains unaffected `MVDR` and `Everyday` modes**).
- **Unaffected:** `Essential` (MVDR + Everyday only).
- **Evidence integrity:** A predicted timing violation flags `REQ-TIME-01` acceptance criteria for rerun without fabricating a measured failing test observation. Prior recorded verification observations remain bound solely to their original revision.
