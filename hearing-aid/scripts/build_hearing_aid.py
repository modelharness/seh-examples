"""Reproducibly build the Hearing Aid Product Family Capella 7.1.0 reference project.

Builds a concise, complete, zero-loose-element, 100% 4-layer traceable Arcadia
model from the manifest-verified blank Capella 7.1.0 seed:
  - 8 Stakeholder Needs -> 12 Independently Verifiable Requirements (14 Criteria)
  - OA (3 actors, 4 activities, 3 exchanges, 7 Operational Capabilities)
  - SA (1 system + 3 actors, 9 functions, 8 exchanges, 7 Capabilities,
        6 Native Functional Scenarios, 7-Mode Operating State Machine)
  - LA (5 components + 3 actors, 12 functions, 12 typed exchanges, 7 ExchangeItems,
        7 Capability Realizations)
  - PA (6 BEHAVIOR + 3 actors + 4 Hardware NODEs: Front-End ASIC, Audio DSP,
        Neural Accelerator NPU, Receiver Power Stage + 3 PhysicalLinks:
        I2S Audio Bus, NPU Interconnect, Class-D Drive Bus + 6 PartDeploymentLinks
        + 14 functions + 15 typed exchanges)
  - 3 Product Family Variants (Essential, Neural, Flex)
  - Reconciled Parametric v2 Budgets & 12-Option Trade Study (3.0 / 5.0 / 8.0 ms)
  - Reconciled Graph-Bound HW/SW Co-Design Study (exact 3.0 / 5.0 / 8.0 ms match!)
  - CR-001 (Adaptive Feedback Cancellation): 3 Competing Proposals with Real Cost
    (Unallocated Draft vs. DSP Software Overload vs. AFE Hardware-Assisted)
"""
from __future__ import annotations

import argparse
import json
import shutil
import tempfile
from pathlib import Path
from typing import Any
from uuid import UUID, uuid5

import capellambse
from seh import (
    architecture,
    budgets,
    changes,
    codesign,
    evidence,
    icd,
    inspection,
    lifecycle,
    linter,
    seed,
    trades,
    variants,
    viewpoints,
)

REPO = Path(__file__).resolve().parents[2]
PROJECT_ROOT = REPO / "hearing-aid"
MODEL_NAME = "Hearing Aid Product Family"
NS = UUID("7b4f1b4c-6b2e-4f1a-8c3d-9e1a2b3c4d5e")


def _uid(tag: str) -> str:
    return str(uuid5(NS, tag))


BRIEF = (
    "Develop a modular digital hearing aid platform supporting personal frequency-dependent "
    "hearing compensation, selectable low-power everyday bypass listening, and pluggable "
    "speech-in-noise enhancement providers — including classical spatial beamforming (MVDR on DSP) "
    "and local neural speech masking (DNN on NPU) — with strict real-time frame latency (<= 10 ms), "
    "deterministic fallback on provider faults, bounded acoustic output safety limiting, and clean "
    "separation between fitting, enhancement, and hardware deployment."
)

ROOTS: dict[str, tuple[str, str]] = {
    "OA": ("d49881fb-9cae-49aa-b6d4-aab32f0e6fb9", "034cb99b-c9ff-4505-99dd-4258bf624bf5"),
    "SA": ("1a77f170-1590-40c5-8b88-2bae9f746c59", "2f8bb4bf-efca-4a4d-9042-1bc141db3a6e"),
    "LA": ("98b79e49-c14f-4d87-ae36-08eaf0be94b1", "b5155544-78df-4021-a818-d1ec6415e199"),
    "PA": ("105d39ce-f788-42bf-a90e-1c383b18a679", "c48128ae-4e63-41fb-87bc-bfe5aa1016c2"),
}
SYSTEM: dict[str, str] = {
    "SA": "df51bf41-b0f7-4c14-9b0a-0065e09438d6",
    "LA": "324a21e8-c454-4683-a878-b2fd94252a90",
    "PA": "2c36d74a-adeb-45bb-b93e-204c61b63174",
}

# 8 Stakeholder Needs -> 12 Independently Verifiable Requirements
STAKEHOLDER_NEEDS: list[tuple[str, str]] = [
    ("NEED-FIT", "The wearer needs personal hearing compensation matched to their audiogram."),
    ("NEED-VOICE", "The wearer wants to follow conversations in competing background noise."),
    ("NEED-TIME", "Aided audio must remain synchronized with visual lip movement and natural voice perception."),
    ("NEED-MODE", "The platform must support interchangeable classical (MVDR) and local neural (DNN) speech enhancement."),
    ("NEED-SAFE", "The device must protect the wearer's hearing and maintain operation during software or configuration faults."),
    ("NEED-RES", "All processing must fit within miniature behind-the-ear DSP, NPU, SRAM, and bus envelopes."),
    ("NEED-ENG", "Battery runtime must sustain a full waking day under realistic listening mixes."),
    ("NEED-EXT", "Engineering teams must add new enhancement providers without redesigning fitting or output limiting."),
]

# (req_id, need_id, statement, [criteria...])
REQUIREMENTS: list[tuple[str, str, str, list[str]]] = [
    (
        "REQ-FIT-01",
        "NEED-FIT",
        "The platform shall apply validated multiband hearing compensation gain to every audio frame across all active modes.",
        ["Acoustic lab test: sweep input levels and frequency bands against target gain curves across Everyday, MVDR, and DNN modes."],
    ),
    (
        "REQ-FIT-02",
        "NEED-FIT",
        "The platform shall reject corrupt fitting profiles, retain the previous valid profile atomically, and inhibit output when no valid profile is installed.",
        [
            "Software contract test: inject corrupt fitting checksums and verify atomic retention of the prior valid profile.",
            "Software contract test: boot without a valid fitting profile and verify output remains inhibited.",
        ],
    ),
    (
        "REQ-VOICE-01",
        "NEED-VOICE",
        "The platform shall provide selectable speech-in-noise enhancement while preserving a low-power everyday bypass mode.",
        ["Software contract test: replay everyday mode frames and confirm enhancement bypass with personal compensation active."],
    ),
    (
        "REQ-VOICE-02",
        "NEED-VOICE",
        "The platform shall isolate acoustic capture from downstream processing while preserving dual-microphone phase and frame sequence IDs.",
        ["Hardware/acoustic test: verify dual-microphone channel alignment and sequence tagging across sample blocks."],
    ),
    (
        "REQ-TIME-01",
        "NEED-TIME",
        "The platform shall bound end-to-end audio frame latency to <= 10.0 ms in enhancement modes and <= 5.0 ms in everyday bypass (illustrative targets).",
        ["Hardware timing test: measure mic-to-receiver latency across Everyday (<= 5.0 ms), MVDR (<= 10.0 ms), and DNN (<= 10.0 ms)."],
    ),
    (
        "REQ-MODE-01",
        "NEED-MODE",
        "The platform shall admit at most one active speech enhancement provider per audio frame and align its output with the input frame sequence ID.",
        ["Software contract test: exercise MVDR and DNN modes independently and verify sequence ID alignment and safe mode transitions."],
    ),
    (
        "REQ-MODE-02",
        "NEED-MODE",
        "The platform shall fall back deterministically to the matching reference audio frame when an active provider misses its deadline, throws an exception, or emits invalid samples.",
        ["Software contract test: inject late, missing, stale, out-of-order, exception-raising, and non-finite provider frames; confirm reference fallback reaches compensation once."],
    ),
    (
        "REQ-SAFE-01",
        "NEED-SAFE",
        "The platform shall enforce configured acoustic output ceilings independently of optional speech enhancement providers.",
        ["Software contract test: inject excessive/invalid compensation output and verify hard output clamping and mute-on-fault."],
    ),
    (
        "REQ-RES-01",
        "NEED-RES",
        "The platform shall keep deployed compute, SRAM, power, and interconnect bandwidth within hardware node capacities and engineering reserve margins (illustrative targets).",
        ["Co-design / hardware profiling test: verify DSP, NPU, AFE, Receiver, and bus margins remain within declared capacities."],
    ),
    (
        "REQ-ENG-01",
        "NEED-ENG",
        "The platform shall achieve >= 16 hours estimated battery runtime under standardized listening mixes (illustrative target).",
        ["Battery characterization test: measure average power across Everyday/MVDR/DNN listening profiles against >= 16 h target."],
    ),
    (
        "REQ-EXT-01",
        "NEED-EXT",
        "The platform shall accept a compatible new enhancement provider through one versioned interface without modifying fitting, compensation, or output stages.",
        ["Software contract test: register a third enhancement provider without editing fitting/output modules and pass the mode test suite."],
    ),
    (
        "REQ-EXT-02",
        "NEED-EXT",
        "The platform shall reject enhancement providers declaring incompatible interface versions or resource demands exceeding admitted platform budgets.",
        ["Software contract test: attempt to register incompatible version and over-budget providers and confirm admission rejection with clean rollback."],
    ),
]

ALL_REQ_IDS = [r[0] for r in REQUIREMENTS]

# Scope helper mapping concise domain tags -> exact requirement IDs
TAG_REQS: dict[str, list[str]] = {
    "FIT": ["REQ-FIT-01", "REQ-FIT-02"],
    "SAFE": ["REQ-SAFE-01"],
    "VOICE": ["REQ-VOICE-01", "REQ-VOICE-02"],
    "TIME": ["REQ-TIME-01"],
    "MODE": ["REQ-MODE-01", "REQ-MODE-02"],
    "RES": ["REQ-RES-01"],
    "ENG": ["REQ-ENG-01"],
    "EXT": ["REQ-EXT-01", "REQ-EXT-02"],
}


