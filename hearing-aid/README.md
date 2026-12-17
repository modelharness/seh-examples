# Hearing Aid Product Family — Engineering Walkthrough

A complete, concise, zero-loose-element Arcadia / Eclipse Capella 7.1.0 reference architecture built strictly through audited [SEH](https://github.com/modelharness/seh) workflows.

---

## 1. Stakeholder Brief & Expanded Requirements (`needs/hearing-aid.json`)

> Develop a modular digital hearing aid platform supporting personal frequency-dependent hearing compensation, selectable low-power everyday bypass listening, and pluggable speech-in-noise enhancement providers — including classical spatial beamforming (**MVDR** on Audio DSP) and local neural speech masking (**DNN** on Neural Accelerator NPU) — with strict real-time frame latency (`<= 10.0 ms`), deterministic fallback on provider faults, bounded acoustic output safety limiting, and clean separation between fitting, enhancement, and hardware deployment.

**8 Stakeholder Needs → 12 Independently Verifiable Requirements (13 Criteria, 100% 4-Layer Traceable):**

| Group | Requirements | Verification Scope |
| :--- | :--- | :--- |
| **Hearing compensation** | `REQ-FIT-01` (gain curves), `REQ-FIT-02` (corrupt profile rejection & mute-without-fit) | `REQ-FIT-02`: 2 software contract criteria (`passed`); `REQ-FIT-01`: acoustic lab (`not_run`) |
| **Speech enhancement** | `REQ-VOICE-01` (everyday bypass + enhancement), `REQ-VOICE-02` (dual-mic phase & frame IDs) | `REQ-VOICE-01`: software contract (`passed`); `REQ-VOICE-02`: hardware/acoustic (`not_run`) |
| **Audio timing** | `REQ-TIME-01` (`<= 10.0 ms` enhanced, `<= 5.0 ms` bypass) | Hardware timing lab (`not_run`); modeled in Co-design (`3.0 / 5.0 / 8.0 ms`) |
| **Mode & fault recovery** | `REQ-MODE-01` (single provider & sequence alignment), `REQ-MODE-02` (deterministic fallback on fault/miss) | Software contract (`passed`) |
| **Safety** | `REQ-SAFE-01` (independent hard output ceiling & mute on fault) | Software contract (`passed`) |
| **Resources & energy** | `REQ-RES-01` (4-node DSP/NPU/SRAM/bus margins), `REQ-ENG-01` (`>= 16 h` battery runtime) | Hardware/battery lab (`not_run`); modeled in Co-design & Budgets |
| **Extensibility** | `REQ-EXT-01` (third provider with zero fitting/output edits), `REQ-EXT-02` (version & budget admission gate) | Software contract (`passed`) |

---

## 2. Structural & Behavioral Capella 7.1.0 Architecture

| Layer | Structure & Interfaces | Behavioral Views |
| :--- | :--- | :--- |
| **OA** | 3 Actors (`Talker`, `Wearer`, `Hearing Care Professional`), 4 Activities, 3 Exchanges | 7 Operational Capabilities (`CAP-01..CAP-07`) |
| **SA** | 1 System + 3 Actors, 9 Functions, 8 Exchanges | 7 System Capabilities (`CAP-01..CAP-07`) + **7-Mode Operating State Machine** (`Off`, `Initializing`, `Inhibited`, `Everyday`, `MVDR`, `Neural`, `Degraded` — 13 transitions) |
| **LA** | 5 Logical Components + 3 Actors, 12 Functions, **12/12 typed Exchanges** (7 `ExchangeItem`s) | 7 Capability Realizations + 3 native scenarios (`SC-01`, `SC-04`, `SC-06`) |
| **PA** | 6 Behavior + 3 Actors + **4 Hardware `NODE`s**, 14 Functions, **15/15 typed Exchanges**, **3 `PhysicalLink`s** | 7 Capability Realizations + 3 native scenarios (`SC-02`, `SC-03`, `SC-05`) |

- **Native Validation Evidence:** Verified with Eclipse Capella 7.1.0 Sirius-session validation — **0 errors (`no_errors`)** archived in [validation/native-validation-summary.json](validation/native-validation-summary.json).

---

## 3. Reconciled 4-Node Hardware Partitioning & Budgets

Separating **Audio DSP** from **Neural Accelerator (NPU)** distinguishes installed vs. active processing:
- **Resident resources:** Firmware, fitting tables, and quantized neural weights stored in resident memory (modeled as `resident_kib` in `decisions/hearing-aid-budget-v2.json`).
- **Active resources:** Per-mode execution compute, dynamic power, and scratch SRAM — at most one speech enhancement provider runs per frame; the NPU powers on only in `DNN` mode.
- **Shared resources:** Dual-mic Front-End ASIC, I2S (`2048 kbps`, `0.4 ms`), NPU Interconnect (`2048 kbps`, `0.4 ms`), Class-D Drive Bus (`1024 kbps`, `0.2 ms`), Audio Scheduler, and Receiver Power Stage.

**Exact Latency Reconciliation (Parametric Budget v2 == Graph-Bound Co-Design):**

| Operating Mode | Parametric Budget (`hearing-aid-budget-v2.json`) | Graph-Bound Co-Design (`hearing-aid-resources.json`) | Breakdown |
| :--- | :---: | :---: | :--- |
| **Everyday (bypass)** | **`3.0 ms`** | **`3.0 ms`** (`<= 5.0 ms`) | `0.6` mic + `0.4` I2S + `0.3` check + `1.1` gain + `0.2` Class-D + `0.2` limit + `0.2` out |
| **MVDR (Audio DSP)** | **`5.0 ms`** | **`5.0 ms`** (`<= 10.0 ms`) | Everyday + `0.2` route + `1.8` MVDR (local on Audio DSP) |
| **DNN (DSP ↔ NPU)** | **`8.0 ms`** | **`8.0 ms`** (`<= 10.0 ms`) | Everyday + `0.2` route + `0.4` NPU in + `4.0` DNN + `0.4` NPU out |

---

## 4. Product Variants, Pareto Frontier & 12-Option Trade Study (`decisions/hearing-aid-trade-v2.json`)

| Profile | Top Ranked Candidate | Notes |
| :--- | :--- | :--- |
| **Affordability** | `Essential / Base cell / Base RAM` | Lowest cost, meets all limits (`23.53 h` runtime) — **Pareto frontier** |
| **Long listening** | `Essential / Larger cell / Base RAM` | Maximizes runtime (`29.41 h`) — **Pareto frontier** |
| **Neural access** *(requires `DNN`)* | `Neural / Larger cell / Base RAM` | Larger cell resolves base-cell `14.55 h < 16 h` runtime shortfall |
| **Provider choice** | `Flex / Larger cell / Extra RAM` | Extra RAM resolves `864 > 768 KiB` dual-provider resident+scratch shortfall — **Pareto frontier** |

Phase F (`seh variant-trade`) also evaluates 4 deterministic sensitivity sweeps (`neural-dnn-duty-share` confirming the exact `50%` DNN share `16.0 h` boundary, `dnn-latency-margin`, `battery-cell-energy`, and `dnn-scratch-sram`) and plots the interactive Pareto frontier with numeric axis ticks and active `Max`/`Min` limit filters in the Explorer **Trade study** tab.

---

## 5. Engineering Change `CR-001` (30-Minute Exercise)

Run the standalone commands from the `seh-examples` repo root to step through the entire lifecycle yourself:

```powershell
# 1. Verify reference model & 100/100 Arcadia quality lint
seh inspect --project-root hearing-aid
seh lint --project-root hearing-aid --records needs/hearing-aid.json --min-score 100

# 2. Verify baseline 4-node HW/SW co-design margins (3.0 / 5.0 / 8.0 ms)
seh codesign --project-root hearing-aid --study decisions/hearing-aid-resources.json

# 3. Compare CR-001 structural proposals ephemerally (zero files modified!)
seh compare-alternatives --project-root hearing-aid --records needs/hearing-aid.json `
  --proposal alt-a=proposals/cr001-alt-a-unallocated.json `
  --proposal alt-b=proposals/cr001-alt-b-dsp-software.json `
  --proposal alt-c=proposals/cr001-alt-c-afe-assisted.json

# 4. Run the complete end-to-end walkthrough (CR-001 costed margins, 23 contract checks,
#    8/13 recorded criteria, Explorer with reference -> cr001-alt-c diff, ICD, and ReqIF 1.2)
python hearing-aid/scripts/run_demo.py
```

---

## 6. Opt-In Federated Capella + SysML v2 / KerML Subsystems (`docs/11-federated-subsystems.md`)

Mount the versioned SysML v2 / KerML Audio DSP (including `.kpar` archive parity and `AlignedAudioFrame :> AudioFrame` subtype matching) and Neural NPU subsystems into a fresh isolated copy (keeping the Capella reference model untouched) to reproduce the 6-case latency fault-injection, `FED-002` boundary-contract quarantine, variant impact, Phase F federated trade-study gating & sensitivity sweeps, and recovery loop:

```powershell
python hearing-aid/federation/scripts/run_federated_demo.py --output tmp-federated-demo
```

