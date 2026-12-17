# ModelHarness SEH Examples

Real-world, end-to-end Model-Based Systems Engineering (MBSE) reference architectures built with **[Systems Engineering Harness (SEH)](https://github.com/modelharness/seh)** for Eclipse Capella 7.1.0 / Arcadia.

> **One stakeholder need. One evolving Capella model. Multiple architecture alternatives. Quantified engineering decisions. Traceable verification evidence.**

[Live Hearing Aid Explorer Demo](https://modelharness.github.io/seh-examples/) · [SEH Core Repository](https://github.com/modelharness/seh) · [Hearing Aid Engineering Guide](hearing-aid/README.md) · [Apache-2.0](LICENSE)

---

## Featured Showcase: Hearing Aid Product Family (`hearing-aid/`)

A concise, industrial-style digital hearing aid platform demonstrating the full SEH engineering lifecycle on one shared Capella 7.1.0 model — including **behavioral modeling (Capabilities, Scenarios, Mode State Machine)**, **4-node DSP/NPU hardware partitioning**, **reconciled budgets & HW/SW co-design**, a **costed engineering change study (CR-001)**, and **formal requirement-level verification evidence**.

### Independent Engineering Indicators

| Indicator | Status | Evidence |
| :--- | :---: | :--- |
| **Architecture quality (`seh lint`)** | **100 / 100 (Grade A)** | `0` errors, `0` warnings, `0` info across all 16 Arcadia rules |
| **Native Capella 7.1.0 validation** | **0 errors (`no_errors`)** | Archived Sirius-session summary: [native-validation-summary.json](hearing-aid/validation/native-validation-summary.json) |
| **Structural 4-layer traceability** | **12 / 12 requirements (100%)** | `0` structural gaps across `OA → SA → LA → PA` |
| **Synthetic software contract checks** | **23 / 23 passed** | [hearing_contract.py](hearing-aid/hearing_contract.py) (fitting integrity, fallback, safety clamping, admission gates) |
| **Requirement verification coverage** | **8 / 13 criteria passed · 5 / 13 `not_run`** | 8 software criteria formally bound via `seh record-test`; 5 acoustic/hardware/battery lab criteria honestly kept `not_run` |

### Native Capella 7.1.0 Diagram Previews

**Logical Architecture Blank (`[LAB] Hearing Aid Logical Architecture`)**

![Hearing Aid Logical Architecture Blank](docs/assets/hearing-aid-lab.svg)

**Physical Architecture Blank (`[PAB] Hearing Aid Physical Architecture`)**

![Hearing Aid Physical Architecture Blank](docs/assets/hearing-aid-pab.svg)

*All 6 editable native diagrams (vector previews): [OAB](docs/assets/hearing-aid-oab.svg) · [SAB](docs/assets/hearing-aid-sab.svg) · [LDFB](docs/assets/hearing-aid-ldfb.svg) · [LAB](docs/assets/hearing-aid-lab.svg) · [PDFB](docs/assets/hearing-aid-pdfb.svg) · [PAB](docs/assets/hearing-aid-pab.svg)*

---

## Flagship Storyline: Engineering Change `CR-001` (Adaptive Feedback Cancellation)

> **CR-001:** Add adaptive acoustic feedback cancellation while maintaining `<= 10.0 ms` real-time audio latency, hardware node capacities, and `100/100` Arcadia quality.

| Alternative | Architecture Approach | Quality Lint | HW/SW Co-Design | DNN Latency (`<= 10 ms`) | Engineering Verdict |
| :--- | :--- | :---: | :---: | :---: | :--- |
| **Alt A** (`cr001-alt-a-unallocated.json`) | Unallocated LA function draft | `84 / 100` (`ARC-001/004/005`) | — | — | **Rejected** (structural gaps) |
| **Alt B** (`cr001-alt-b-dsp-software.json`) | Pure-software LMS filter on **Audio DSP** (`+28 MMAC/s`, `+2.5 ms`) | **`100 / 100` (A)** | **FAIL (`CD-001`, `CD-003`)** | **`10.5 ms` (MISSED)** | **Rejected** — structurally valid, fails engineering margins! |
| **Alt C** (`cr001-alt-c-afe-assisted.json`) | Hardware-assisted FIR filter in **Acoustic Front-End ASIC** (`+6 MMAC/s`, `+0.5 ms`) | **`100 / 100` (A)** | **PASS (`0` errors)** | **`8.5 ms` (`1.5 ms` slack)** | **Candidate selected** (`reference → cr001-alt-c` diff in Explorer) |

---

## 5-Minute Guided Tour

Requires **Python 3.13**. No Eclipse Capella installation is needed to run the entire walkthrough and explore every view (`requirements.txt` installs the pinned, tested `modelharness/seh@c5af680` core release along with `pytest` and `ruff`).

**Windows PowerShell**
```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe hearing-aid/scripts/run_demo.py
```

**Linux / macOS**
```bash
python3.13 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python hearing-aid/scripts/run_demo.py
```

Open the printed `index.html` (or visit **[https://modelharness.github.io/seh-examples/](https://modelharness.github.io/seh-examples/)**) and walk through:
1. **Capabilities, Scenarios & State machines:** Inspect 7 Capabilities across OA/SA/LA/PA, 6 native functional scenarios (`SC-01..SC-06`), and the 7-mode operating & fault-recovery state machine.
2. **Diff:** Inspect `reference → cr001-alt-c` (`+2` added functions, `+4` added relations, `0` removed).
3. **Co-design:** Inspect the 4-node hardware architecture (`Front-End ASIC`, `Audio DSP`, `Neural Accelerator NPU`, `Receiver Power Stage`), 3 buses (`I2S`, `NPU Interconnect`, `Class-D`), and real-time latency chains.
4. **Variants, Budgets & Trade study:** Compare `Essential`, `Neural`, and `Flex` across 12 battery/SRAM combinations, drag stakeholder weight sliders, inspect the **Pareto frontier** (3 non-dominated designs), and explore 4 deterministic sensitivity sweeps (`seh variant-trade`).
5. **Verification:** See 8/13 software criteria formally verified (`passed`) alongside 5/13 acoustic/hardware lab criteria explicitly remaining `not_run`.

---

## Federated Capella + SysML v2 & Phase F Showcase

Run the opt-in cross-model demonstration that mounts versioned **SysML v2 / KerML** Audio DSP (`.kerml` + `.sysml` + `.kpar`) and Neural NPU subsystems onto the Capella physical nodes, injects timing and PCM boundary faults through audited `run-workflow` runs, and evaluates the Phase F Pareto frontier and 4 deterministic sensitivity sweeps across all 3 states (`baseline`, `slower-6p5ms`, `incompatible-pcm`):

```powershell
.\.venv\Scripts\python.exe hearing-aid/federation/scripts/run_federated_demo.py --output tmp-federated-demo
```

See [hearing-aid/README.md](hearing-aid/README.md) for the full 30-minute engineering walkthrough and [hearing-aid/docs/11-federated-subsystems.md](hearing-aid/docs/11-federated-subsystems.md) for the federated SysML v2 / KerML & Phase F details.