def expand_scope(tags: str) -> list[str]:
    out: list[str] = []
    for t in tags.split():
        for rid in TAG_REQS[t]:
            if rid not in out:
                out.append(rid)
    return out


# (key, owner_key, name, predecessor_key, scope_tags, description)
OA_FUNCS = [
    ("talk", "speaker", "Speak in competing noise", None, "VOICE TIME", "Produce target speech alongside ambient noise."),
    ("fit", "fitter", "Agree listening profile", None, "FIT", "Assess hearing loss and configure personal fitting targets."),
    ("choose", "wearer", "Select listening support", None, "MODE EXT ENG", "Choose everyday listening or conversation enhancement."),
    ("hear", "wearer", "Follow conversation", None, "FIT SAFE VOICE TIME MODE RES ENG EXT", "Perceive aided speech using the agreed listening support."),
]
SA_FUNCS = [
    ("talk", "speaker", "Emit acoustic scene", "talk", "VOICE TIME", "External talker and background noise field."),
    ("fit", "fitter", "Supply fitting profile", "fit", "FIT", "External audiologist fitting tool supplying calibration."),
    ("choose", "wearer", "Request listening mode", "choose", "MODE EXT ENG", "Wearer control selecting everyday or focus mode."),
    ("hear", "wearer", "Perceive aided sound", "hear", "FIT SAFE VOICE TIME", "Wearer perceives bounded, compensated audio."),
    ("capture", "system", "Acquire acoustic scene", "hear", "VOICE TIME RES", "Sample dual microphones preserving spatial cues."),
    ("select", "system", "Manage listening features", "choose", "MODE EXT RES ENG", "Check provider compatibility and resource envelopes."),
    ("enhance", "system", "Enhance speech in noise", "hear", "VOICE TIME MODE RES ENG EXT", "Provide enhanced or everyday reference speech."),
    ("gain", "system", "Compensate hearing loss", "hear", "FIT TIME RES", "Validate fitting profile and apply multiband gain."),
    ("out", "system", "Deliver bounded sound", "hear", "FIT SAFE TIME ENG", "Enforce acoustic safety limits before transduction."),
]
LA_FUNCS = SA_FUNCS[:4] + [
    ("capture", "input", "Align microphone channels", "capture", "VOICE TIME RES", "Synchronize paired mic channels and keep bypass reference."),
    ("select", "policy", "Resolve mode and budget", "select", "MODE EXT RES ENG", "Check interface version, availability, and platform budget."),
    ("route", "policy", "Dispatch audio frame", "enhance", "MODE EXT TIME RES", "Send aligned frame to one eligible provider or bypass."),
    ("engine", "enhancer", "Enhance target speech", "enhance", "VOICE TIME MODE RES ENG EXT", "Process aligned audio frame and return candidate speech."),
    ("check", "policy", "Select valid frame or bypass", "enhance", "VOICE TIME MODE SAFE", "Validate sequence, deadline, and finiteness; fall back to reference."),
    ("profile", "fitting", "Validate fitting profile", "gain", "FIT SAFE", "Verify checksum and retain last known-good fitting profile."),
    ("gain", "fitting", "Apply multiband gain", "gain", "FIT TIME RES", "Apply personal frequency-dependent compression curves."),
    ("out", "output", "Limit and render sound", "out", "FIT SAFE TIME ENG", "Enforce output power ceiling independently of enhancement."),
]
PA_FUNCS = [(k, o, n, k, r, d) for k, o, n, _, r, d in SA_FUNCS[:4]] + [
    ("capture", "input", "Sample paired microphones", "capture", "VOICE TIME RES", "Digitize dual-mic audio and tag frame sequence ID."),
    ("select", "policy", "Check provider manifest", "select", "MODE EXT RES ENG", "Admit only version-compatible providers within DSP/NPU budgets."),
    ("route", "policy", "Route audio blocks", "route", "MODE EXT TIME RES", "Activate at most one enhancement provider per frame."),
    ("mvdr", "dsp", "Beamform with MVDR", "engine", "VOICE TIME MODE RES ENG EXT", "Apply spatial covariance MVDR beamforming on Audio DSP."),
    ("dnn", "neural", "Estimate neural speech mask", "engine", "VOICE TIME MODE RES ENG EXT", "Run quantized neural mask inference on Neural Accelerator (NPU)."),
    ("check", "policy", "Validate frame or fallback", "check", "VOICE TIME MODE SAFE", "Check deadline, length, and finiteness; select bypass on fault."),
    ("profile", "fitting", "Load fit coefficients", "profile", "FIT SAFE", "Atomically swap validated filter-bank coefficients."),
    ("gain", "fitting", "Run multiband compression", "gain", "FIT TIME RES", "Execute personal dynamic-range compression in all modes."),
    ("limit", "output", "Limit receiver drive", "out", "FIT SAFE TIME", "Clamp peak drive level and mute if unconfigured."),
    ("out", "output", "Drive ear receiver", "out", "FIT SAFE TIME ENG", "Convert bounded digital drive into acoustic output."),
]

ACTORS = {"speaker": "Talker", "wearer": "Wearer", "fitter": "Hearing Care Professional"}
LA_COMPS = {
    "input": "Acoustic Front End",
    "policy": "Feature Manager",
    "enhancer": "Speech Enhancement Service",
    "fitting": "Personal Compensation",
    "output": "Output Stage",
}
PA_BEHAVIORS = {
    "input": "Dual-Mic ADC",
    "policy": "Audio Scheduler",
    "dsp": "Spatial DSP (MVDR)",
    "neural": "Neural Inference Runtime (DNN)",
    "fitting": "Fitting DSP",
    "output": "Receiver Subsystem",
}
# Refined 4-Node Hardware Architecture (DSP separated from NPU!)
PA_NODES = {
    "afe": ("Acoustic Front-End ASIC", "Ultra-low-power dual-microphone ADC, clock sync, and optional hardware pre-filtering ASIC."),
    "dsp": ("Audio DSP", "Real-time fixed/floating-point audio DSP hosting scheduler, MVDR beamformer, and fitting compression."),
    "npu": ("Neural Accelerator (NPU)", "Dedicated quantized neural inference accelerator powered on only in DNN mode."),
    "drv": ("Receiver Power Stage", "Bounded Class-D receiver driver and ear transducer hardware."),
}
PA_DEPLOYMENTS = {
    "input": "afe",
    "policy": "dsp",
    "dsp": "dsp",
    "neural": "npu",
    "fitting": "dsp",
    "output": "drv",
}

EXCHANGE_ITEMS = [
    ("ei_scene", "AcousticWavefront", "FLOW", "External acoustic speech and ambient noise signal.", 0.0),
    ("ei_audio", "AudioFrame", "FLOW", "Synchronized dual-channel PCM audio frame with sequence ID.", 512.0),
    ("ei_fit", "FitCoefficients", "SHARED_DATA", "Validated multiband gain, compression, and safety ceiling parameters.", 16.0),
    ("ei_mode", "ModePolicy", "EVENT", "Wearer mode selection and admitted enhancement strategy.", 4.0),
    ("ei_cand", "EnhancedCandidate", "FLOW", "Speech-enhanced audio frame candidate with validity status.", 512.0),
    ("ei_comp", "CompensatedAudio", "FLOW", "Personally compensated audio frame ready for receiver limiting.", 512.0),
    ("ei_drive", "ReceiverDrive", "FLOW", "Safety-bounded transducer drive waveform.", 512.0),
]

FLOW_EXCHANGE_ITEM: dict[str, str] = {
    "scene": "ei_scene",
    "sound": "ei_scene",
    "fit": "ei_fit",
    "coeff": "ei_fit",
    "mode": "ei_mode",
    "policy": "ei_mode",
    "audio": "ei_audio",
    "ref": "ei_audio",
    "inengine": "ei_audio",
    "inmvdr": "ei_audio",
    "indnn": "ei_audio",
    "resengine": "ei_cand",
    "resmvdr": "ei_cand",
    "resdnn": "ei_cand",
    "selected": "ei_cand",
    "aided": "ei_comp",
    "drive": "ei_drive",
}

# 7 Capabilities across OA -> SA -> LA -> PA
CAPABILITY_DEFS: list[tuple[str, str, list[str]]] = [
    ("CAP-01", "Hear everyday environmental sounds", ["capture", "gain", "out"]),
    ("CAP-02", "Understand speech in background noise", ["capture", "enhance", "gain", "out"]),
    ("CAP-03", "Personalize hearing compensation", ["fit", "gain", "out"]),
    ("CAP-04", "Change listening programs", ["choose", "select", "enhance"]),
    ("CAP-05", "Maintain operation during processing failures", ["capture", "enhance", "gain", "out"]),
    ("CAP-06", "Manage available battery energy", ["select", "enhance", "out"]),
    ("CAP-07", "Install and maintain compatible features", ["choose", "select", "enhance"]),
]

# 6 Native Capella Functional Scenarios on SA/LA/PA (referencing real FunctionalExchange keys!)
SCENARIO_DEFS: list[tuple[str, str, str, str, list[tuple[str, str]]]] = [
    (
        "SC-01",
        "CAP-03",
        "LA",
        "SC-01 Start-up and initialization",
        [
            ("efit", "Load initial personal fitting profile"),
            ("ecoeff", "Validate checksum and stage filter coefficients"),
            ("emode", "Query initial wearer listening mode"),
            ("epolicy", "Admit compatible provider within budget"),
        ],
    ),
    (
        "SC-02",
        "CAP-01",
        "PA",
        "SC-02 Everyday listening (bypass path)",
        [
            ("escene", "Capture quiet acoustic scene"),
            ("eref", "Forward synchronized reference audio frame"),
            ("eselected", "Select reference frame directly (bypass enhancement)"),
            ("eaided", "Apply personal multiband compression"),
            ("edrive", "Enforce output ceiling before receiver drive"),
            ("esound", "Deliver bounded everyday sound to wearer"),
        ],
    ),
    (
        "SC-03",
        "CAP-02",
        "PA",
        "SC-03 Conversation in noisy restaurant (MVDR & DNN)",
        [
            ("escene", "Capture speech in competing noise"),
            ("eaudio", "Stream aligned dual-mic frame over I2S"),
            ("einmvdr", "Dispatch frame to MVDR spatial beamformer"),
            ("eresmvdr", "Return MVDR enhanced speech candidate"),
            ("eindnn", "Alternative: dispatch frame to NPU neural mask"),
            ("eresdnn", "Alternative: return DNN enhanced speech candidate"),
            ("eselected", "Select validated enhanced frame"),
            ("eaided", "Apply personal hearing compensation"),
            ("edrive", "Clamp peak drive level"),
            ("esound", "Deliver intelligible speech to wearer"),
        ],
    ),
    (
        "SC-04",
        "CAP-04",
        "LA",
        "SC-04 Listening program transition",
        [
            ("emode", "Wearer requests focus enhancement mode"),
            ("epolicy", "Feature manager validates provider version & budget"),
            ("eaudio", "Stream aligned audio into dispatcher"),
            ("einengine", "Activate selected enhancement provider on frame boundary"),
            ("eresengine", "Return enhanced frame with matching sequence ID"),
            ("eselected", "Switch seamlessly to enhanced audio stream"),
        ],
    ),
    (
        "SC-05",
        "CAP-05",
        "PA",
        "SC-05 Neural processing deadline exceeded (fallback)",
        [
            ("eaudio", "Stream dual-mic frame to scheduler"),
            ("eref", "Retain matching reference frame in bypass buffer"),
            ("eindnn", "Dispatch frame to NPU neural runtime"),
            ("eresdnn", "NPU candidate arrives past 10 ms deadline (rejected)"),
            ("eselected", "Selector falls back deterministically to reference frame"),
            ("eaided", "Apply personal hearing compensation without glitch"),
        ],
    ),
    (
        "SC-06",
        "CAP-03",
        "LA",
        "SC-06 Invalid fitting profile (atomic retention)",
        [
            ("efit", "Receive corrupted fitting profile from fitting tool"),
            ("ecoeff", "Reject corrupt checksum; retain prior valid coefficients"),
            ("eaided", "Continue safe personal compensation with known-good profile"),
        ],
    ),
]


def flows(layer: str) -> list[tuple[str, str, str, str, str | None, str]]:
    if layer == "OA":
        return [
            ("scene", "talk", "hear", "Speech in noise", None, "VOICE TIME"),
            ("fit", "fit", "hear", "Personal preferences", None, "FIT"),
            ("mode", "choose", "hear", "Listening intent", None, "MODE EXT ENG"),
        ]
    is_sa = layer == "SA"
    result: list[tuple[str, str, str, str, str | None, str]] = [
        ("scene", "talk", "capture", "Acoustic scene", "scene", "VOICE TIME"),
        ("fit", "fit", "gain" if is_sa else "profile", "Fitting profile", "fit", "FIT"),
        ("mode", "choose", "select", "Mode request", "mode", "MODE EXT ENG"),
        ("audio", "capture", "enhance" if is_sa else "route", "Aligned audio", "audio", "VOICE TIME RES"),
        ("policy", "select", "enhance" if is_sa else "route", "Active strategy", "policy", "MODE EXT RES"),
        ("selected", "enhance" if is_sa else "check", "gain", "Selected audio", "selected", "VOICE MODE TIME SAFE"),
        ("aided", "gain", "limit" if layer == "PA" else "out", "Compensated audio", "aided", "FIT SAFE TIME"),
        ("sound", "out", "hear", "Aided sound", "sound", "FIT SAFE VOICE TIME"),
    ]
    if is_sa:
        return [(k, a, b, n, p if k in ("scene", "fit", "mode") else None, r) for k, a, b, n, p, r in result]
    result += [
        ("coeff", "profile", "gain", "Validated fit", "coeff", "FIT SAFE"),
        ("ref", "capture", "check", "Reference frame", "ref", "MODE SAFE TIME"),
    ]
    for k in (["engine"] if layer == "LA" else ["mvdr", "dnn"]):
        result += [
            ("in" + k, "route", k, "Frame and context", "inengine", "MODE EXT RES TIME"),
            ("res" + k, k, "check", "Candidate and status", "resengine", "VOICE MODE EXT RES TIME"),
        ]
    if layer == "LA":
        return [(k, a, b, n, p if k not in ("coeff", "ref", "inengine", "resengine") else None, r) for k, a, b, n, p, r in result]
    return result + [("drive", "limit", "out", "Bounded drive", None, "FIT SAFE TIME")]


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _la_data_pkg_uuid(ctx: dict[str, Any]) -> str:
    nodes = ctx["nodes"]
    parents = {e["target"]: e["source"] for e in ctx["edges"] if e["relation"] == "contains"}
    for uid, node in sorted(nodes.items()):
        if node["type"].endswith(":DataPkg"):
            cur = parents.get(uid)
            while cur:
                if nodes.get(cur, {}).get("type", "").endswith(":LogicalArchitecture"):
                    return uid
                cur = parents.get(cur)
    raise RuntimeError("Could not locate LogicalArchitecture DataPkg")


def _populate_behavior_views(model: capellambse.MelodyModel, ids: dict[str, dict[str, str]]) -> dict[str, int]:
    """Add native Capella Capabilities (OA/SA/LA/PA), 6 Scenarios, and a 7-Mode State Machine."""
    # 1. Capabilities across OA -> SA -> LA -> PA
    sa_caps: dict[str, Any] = {}
    la_caps: dict[str, Any] = {}
    pa_caps: dict[str, Any] = {}
    for cid, title, sa_fn_keys in CAPABILITY_DEFS:
        oc = model.oa.capability_pkg.capabilities.create(name=f"{cid} {title}", uuid=_uid(f"oa:cap:{cid}"))
        sc = model.sa.capability_pkg.capabilities.create(name=f"{cid} {title}", uuid=_uid(f"sa:cap:{cid}"))
        sc.capability_realizations.create(source=sc, target=oc, uuid=_uid(f"sa:capreal:{cid}"))
        for fk in sa_fn_keys:
            sc.involved_functions.append(model.by_uuid(ids["SA"]["f" + fk]))
        sa_caps[cid] = sc

        lc = model.la.capability_pkg.capabilities.create(name=f"{cid} {title}", uuid=_uid(f"la:cap:{cid}"))
        lc.capability_realizations.create(source=lc, target=sc, uuid=_uid(f"la:capreal:{cid}"))
        la_caps[cid] = lc

        pc = model.pa.capability_pkg.capabilities.create(name=f"{cid} {title}", uuid=_uid(f"pa:cap:{cid}"))
        pc.capability_realizations.create(source=pc, target=lc, uuid=_uid(f"pa:capreal:{cid}"))
        pa_caps[cid] = pc

    # 2. Six Native Functional Scenarios (with InstanceRoles, Events, MessageEnds, SequenceMessages)
    for sc_id, cap_id, layer, sc_name, steps in SCENARIO_DEFS:
        owner_cap = la_caps[cap_id] if layer == "LA" else pa_caps[cap_id] if layer == "PA" else sa_caps[cap_id]
        scen = owner_cap.scenarios.create(name=sc_name, kind="FUNCTIONAL", uuid=_uid(f"scen:{sc_id}"))
        roles: dict[str, Any] = {}
        for idx, (ex_key, msg_label) in enumerate(steps, start=1):
            ex = model.by_uuid(ids[layer][ex_key])
            src_fn = ex.source.parent
            dst_fn = ex.target.parent
            for fn in (src_fn, dst_fn):
                if fn.uuid not in roles:
                    roles[fn.uuid] = scen.instance_roles.create(
                        name=fn.name,
                        represented_instance=fn,
                        uuid=_uid(f"scen:{sc_id}:role:{fn.uuid}"),
                    )
            ev_s = scen.events.create(
                "EventSentOperation",
                name=f"{sc_id}_send_{idx}",
                operation=ex,
                uuid=_uid(f"scen:{sc_id}:evs:{idx}"),
            )
            ev_r = scen.events.create(
                "EventReceiptOperation",
                name=f"{sc_id}_recv_{idx}",
                operation=ex,
                uuid=_uid(f"scen:{sc_id}:evr:{idx}"),
            )
            fr_s = scen.fragments.create(
                "MessageEnd",
                name=f"{sc_id}_sendEnd_{idx}",
                event=ev_s,
                covered_instance_roles=[roles[src_fn.uuid]],
                uuid=_uid(f"scen:{sc_id}:frs:{idx}"),
            )
            fr_r = scen.fragments.create(
                "MessageEnd",
                name=f"{sc_id}_recvEnd_{idx}",
                event=ev_r,
                covered_instance_roles=[roles[dst_fn.uuid]],
                uuid=_uid(f"scen:{sc_id}:frr:{idx}"),
            )
            scen.messages.create(
                name=f"{ex.name} ({msg_label})",
                sending_end=fr_s,
                receiving_end=fr_r,
                uuid=_uid(f"scen:{sc_id}:msg:{idx}"),
            )

    # 3. 7-Mode Operating & Fault-Recovery State Machine on SA System
    sm = model.sa.root_component.state_machines[0]
    sm.name = "Hearing Aid Operating Modes"
    reg = sm.regions[0]
    init = reg.states.create("InitialPseudoState", name="Initial", uuid=_uid("sm:init"))
    mode_names = [
        ("off", "Off"),
        ("init", "Initializing"),
        ("inhibited", "Inhibited"),
        ("everyday", "Everyday"),
        ("mvdr", "MVDR"),
        ("neural", "Neural"),
        ("degraded", "Degraded"),
    ]
    modes = {k: reg.states.create("Mode", name=label, uuid=_uid(f"sm:mode:{k}")) for k, label in mode_names}
    transitions = [
        ("boot", init, modes["off"], "Initial state"),
        ("power_on", modes["off"], modes["init"], "Power on"),
        ("cfg_ok", modes["init"], modes["everyday"], "Configuration & fitting valid"),
        ("no_fit", modes["init"], modes["inhibited"], "No valid fitting profile [output muted]"),
        ("fit_installed", modes["inhibited"], modes["init"], "Valid fitting profile installed"),
        ("to_mvdr", modes["everyday"], modes["mvdr"], "Select spatial mode [Essential/Flex]"),
        ("to_neural", modes["everyday"], modes["neural"], "Select neural mode [Neural/Flex]"),
        ("mvdr_off", modes["mvdr"], modes["everyday"], "Disable spatial enhancement"),
        ("neural_off", modes["neural"], modes["everyday"], "Disable neural enhancement"),
        ("mvdr_fault", modes["mvdr"], modes["degraded"], "MVDR deadline/fault [fallback to reference]"),
        ("neural_fault", modes["neural"], modes["degraded"], "Neural deadline/fault [fallback to reference]"),
        ("recover", modes["degraded"], modes["everyday"], "Restore validated reference path"),
        ("power_off", modes["everyday"], modes["off"], "Power off"),
    ]
    for tkey, src, dst, label in transitions:
        reg.transitions.create(name=label, source=src, target=dst, uuid=_uid(f"sm:tr:{tkey}"))

    return {"capabilities": len(CAPABILITY_DEFS) * 4, "scenarios": len(SCENARIO_DEFS), "modes": len(modes), "transitions": len(transitions)}


def _build_v2_budgets_and_trades(family_spec: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Build reconciled schema_version: 2 parametric budget & 12-option trade studies.

    Mode latencies (Everyday 3.0 ms, MVDR 5.0 ms, DNN 8.0 ms) match the graph-bound
    HW/SW co-design latency chains in decisions/hearing-aid-resources.json exactly.
    """
    fam_digest = evidence.digest(family_spec)
    model_def = {
        "name": "hearing_aid_parametric_v2",
        "weight_field": "share_pct",
        "weight_total": 100,
        "product_fields": {
            "usable_mwh": {"label": "Usable energy", "unit": "mWh", "positive": True},
            "resident_kib": {"label": "Resident RAM", "unit": "KiB", "positive": False},
        },
        "mode_fields": {
            "share_pct": {"label": "Daily share", "unit": "%", "positive": False, "required": True},
            "compute_mmac_s": {"label": "Active compute", "unit": "MMAC/s", "positive": False, "required": False},
            "scratch_kib": {"label": "Scratch RAM", "unit": "KiB", "positive": False, "required": False},
            "latency_ms": {"label": "Frame latency", "unit": "ms", "positive": False, "required": False},
            "power_mw": {"label": "Mode power", "unit": "mW", "positive": True, "required": False},
        },
        "metrics": {
            "compute_mmac_s": {
                "label": "Peak active compute",
                "unit": "MMAC/s",
                "direction": "min",
                "positive_limit": True,
                "formula": {"kind": "mode_max", "mode_field": "compute_mmac_s"},
            },
            "ram_kib": {
                "label": "Peak RAM (resident+scratch)",
                "unit": "KiB",
                "direction": "min",
                "positive_limit": True,
                "formula": {"kind": "product_plus_mode_max", "product_field": "resident_kib", "mode_field": "scratch_kib"},
            },
            "latency_ms": {
                "label": "Peak frame latency",
                "unit": "ms",
                "direction": "min",
                "positive_limit": True,
                "formula": {"kind": "mode_max", "mode_field": "latency_ms"},
            },
            "power_mw": {
                "label": "Peak mode power",
                "unit": "mW",
                "direction": "min",
                "positive_limit": True,
                "formula": {"kind": "mode_max", "mode_field": "power_mw"},
            },
            "runtime_h": {
                "label": "Battery runtime",
                "unit": "h",
                "direction": "max",
                "positive_limit": True,
                "formula": {
                    "kind": "ratio_product_to_weighted_mean",
                    "product_field": "usable_mwh",
                    "mode_field": "power_mw",
                },
            },
        },
    }

    def prod(compute: float, ram: float, power: float, resident: float, mix: dict[str, int]) -> dict[str, Any]:
        # Active mode workloads — latencies (3.0 / 5.0 / 8.0 ms) match PA co-design chains exactly!
        modes = {}
        for m, share in mix.items():
            ops, scratch, delay, draw = {
                "Everyday": (22.0, 32.0, 3.0, 2.0),
                "MVDR": (68.0, 96.0, 5.0, 3.2),
                "DNN": (190.0, 256.0, 8.0, 6.0),
            }[m]
            modes[m] = {
                "share_pct": share,
                "compute_mmac_s": ops,
                "scratch_kib": scratch,
                "latency_ms": delay,
                "power_mw": draw,
            }
        return {
            "fields": {"usable_mwh": 64.0, "resident_kib": resident},
            "limits": {
                "compute_mmac_s": compute,
                "ram_kib": ram,
                "latency_ms": 10.0,
                "power_mw": power,
                "runtime_h": 16.0,
            },
            "modes": modes,
        }

    budget_spec: dict[str, Any] = {
        "schema_version": 2,
        "family_digest": fam_digest,
        "basis": (
            "Illustrative schema v2 parametric budget study for the Hearing Aid Product Family "
            "(Essential, Neural, Flex). Separates resident RAM (firmware + model weights) from "
            "active mode compute/scratch/power (at most one enhancement provider active per frame). "
            "Mode latencies (3.0 / 5.0 / 8.0 ms) match the Capella PA co-design chains exactly."
        ),
        "model": model_def,
        "products": {
            "Essential": prod(80.0, 384.0, 4.0, 224.0, {"Everyday": 40, "MVDR": 60}),
            "Neural": prod(220.0, 768.0, 7.0, 512.0, {"Everyday": 40, "DNN": 60}),
            "Flex": prod(220.0, 768.0, 7.0, 608.0, {"Everyday": 40, "MVDR": 30, "DNN": 30}),
        },
    }

    budget_digest = evidence.digest(budget_spec)

    def prof(cost: int, runtime: int, ram: int, latency: int, providers: int, req: list[str] | None = None) -> dict[str, Any]:
        return {
            "weights": {"cost": cost, "runtime_h": runtime, "ram_kib": ram, "latency_ms": latency, "providers": providers},
            "required_providers": req or [],
            "ceilings": {},
            "floors": {},
        }

    trade_spec: dict[str, Any] = {
        "schema_version": 2,
        "budget_digest": budget_digest,
        "basis": "Illustrative 12-option parametric v2 trade study (3 products x 2 battery cells x 2 SRAM tiers) under a standardized 60% enhanced / 40% Everyday listening mix.",
        "base_attributes": {
            "Essential": {"cost": 45.0},
            "Neural": {"cost": 65.0},
            "Flex": {"cost": 75.0},
        },
        "mode_mix": {"base_mode": "Everyday", "enhanced_pct": 60},
        "upgrade_axes": [
            {
                "id": "energy",
                "label": "Battery cell",
                "options": [
                    {"id": "Base cell", "deltas": {}},
                    {"id": "Larger cell", "deltas": {"fields.usable_mwh": 16.0, "attributes.cost": 9.0}},
                ],
            },
            {
                "id": "ram",
                "label": "SRAM tier",
                "options": [
                    {"id": "Base RAM", "deltas": {}},
                    {"id": "Extra RAM", "deltas": {"limits.ram_kib": 256.0, "attributes.cost": 5.0}},
                ],
            },
        ],
        "score_criteria": {
            "cost": {"label": "Unit cost (pts)", "source": "attribute:cost", "direction": "min", "bounds": [40, 100]},
            "runtime_h": {"label": "Runtime (h)", "source": "metric:runtime_h", "direction": "max", "bounds": [16, 30]},
            "ram_kib": {"label": "RAM (KiB)", "source": "metric:ram_kib", "direction": "min", "bounds": [256, 1024]},
            "latency_ms": {"label": "Latency (ms)", "source": "metric:latency_ms", "direction": "min", "bounds": [3, 10]},
            "providers": {"label": "Providers", "source": "product:provider_count", "direction": "max", "bounds": [1, 2]},
        },
        "profiles": {
            "Affordability": prof(55, 15, 10, 15, 5),
            "Long listening": prof(10, 65, 5, 15, 5),
            "Neural access": prof(35, 25, 15, 20, 5, ["DNN"]),
            "Provider choice": prof(15, 15, 5, 5, 60),
        },
    }
    return budget_spec, trade_spec


def _build_codesign_study(ids: dict[str, dict[str, str]]) -> dict[str, Any]:
    """Build reconciled 4-node HW/SW co-design study matching parametric latencies exactly (3.0 / 5.0 / 8.0 ms)."""
    pa = ids["PA"]
    ei = ids["EI"]
    links = ids["LINKS"]
    nodes = ids["NODES"]

    # WCETs reconciled with physical bus hops:
    # Everyday: 0.6 (mic) + 0.4 (I2S) + 0.3 (check) + 1.1 (gain) + 0.2 (Class-D) + 0.2 (limit) + 0.2 (out) = 3.0 ms
    # MVDR:     0.6 + 0.4 (I2S) + 0.2 (route) + 1.8 (mvdr) + 0.3 (check) + 1.1 (gain) + 0.2 (Class-D) + 0.2 + 0.2 = 5.0 ms
    # DNN:      0.6 + 0.4 (I2S) + 0.2 (route) + 0.4 (NPU) + 4.0 (dnn) + 0.4 (NPU) + 0.3 (check) + 1.1 (gain) + 0.2 + 0.2 + 0.2 = 8.0 ms
    demands = {
        pa["fcapture"]: {"name": "Sample paired microphones", "demand": {"compute_mmac_s": 8.0, "ram_kib": 32.0, "power_mw": 0.45}, "wcet_ms": 0.6},
        pa["fselect"]: {"name": "Check provider manifest", "demand": {"compute_mmac_s": 2.0, "ram_kib": 16.0, "power_mw": 0.10}, "wcet_ms": 0.2},
        pa["froute"]: {"name": "Route audio blocks", "demand": {"compute_mmac_s": 4.0, "ram_kib": 24.0, "power_mw": 0.20}, "wcet_ms": 0.2},
        pa["fmvdr"]: {"name": "Beamform with MVDR", "demand": {"compute_mmac_s": 44.0, "ram_kib": 128.0, "power_mw": 1.10}, "wcet_ms": 1.8},
        pa["fdnn"]: {"name": "Estimate neural speech mask", "demand": {"compute_mmac_s": 140.0, "ram_kib": 384.0, "power_mw": 2.80}, "wcet_ms": 4.0},
        pa["fcheck"]: {"name": "Validate frame or fallback", "demand": {"compute_mmac_s": 4.0, "ram_kib": 24.0, "power_mw": 0.20}, "wcet_ms": 0.3},
        pa["fprofile"]: {"name": "Load fit coefficients", "demand": {"compute_mmac_s": 2.0, "ram_kib": 32.0, "power_mw": 0.10}, "wcet_ms": 0.2},
        pa["fgain"]: {"name": "Run multiband compression", "demand": {"compute_mmac_s": 14.0, "ram_kib": 64.0, "power_mw": 0.55}, "wcet_ms": 1.1},
        pa["flimit"]: {"name": "Limit receiver drive", "demand": {"compute_mmac_s": 4.0, "ram_kib": 16.0, "power_mw": 0.25}, "wcet_ms": 0.2},
        pa["fout"]: {"name": "Drive ear receiver", "demand": {"compute_mmac_s": 4.0, "ram_kib": 16.0, "power_mw": 0.40}, "wcet_ms": 0.2},
    }

    return {
        "schema_version": 1,
        "basis": (
            "Illustrative 4-node HW/SW co-design study separating Audio DSP (scheduler, MVDR, fitting) "
            "from Neural Accelerator NPU (DNN inference — powered on only in Neural/Flex DNN mode), "
            "Front-End ASIC, and Receiver Power Stage. Node capacities reflect installed steady-state "
            "budgets with 15% reserve; end-to-end chain latencies (3.0 / 5.0 / 8.0 ms) match the "
            "parametric v2 budget study exactly."
        ),
        "model_name": MODEL_NAME,
        "resources": {
            "compute_mmac_s": {"label": "Compute", "unit": "MMAC/s"},
            "ram_kib": {"label": "SRAM", "unit": "KiB"},
            "power_mw": {"label": "Active Power", "unit": "mW"},
        },
        "default_reserve_pct": 15,
        "function_demands": demands,
        "node_capacities": {
            nodes["afe"]: {
                "name": PA_NODES["afe"][0],
                "capacity": {"compute_mmac_s": 20.0, "ram_kib": 64.0, "power_mw": 1.0},
            },
            nodes["dsp"]: {
                "name": PA_NODES["dsp"][0],
                "capacity": {"compute_mmac_s": 90.0, "ram_kib": 384.0, "power_mw": 3.0},
            },
            nodes["npu"]: {
                "name": PA_NODES["npu"][0],
                "capacity": {"compute_mmac_s": 180.0, "ram_kib": 512.0, "power_mw": 3.8},
            },
            nodes["drv"]: {
                "name": PA_NODES["drv"][0],
                "capacity": {"compute_mmac_s": 16.0, "ram_kib": 64.0, "power_mw": 1.2},
            },
        },
        "exchange_item_rates_kbps": {ei[key]: rate for key, _, _, _, rate in EXCHANGE_ITEMS},
        "link_properties": {
            links["i2s"]: {"name": "I2S Audio Bus", "bandwidth_kbps": 2048.0, "latency_ms": 0.4},
            links["npu"]: {"name": "NPU Interconnect", "bandwidth_kbps": 2048.0, "latency_ms": 0.4},
            links["classd"]: {"name": "Class-D Drive Bus", "bandwidth_kbps": 1024.0, "latency_ms": 0.2},
        },
        "latency_chains": {
            "EVERYDAY-BYPASS-FRAME": {
                "label": "Everyday reference bypass frame (3.0 ms vs 5.0 ms deadline)",
                "functions": [pa["fcapture"], pa["fcheck"], pa["fgain"], pa["flimit"], pa["fout"]],
                "deadline_ms": 5.0,
                "requirement_ids": ["REQ-FIT-01", "REQ-VOICE-01", "REQ-TIME-01"],
            },
            "MVDR-SPEECH-FRAME": {
                "label": "MVDR beamforming audio frame (5.0 ms vs 10.0 ms deadline)",
                "functions": [pa["fcapture"], pa["froute"], pa["fmvdr"], pa["fcheck"], pa["fgain"], pa["flimit"], pa["fout"]],
                "deadline_ms": 10.0,
                "requirement_ids": ["REQ-VOICE-01", "REQ-MODE-01", "REQ-TIME-01", "REQ-FIT-01"],
            },
            "DNN-SPEECH-FRAME": {
                "label": "Local DNN neural mask frame across DSP<->NPU (8.0 ms vs 10.0 ms deadline)",
                "functions": [pa["fcapture"], pa["froute"], pa["fdnn"], pa["fcheck"], pa["fgain"], pa["flimit"], pa["fout"]],
                "deadline_ms": 10.0,
                "requirement_ids": ["REQ-VOICE-01", "REQ-MODE-01", "REQ-TIME-01", "REQ-FIT-01"],
            },
        },
    }


def _build_cr001_alternatives_and_studies(
    base_digest: str,
    evidence_digest: str,
    ids: dict[str, dict[str, str]],
    base_codesign: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Build 3 CR-001 (Adaptive Feedback Cancellation) proposals + costed resource studies.

    Demonstrates the core SEH value proposition:
      - Alt A (unallocated-draft): structurally invalid (lint drops 100 -> 84).
      - Alt B (dsp-software): structurally 100/100 Grade A, YET OVERLOADS Audio DSP
        (+28 MMAC/s -> 98/90 MMAC/s = CD-001 ERROR) and breaks the 10 ms DNN deadline
        (+2.5 ms -> 10.5 ms > 10.0 ms = CD-003 ERROR)!
      - Alt C (afe-assisted): structurally 100/100 Grade A AND keeps all 4 hardware nodes
        within reserve and all 3 audio latency chains <= 10.0 ms (8.5/10.0 ms, 1.5 ms slack)!
    """
    la = ids["LA"]
    pa = ids["PA"]

    alt_a = {
        "schema_version": 1,
        "id": "PROP-CR001-A-UNALLOCATED",
        "status": "draft",
        "base_digest": base_digest,
        "evidence_digest": evidence_digest,
        "requirement_ids": ["REQ-FIT-01"],
        "affected_ids": [ROOTS["LA"][0]],
        "operations": [
            {
                "id": "OP-AFC-01",
                "action": "add_function",
                "parent_id": ROOTS["LA"][0],
                "name": "Cancel acoustic feedback",
                "description": "Draft unallocated acoustic feedback canceller.",
            }
        ],
        "rationale": "CR-001 Alt A: quick unallocated draft before assigning component ownership or physical realization.",
        "expected_checks": ["Demonstrates seh lint catching missing allocation (ARC-001) and realizations (ARC-004/005)"],
        "review_required": True,
    }

    alt_b = {
        "schema_version": 1,
        "id": "PROP-CR001-B-DSP-SOFTWARE",
        "status": "draft",
        "base_digest": base_digest,
        "evidence_digest": evidence_digest,
        "requirement_ids": ["REQ-FIT-01", "REQ-TIME-01", "REQ-RES-01"],
        "affected_ids": sorted({ROOTS["LA"][0], ROOTS["PA"][0], la["cfitting"], pa["cfitting"], ids["SA"]["fgain"]}),
        "operations": [
            {
                "id": "OP-AFC-LA",
                "action": "add_function",
                "parent_id": ROOTS["LA"][0],
                "name": "Cancel acoustic feedback",
                "description": "Software adaptive LMS acoustic feedback cancellation inside Personal Compensation.",
            },
            {"id": "OP-AFC-LA-ALLOC", "action": "allocate_function", "component_id": la["cfitting"], "function_id": "@OP-AFC-LA"},
            {"id": "OP-AFC-LA-REAL", "action": "add_realization", "realizing_id": "@OP-AFC-LA", "realized_id": ids["SA"]["fgain"]},
            {
                "id": "OP-AFC-PA",
                "action": "add_function",
                "parent_id": ROOTS["PA"][0],
                "name": "Run DSP feedback filter",
                "description": "Full-rate adaptive LMS feedback cancellation filter executing in software on Audio DSP.",
            },
            {"id": "OP-AFC-PA-ALLOC", "action": "allocate_function", "component_id": pa["cfitting"], "function_id": "@OP-AFC-PA"},
            {"id": "OP-AFC-PA-REAL", "action": "add_realization", "realizing_id": "@OP-AFC-PA", "realized_id": "@OP-AFC-LA"},
        ],
        "operation_requirements": {
            "OP-AFC-LA": ["REQ-FIT-01"],
            "OP-AFC-LA-ALLOC": ["REQ-FIT-01"],
            "OP-AFC-LA-REAL": ["REQ-FIT-01"],
            "OP-AFC-PA": ["REQ-FIT-01", "REQ-TIME-01", "REQ-RES-01"],
            "OP-AFC-PA-ALLOC": ["REQ-RES-01"],
            "OP-AFC-PA-REAL": ["REQ-FIT-01"],
        },
        "rationale": "CR-001 Alt B: pure-software LMS feedback canceller on Audio DSP. Structurally clean (100/100 lint), but exceeds Audio DSP compute capacity and 10 ms DNN deadline.",
        "expected_checks": ["Structurally valid (100/100 lint) yet fails quantitative co-design margins (CD-001, CD-003)"],
        "review_required": True,
    }

    alt_c = {
        "schema_version": 1,
        "id": "PROP-CR001-C-AFE-ASSISTED",
        "status": "draft",
        "base_digest": base_digest,
        "evidence_digest": evidence_digest,
        "requirement_ids": ["REQ-FIT-01", "REQ-TIME-01", "REQ-RES-01"],
        "affected_ids": sorted({ROOTS["LA"][0], ROOTS["PA"][0], la["cinput"], pa["cinput"], ids["SA"]["fcapture"]}),
        "operations": [
            {
                "id": "OP-AFC-LA",
                "action": "add_function",
                "parent_id": ROOTS["LA"][0],
                "name": "Cancel acoustic feedback",
                "description": "Hardware-assisted adaptive feedback cancellation inside Acoustic Front End.",
            },
            {"id": "OP-AFC-LA-ALLOC", "action": "allocate_function", "component_id": la["cinput"], "function_id": "@OP-AFC-LA"},
            {"id": "OP-AFC-LA-REAL", "action": "add_realization", "realizing_id": "@OP-AFC-LA", "realized_id": ids["SA"]["fcapture"]},
            {
                "id": "OP-AFC-PA",
                "action": "add_function",
                "parent_id": ROOTS["PA"][0],
                "name": "Run ASIC feedback filter",
                "description": "Dedicated fixed-function adaptive FIR feedback filter inside Acoustic Front-End ASIC.",
            },
            {"id": "OP-AFC-PA-ALLOC", "action": "allocate_function", "component_id": pa["cinput"], "function_id": "@OP-AFC-PA"},
            {"id": "OP-AFC-PA-REAL", "action": "add_realization", "realizing_id": "@OP-AFC-PA", "realized_id": "@OP-AFC-LA"},
        ],
        "operation_requirements": {
            "OP-AFC-LA": ["REQ-FIT-01"],
            "OP-AFC-LA-ALLOC": ["REQ-FIT-01"],
            "OP-AFC-LA-REAL": ["REQ-FIT-01"],
            "OP-AFC-PA": ["REQ-FIT-01", "REQ-TIME-01", "REQ-RES-01"],
            "OP-AFC-PA-ALLOC": ["REQ-RES-01"],
            "OP-AFC-PA-REAL": ["REQ-FIT-01"],
        },
        "rationale": "CR-001 Alt C: hardware-assisted adaptive feedback filter in Acoustic Front-End ASIC. Preserves 100/100 lint AND keeps all 4 nodes and 3 real-time audio chains within limits.",
        "expected_checks": ["100/100 lint AND 0 co-design errors (8.5/10.0 ms DNN latency, 1.5 ms slack)"],
        "review_required": True,
    }

    # Compute exact deterministic UUID5s that changes.apply_change assigns to Alt B & Alt C's new PA functions!
    dsp_afc_uid = str(uuid5(changes.NAMESPACE, f"{alt_b['id']}:OP-AFC-PA:{base_digest}"))
    afe_afc_uid = str(uuid5(changes.NAMESPACE, f"{alt_c['id']}:OP-AFC-PA:{base_digest}"))

    # Costed resource study for Alt B (Audio DSP software overload: +28 MMAC/s -> 98/90, +2.5 ms -> 10.5/10.0 ms!)
    study_b = json.loads(json.dumps(base_codesign))
    study_b["basis"] = "CR-001 Alt B costed study: adds software DSP feedback filter (+28 MMAC/s, +64 KiB, +0.6 mW, +2.5 ms WCET) on Audio DSP."
    study_b["function_demands"][dsp_afc_uid] = {
        "name": "Run DSP feedback filter",
        "demand": {"compute_mmac_s": 28.0, "ram_kib": 64.0, "power_mw": 0.60},
        "wcet_ms": 2.5,
    }
    for cname in ("EVERYDAY-BYPASS-FRAME", "MVDR-SPEECH-FRAME", "DNN-SPEECH-FRAME"):
        fns = study_b["latency_chains"][cname]["functions"]
        idx = fns.index(pa["fgain"])
        fns.insert(idx, dsp_afc_uid)

    # Costed resource study for Alt C (AFE hardware-assisted: +6 MMAC/s, +16 KiB, +0.2 mW, +0.5 ms -> 8.5/10.0 ms!)
    study_c = json.loads(json.dumps(base_codesign))
    study_c["basis"] = "CR-001 Alt C costed study: adds hardware-assisted ASIC feedback filter (+6 MMAC/s, +16 KiB, +0.2 mW, +0.5 ms WCET) on Acoustic Front-End ASIC."
    study_c["function_demands"][afe_afc_uid] = {
        "name": "Run ASIC feedback filter",
        "demand": {"compute_mmac_s": 6.0, "ram_kib": 16.0, "power_mw": 0.20},
        "wcet_ms": 0.5,
    }
    for cname in ("EVERYDAY-BYPASS-FRAME", "MVDR-SPEECH-FRAME", "DNN-SPEECH-FRAME"):
        fns = study_c["latency_chains"][cname]["functions"]
        fns.insert(1, afe_afc_uid)

    return alt_a, alt_b, alt_c, study_b, study_c


def build_showcase(target_root: Path, *, capella: Path | None = None, force: bool = False) -> dict[str, Any]:
    """Build the complete Hearing Aid Product Family project atomically into target_root."""
    target_root = target_root.resolve()
    model_dir = target_root / "model" / MODEL_NAME
    if model_dir.exists() and not force:
        raise FileExistsError(f"Refusing to overwrite existing reference model {model_dir}; pass --force to replace.")

    with tempfile.TemporaryDirectory(prefix="seh-ha-build-") as td:
        tmp_workspace = Path(td)
        stage = tmp_workspace / "stage"
        seed.initialize(REPO, "stage", MODEL_NAME, capella=capella, workspace=tmp_workspace)

        records: dict[str, Any] = {
            "schema_version": 1,
            "sources": [
                {
                    "id": "SRC-HA",
                    "kind": "document",
                    "locator": "hearing-aid/README.md#stakeholder-brief",
                    "excerpt": BRIEF,
                    "status": "draft",
                }
            ],
            "assumptions": [
                {
                    "id": "ASM-SCOPE",
                    "statement": "Single-ear modular digital hearing aid with 4 hardware nodes (Front-End ASIC, Audio DSP, Neural Accelerator NPU, Receiver Power Stage), external fitting tool, and at most one active speech enhancement provider per frame.",
                    "resolution_question": "Confirm bilateral wireless synchronization, form-factor battery capacity, and clinical audiological targets in phase 2.",
                    "source_ids": ["SRC-HA"],
                    "status": "draft",
                }
            ],
            "needs": [
                {"id": nid, "statement": stmt, "source_ids": ["SRC-HA"], "assumption_ids": ["ASM-SCOPE"], "status": "draft"}
                for nid, stmt in STAKEHOLDER_NEEDS
            ],
            "requirements": [
                {
                    "id": rid,
                    "statement": stmt,
                    "need_ids": [nid],
                    "source_ids": ["SRC-HA"],
                    "assumption_ids": ["ASM-SCOPE"],
                    "acceptance_criteria": list(crit),
                    "status": "draft",
                }
                for rid, nid, stmt, crit in REQUIREMENTS
            ],
            "decisions": [
                {
                    "id": "DEC-HA-001",
                    "question": "Select baseline product configuration and memory/battery envelope for phase-1 platform validation.",
                    "alternatives": [
                        "Essential / Base cell / Base RAM",
                        "Essential / Larger cell / Base RAM",
                        "Neural / Larger cell / Base RAM",
                        "Flex / Larger cell / Extra RAM",
                    ],
                    "selected_alternative": None,
                    "rationale": "Awaiting engineering review of parametric trade study and HW/SW co-design margins.",
                    "source_ids": ["SRC-HA"],
                    "assumption_ids": ["ASM-SCOPE"],
                    "status": "draft",
                },
                {
                    "id": "DEC-CR-001",
                    "question": "CR-001: Select architectural placement for Adaptive Feedback Cancellation while meeting <= 10 ms latency and node budgets.",
                    "alternatives": [
                        "Alt A: Unallocated LA draft (rejected — structural gaps)",
                        "Alt B: Software LMS filter on Audio DSP (rejected — exceeds DSP capacity and 10 ms DNN deadline)",
                        "Alt C: Hardware-assisted FIR filter in Acoustic Front-End ASIC (candidate — 100/100 lint, 0 co-design errors)",
                    ],
                    "selected_alternative": None,
                    "rationale": "Awaiting formal engineering sign-off after comparing Alt A, Alt B, and Alt C.",
                    "source_ids": ["SRC-HA"],
                    "assumption_ids": ["ASM-SCOPE"],
                    "status": "draft",
                },
            ],
            "links": [],
        }

        source_wc: str | None = None
        prior: dict[str, str] = {}
        ids: dict[str, dict[str, str]] = {}

        for layer, rows in (("OA", OA_FUNCS), ("SA", SA_FUNCS), ("LA", LA_FUNCS), ("PA", PA_FUNCS)):
            parent_fn, comp_pkg = ROOTS[layer]
            ops: list[dict[str, Any]] = []
            bindings: dict[str, list[str]] = {}
            anchors: list[str] = []
            affected: set[str] = set()

            def add(
                op_key: str,
                scope_tags: str,
                action: str,
                _layer: str = layer,
                _ops: list[dict[str, Any]] = ops,
                _bindings: dict[str, list[str]] = bindings,
                _affected: set[str] = affected,
                _records: dict[str, Any] = records,
                **fields: Any,
            ) -> str:
                op_id = f"OP-{_layer}-{op_key}"
                req_ids = expand_scope(scope_tags)
                _bindings[op_id] = req_ids
                _ops.append({"id": op_id, "action": action, **fields})
                for fname, val in fields.items():
                    vals = val if isinstance(val, list) else [val]
                    for uid in vals:
                        if fname.endswith(("_id", "_ids")) and isinstance(uid, str) and not uid.startswith("@"):
                            _affected.add(uid)
                            for rid in req_ids:
                                if not any(x["record_id"] == rid and x["model_id"] == uid for x in _records["links"]):
                                    _records["links"].append(
                                        {
                                            "id": f"LINK-HA-{len(_records['links']) + 1:03d}",
                                            "status": "draft",
                                            "record_id": rid,
                                            "model_id": uid,
                                            "relation": "placement",
                                            "rationale": f"Model anchor {_layer} {fname} for {op_id}.",
                                        }
                                    )
                return "@" + op_id

            owners: dict[str, str] = {}
            if layer in SYSTEM:
                owners["system"] = SYSTEM[layer]
            comp_defs = dict(ACTORS)
            if layer == "LA":
                comp_defs.update(LA_COMPS)
            elif layer == "PA":
                comp_defs.update(PA_BEHAVIORS)

            for ckey, cname in comp_defs.items():
                tags = " ".join(sorted({t for _, o, _, _, r, _ in rows if o == ckey for t in r.split()}))
                extra = {"nature": "BEHAVIOR"} if layer == "PA" else {}
                owners[ckey] = add(
                    "c" + ckey,
                    tags,
                    "add_component",
                    name=cname,
                    parent_id=comp_pkg if ckey in ACTORS else SYSTEM[layer],
                    description=f"{layer} responsibility: {cname}.",
                    is_actor=ckey in ACTORS,
                    **extra,
                )
                if layer == "PA":
                    target_c = "enhancer" if ckey in ("dsp", "neural") else ckey
                    add("rc" + ckey, tags, "add_realization", realizing_id=owners[ckey], realized_id=prior["c" + target_c])

            node_refs: dict[str, str] = {}
            if layer == "PA":
                for nkey, (nname, ndesc) in PA_NODES.items():
                    node_refs[nkey] = add(
                        "n" + nkey,
                        "FIT SAFE VOICE TIME MODE RES ENG EXT",
                        "add_component",
                        name=nname,
                        parent_id=SYSTEM["PA"],
                        description=ndesc,
                        is_actor=False,
                        nature="NODE",
                    )
                add(
                    "linki2s",
                    "VOICE TIME RES",
                    "add_physical_link",
                    parent_id=SYSTEM["PA"],
                    first_id=node_refs["afe"],
                    second_id=node_refs["dsp"],
                    name="I2S Audio Bus",
                    description="Bidirectional synchronous serial audio bus between Front-End ASIC and Audio DSP.",
                )
                add(
                    "linknpu",
                    "MODE TIME RES",
                    "add_physical_link",
                    parent_id=SYSTEM["PA"],
                    first_id=node_refs["dsp"],
                    second_id=node_refs["npu"],
                    name="NPU Interconnect",
                    description="Low-latency DMA frame interconnect between Audio DSP and Neural Accelerator (NPU).",
                )
                add(
                    "linkclassd",
                    "FIT SAFE TIME",
                    "add_physical_link",
                    parent_id=SYSTEM["PA"],
                    first_id=node_refs["dsp"],
                    second_id=node_refs["drv"],
                    name="Class-D Drive Bus",
                    description="Bounded digital drive link between Audio DSP and Receiver Power Stage.",
                )

            fn_refs: dict[str, str] = {}
            for fkey, okey, fname, prev, scope_tags, desc in rows:
                fn_refs[fkey] = add("f" + fkey, scope_tags, "add_function", parent_id=parent_fn, name=fname, description=desc)
                anchors.append(fn_refs[fkey][1:])
                add("a" + fkey, scope_tags, "allocate_function", component_id=owners[okey], function_id=fn_refs[fkey])
                if layer != "OA":
                    prev_key = fkey if (layer == "LA" and okey in ACTORS) else prev
                    assert prev_key is not None
                    add("r" + fkey, scope_tags, "add_realization", realizing_id=fn_refs[fkey], realized_id=prior["f" + prev_key])
            if layer == "SA":
                add("support", "MODE EXT RES ENG", "add_realization", realizing_id=fn_refs["select"], realized_id=prior["fhear"])

            ex_refs: dict[str, str] = {}
            for ekey, src_k, dst_k, ename, prev, scope_tags in flows(layer):
                suffix = (
                    " " + ekey[2:].upper()
                    if ekey in ("inmvdr", "indnn")
                    else " " + ekey[3:].upper()
                    if ekey in ("resmvdr", "resdnn")
                    else ""
                )
                ex_refs[ekey] = add(
                    "e" + ekey,
                    scope_tags,
                    "add_exchange",
                    parent_id=parent_fn,
                    source_function_id=fn_refs[src_k],
                    target_function_id=fn_refs[dst_k],
                    name=ename + suffix,
                    description=f"{layer} exchange from {src_k} to {dst_k}.",
                    **({"realizes_exchange_id": prior["e" + prev]} if prev else {}),
                )

            ctx = evidence.model_context(stage, source_wc)
            if layer in ("LA", "PA"):
                la_data_pkg = _la_data_pkg_uuid(ctx)
                for ei_key, ei_name, ei_mech, ei_desc, _ in EXCHANGE_ITEMS:
                    if layer == "LA" and ei_key == "ei_drive":
                        continue
                    if layer == "PA" and ei_key != "ei_drive":
                        continue
                    matching_ex = [ex_refs[k] for k in ex_refs if FLOW_EXCHANGE_ITEM[k] == ei_key]
                    add(
                        ei_key,
                        "FIT SAFE VOICE TIME MODE RES ENG EXT",
                        "add_exchange_item",
                        parent_id=la_data_pkg,
                        name=ei_name,
                        mechanism=ei_mech,
                        description=ei_desc,
                        exchange_ids=matching_ex,
                    )

            proposal = {
                "schema_version": 1,
                "id": f"PROP-HA-{layer}",
                "status": "draft",
                "base_digest": ctx["base_digest"],
                "evidence_digest": evidence.digest(records),
                "requirement_ids": ALL_REQ_IDS,
                "affected_ids": sorted(affected),
                "operations": ops,
                "operation_requirements": bindings,
                "anchor_operations": anchors,
                "review_required": True,
                "rationale": f"Build {layer} architecture for {MODEL_NAME} with explicit allocations, realizations, and typed interfaces.",
                "expected_checks": ["Reload, UUID preservation, and zero structural gaps"],
            }
            changes.apply_change(stage, records, proposal, layer, source_wc, allow_draft=True)
            source_wc = layer
            folder = stage / "work" / layer
            records = json.loads((folder / "linked-evidence.json").read_text(encoding="utf-8"))
            outcomes = json.loads((folder / "application.json").read_text(encoding="utf-8"))["outcomes"]
            prior = {o["operation"].removeprefix(f"OP-{layer}-"): o["id"] for o in outcomes}
            ids[layer] = prior
            if layer == "LA":
                ids["EI"] = {k: prior[k] for k, *_ in EXCHANGE_ITEMS if k in prior}
            if layer == "PA":
                ids["EI"]["ei_drive"] = prior["ei_drive"]
                ids["NODES"] = {k: prior["n" + k] for k in PA_NODES}
                ids["LINKS"] = {"i2s": prior["linki2s"], "npu": prior["linknpu"], "classd": prior["linkclassd"]}

        # Attach PartDeploymentLinks, PA ExchangeItems, Capabilities, 6 Scenarios, and 7-Mode State Machine
        pa_project = stage / "work/PA/project"
        pa_entry = next(pa_project.glob("*.aird"))
        m = capellambse.MelodyModel(pa_entry)
        for bkey, nkey in PA_DEPLOYMENTS.items():
            beh = m.by_uuid(ids["PA"]["c" + bkey])
            host = m.by_uuid(ids["NODES"][nkey])
            loc = host.representing_parts[0]
            part = beh.representing_parts[0]
            loc.deployment_links.create(
                "PartDeploymentLink",
                deployed_element=part,
                location=loc,
                uuid=_uid(f"ha:deploy:{bkey}:{nkey}"),
            )
        for ekey, *_ in flows("PA"):
            fe_uid = ids["PA"]["e" + ekey]
            ei_uid = ids["EI"][FLOW_EXCHANGE_ITEM[ekey]]
            fe_obj = m.by_uuid(fe_uid)
            ei_obj = m.by_uuid(ei_uid)
            if ei_uid not in {x.uuid for x in fe_obj.exchanged_items}:
                fe_obj.exchanged_items.append(ei_obj)
        behavior_counts = _populate_behavior_views(m, ids)
        m.save()
        lifecycle.restore_eol_only_changes(
            stage / "work/PA/checkpoint",
            pa_project,
            lifecycle.load_state(stage, "PA", strict=False)[2],
            only_non_semantic=True,
        )

        # Stage final project cleanly into target_root (only replacing model_dir after staging completes!)
        staged_model = tmp_workspace / "final_model"
        shutil.copytree(pa_project, staged_model)
        aird_name = next(staged_model.glob("*.aird")).name
        entry_rel = f"model/{MODEL_NAME}/{aird_name}"

        if model_dir.exists():
            shutil.rmtree(model_dir)
        model_dir.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(staged_model, model_dir)

    # Write config/model.toml + config/model-manifest.json
    (target_root / "config").mkdir(parents=True, exist_ok=True)
    (target_root / "config/model.toml").write_text(
        f'[reference_model]\nname = "{MODEL_NAME}"\ncapella_version = "7.1.0"\n'
        f'entrypoint = "{entry_rel}"\nmanifest = "config/model-manifest.json"\npolicy = "reference_fixture"\n\n'
        '[workspace]\nwork_directory = "work"\nreports_directory = "reports"\n',
        encoding="utf-8",
    )
    manifest_files = [
        {"path": f"model/{MODEL_NAME}/{k}", "sha256": v}
        for k, v in sorted(inspection.hashes(model_dir).items())
    ]
    write_json(
        target_root / "config/model-manifest.json",
        {"capella_version": "7.1.0", "project": MODEL_NAME, "files": manifest_files},
    )

    # Explicit candidate_target anchors for CR-001 competing alternatives
    for extra_uid, extra_note in (
        (ids["LA"]["cfitting"], "Personal Compensation logical component anchor for CR-001 Alt B."),
        (ids["PA"]["cfitting"], "Fitting DSP physical component anchor for CR-001 Alt B."),
        (ids["SA"]["fgain"], "SA Compensate hearing loss anchor for CR-001 Alt B."),
        (ids["LA"]["cinput"], "Acoustic Front End logical component anchor for CR-001 Alt C."),
        (ids["PA"]["cinput"], "Dual-Mic ADC physical component anchor for CR-001 Alt C."),
        (ids["SA"]["fcapture"], "SA Acquire acoustic scene anchor for CR-001 Alt C."),
    ):
        for rid in ("REQ-FIT-01", "REQ-TIME-01", "REQ-RES-01"):
            if not any(x["record_id"] == rid and x["model_id"] == extra_uid for x in records["links"]):
                records["links"].append(
                    {
                        "id": f"LINK-HA-{len(records['links']) + 1:03d}",
                        "status": "draft",
                        "record_id": rid,
                        "model_id": extra_uid,
                        "relation": "candidate_target",
                        "rationale": extra_note,
                    }
                )
    write_json(target_root / "needs/hearing-aid.json", records)

    final_ctx = evidence.model_context(target_root)
    base_digest = final_ctx["base_digest"]
    ev_digest = evidence.digest(records)

    pa = ids["PA"]
    variant_spec = {
        "schema_version": 1,
        "model_digest": base_digest,
        "evidence_digest": ev_digest,
        "dispatch": pa["froute"],
        "join": pa["fcheck"],
        "service": ids["LA"]["fengine"],
        "common": [pa["f" + k] for k in ("capture", "check", "gain", "limit", "out")],
        "providers": {
            "MVDR": {"function": pa["fmvdr"], "component": pa["cdsp"], "requires": ["Spatial DSP"]},
            "DNN": {"function": pa["fdnn"], "component": pa["cneural"], "requires": ["Local inference"]},
        },
        "products": [
            {"id": "Essential", "providers": ["MVDR"], "default": "MVDR", "capabilities": ["Spatial DSP"]},
            {"id": "Neural", "providers": ["DNN"], "default": "DNN", "capabilities": ["Local inference"]},
            {"id": "Flex", "providers": ["MVDR", "DNN"], "default": "DNN", "capabilities": ["Spatial DSP", "Local inference"]},
        ],
    }
    write_json(target_root / "config/variants.json", variant_spec)

    budget_spec, trade_spec = _build_v2_budgets_and_trades(variant_spec)
    write_json(target_root / "decisions/hearing-aid-budget-v2.json", budget_spec)
    write_json(target_root / "decisions/hearing-aid-trade-v2.json", trade_spec)

    codesign_spec = _build_codesign_study(ids)
    write_json(target_root / "decisions/hearing-aid-resources.json", codesign_spec)

    alt_a, alt_b, alt_c, study_b, study_c = _build_cr001_alternatives_and_studies(base_digest, ev_digest, ids, codesign_spec)
    # Remove any old proposal names cleanly and write the 3 CR-001 proposals + costed studies
    for old_p in ("alt-unallocated-draft.json", "alt-integrated-soc.json"):
        p = target_root / "proposals" / old_p
        if p.exists():
            p.unlink()
    write_json(target_root / "proposals/cr001-alt-a-unallocated.json", alt_a)
    write_json(target_root / "proposals/cr001-alt-b-dsp-software.json", alt_b)
    write_json(target_root / "proposals/cr001-alt-c-afe-assisted.json", alt_c)
    write_json(target_root / "decisions/cr001-alt-b-resources.json", study_b)
    write_json(target_root / "decisions/cr001-alt-c-resources.json", study_c)
    write_json(target_root / "config/ids.json", ids)

    # Full verification right inside build!
    lint_rep = linter.lint_project(target_root, records_path=Path("needs/hearing-aid.json"))
    cd_rep = codesign.evaluate_project(target_root, Path("decisions/hearing-aid-resources.json"))
    icd_rep = icd.extract_icd(target_root, records=records)
    vp_data, vp_issues = viewpoints.extract(final_ctx)
    arch = architecture.build(final_ctx, records)
    arch["verification"] = {"criteria": []}
    compiled_fam = variants.compile_family(variant_spec, arch)
    b_rep = budgets.evaluate(budget_spec, compiled_fam)
    t_rep = trades.evaluate(trade_spec, compiled_fam, b_rep)

    return {
        "model": MODEL_NAME,
        "base_digest": base_digest,
        "requirements_count": len(records["requirements"]),
        "criteria_count": sum(len(r["acceptance_criteria"]) for r in records["requirements"]),
        "four_layer_requirements": sum(1 for t in arch["traces"] if t["all_layers"]),
        "structural_gaps": len(arch["gaps"]),
        "lint_score": lint_rep["score"],
        "lint_grade": lint_rep["grade"],
        "lint_findings": lint_rep["counts"],
        "viewpoints_issues": vp_issues,
        "viewpoints_counts": {
            "capabilities": len(vp_data["capabilities"]),
            "scenarios": len(vp_data["scenarios"]),
            "machines": len(vp_data["machines"]),
            "transitions": sum(len(x["transitions"]) for x in vp_data["machines"].values()),
            "messages": sum(len(x["messages"]) for x in vp_data["scenarios"].values()),
        },
        "behavior_created": behavior_counts,
        "codesign_counts": cd_rep["counts"],
        "codesign_chains": {k: {"total_ms": v["total_ms"], "deadline_ms": v["deadline_ms"], "status": v["status"]} for k, v in cd_rep["chains"].items()},
        "icd_la_untyped": icd_rep["summary"]["by_layer"]["LA"]["untyped_functional_exchanges"],
        "icd_pa_untyped": icd_rep["summary"]["by_layer"]["PA"]["untyped_functional_exchanges"],
        "trade_leaders": {k: v["leading_candidates"] for k, v in t_rep["profiles"].items()},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", type=Path, default=PROJECT_ROOT)
    parser.add_argument("--capella", type=Path)
    parser.add_argument("--force", action="store_true", help="Allow replacing an existing reference model directory")
    args = parser.parse_args()
    result = build_showcase(args.target, capella=args.capella, force=args.force)
    print(json.dumps(result, indent=2))
