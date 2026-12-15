"""Executable deterministic software contract suite for the Hearing Aid platform.

Covers Stage A software verification (no acoustic/clinical claims):
  - Missing initial fitting profile inhibits output (REQ-FIT-02)
  - Corrupted fitting profile rejected with atomic retention & rollback (REQ-FIT-02)
  - Everyday bypass mode with personal compensation active (REQ-VOICE-01)
  - MVDR, DNN, and safe mid-stream mode transitions with sequence alignment (REQ-MODE-01)
  - Late, missing, stale, out-of-order, repeated-miss, non-finite, and exception-raising
    provider frames falling back deterministically to the reference frame (REQ-MODE-02)
  - Excessive or invalid compensation output clamped / muted safely (REQ-SAFE-01)
  - Third provider registration without modifying compensation/limiter (REQ-EXT-01)
  - Incompatible interface version, duplicate key, or over-budget admission rejected (REQ-EXT-02)
"""
from __future__ import annotations

from dataclasses import dataclass, replace
import hashlib
import json
from math import isfinite
from typing import Callable


@dataclass(frozen=True)
class Frame:
    sequence: int
    samples: tuple[float, ...]
    ready: int = 0


@dataclass(frozen=True)
class FittingProfile:
    version: int
    gain: float
    ceiling: float
    checksum: str

    @staticmethod
    def create(version: int, gain: float, ceiling: float) -> "FittingProfile":
        payload = f"{version}:{gain:.6f}:{ceiling:.6f}".encode("utf-8")
        return FittingProfile(version=version, gain=gain, ceiling=ceiling, checksum=hashlib.sha256(payload).hexdigest())

    def valid(self) -> bool:
        if self.version < 1 or not (isfinite(self.gain) and 0.0 <= self.gain <= 10.0):
            return False
        if not (isfinite(self.ceiling) and 0.0 < self.ceiling <= 1.0):
            return False
        payload = f"{self.version}:{self.gain:.6f}:{self.ceiling:.6f}".encode("utf-8")
        return self.checksum == hashlib.sha256(payload).hexdigest()


@dataclass(frozen=True)
class Provider:
    version: int
    cost: int
    process: Callable[[Frame], Frame | None]


class Platform:
    def __init__(self, budget: int) -> None:
        self.budget = budget
        self.providers: dict[str, Provider] = {}
        self.profile: FittingProfile | None = None
        self.last_sequence: int = -1
        self.consecutive_misses: int = 0
        self.degraded: bool = False
        self.trace: list[str] = []

    def install_profile(self, profile: FittingProfile) -> bool:
        if not profile.valid():
            return False
        self.profile = profile
        return True

    def register(self, key: str, provider: Provider) -> None:
        if not key or key == "everyday" or key in self.providers:
            raise ValueError("Invalid or duplicate provider key")
        if provider.version != 1 or not (0 <= provider.cost <= self.budget):
            raise ValueError("Unsupported interface version or resource request")
        self.providers[key] = provider

    def _compensate(self, frame: Frame) -> Frame:
        assert self.profile is not None
        self.trace.append("compensate")
        return replace(frame, samples=tuple(s * self.profile.gain for s in frame.samples))

    def _limit(self, frame: Frame) -> Frame:
        assert self.profile is not None
        self.trace.append("limit")
        ceil = self.profile.ceiling
        clamped = tuple(0.0 if not isfinite(s) else max(-ceil, min(ceil, s)) for s in frame.samples)
        return replace(frame, samples=clamped)

    def render(self, key: str, reference: Frame, deadline: int) -> Frame | None:
        self.trace.clear()
        if self.profile is None:
            self.trace.append("inhibited")
            return None
        if reference.sequence <= self.last_sequence:
            self.trace.append("stale_dropped")
            return None
        self.last_sequence = reference.sequence

        chosen = reference
        if key in self.providers:
            ok = False
            try:
                candidate = self.providers[key].process(reference)
                if (
                    isinstance(candidate, Frame)
                    and candidate.sequence == reference.sequence
                    and reference.ready <= candidate.ready <= deadline
                    and len(candidate.samples) == len(reference.samples)
                    and all(isfinite(x) for x in candidate.samples)
                ):
                    chosen = candidate
                    ok = True
            except (TimeoutError, ValueError, TypeError, ArithmeticError, RuntimeError):
                ok = False
            if ok:
                self.consecutive_misses = 0
                self.degraded = False
            else:
                self.consecutive_misses += 1
                self.degraded = self.consecutive_misses >= 2
        return self._limit(self._compensate(chosen))


def exercise() -> dict[str, object]:
    """Run all deterministic software contract tests grouped by requirement ID."""
    results_by_req: dict[str, list[str]] = {
        "REQ-FIT-02": [],
        "REQ-VOICE-01": [],
        "REQ-MODE-01": [],
        "REQ-MODE-02": [],
        "REQ-SAFE-01": [],
        "REQ-EXT-01": [],
        "REQ-EXT-02": [],
    }
    passed: list[str] = []

    def ok(req_id: str, case: str) -> None:
        results_by_req[req_id].append(case)
        passed.append(case)

    # 1. Missing initial fitting profile inhibits output (REQ-FIT-02)
    plat = Platform(budget=2)
    assert plat.render("everyday", Frame(1, (0.1, 0.2)), deadline=4) is None
    assert plat.trace == ["inhibited"]
    ok("REQ-FIT-02", "inhibit_without_valid_profile")

    # 2. Install valid profile; reject corrupt profile and retain prior profile atomically (REQ-FIT-02)
    p1 = FittingProfile.create(version=1, gain=2.0, ceiling=0.8)
    assert plat.install_profile(p1) is True
    bad_crc = replace(FittingProfile.create(version=2, gain=3.0, ceiling=0.8), checksum="0" * 64)
    assert plat.install_profile(bad_crc) is False
    assert plat.profile == p1
    ok("REQ-FIT-02", "reject_corrupt_profile_atomic_retain")

    bad_gain = FittingProfile.create(version=2, gain=float("nan"), ceiling=0.8)
    assert plat.install_profile(bad_gain) is False
    assert plat.profile == p1
    ok("REQ-FIT-02", "reject_nonfinite_profile_rollback")

    # 3. Everyday bypass mode with personal compensation active (REQ-VOICE-01)
    out_ev = plat.render("everyday", Frame(2, (0.1, -0.2)), deadline=4)
    assert out_ev is not None and out_ev.samples == (0.2, -0.4) and plat.trace == ["compensate", "limit"]
    ok("REQ-VOICE-01", "everyday_bypass_with_compensation")

    # 4. Register MVDR, DNN, and a 3rd provider without modifying compensation/limiter (REQ-MODE-01, REQ-EXT-01)
    plat.register("mvdr", Provider(1, 1, lambda f: Frame(f.sequence, (0.15, 0.15), 3)))
    plat.register("dnn", Provider(1, 2, lambda f: Frame(f.sequence, (0.25, 0.25), 4)))
    plat.register("third", Provider(1, 2, lambda f: Frame(f.sequence, (0.30, 0.30), 4)))

    o_mvdr = plat.render("mvdr", Frame(3, (0.1, 0.1)), deadline=4)
    assert o_mvdr is not None and o_mvdr.sequence == 3 and o_mvdr.samples == (0.3, 0.3)
    ok("REQ-MODE-01", "mvdr_mode_sequence_alignment")

    o_dnn = plat.render("dnn", Frame(4, (0.1, 0.1)), deadline=4)
    assert o_dnn is not None and o_dnn.sequence == 4 and o_dnn.samples == (0.5, 0.5)
    ok("REQ-MODE-01", "dnn_mode_transition_sequence_alignment")

    o_third = plat.render("third", Frame(5, (0.1, 0.1)), deadline=4)
    assert o_third is not None and o_third.samples == (0.6, 0.6) and plat.trace == ["compensate", "limit"]
    ok("REQ-EXT-01", "third_provider_zero_core_changes")

    # 5. Fault injection & fallback checks (REQ-MODE-02)
    fault_providers: dict[str, Callable[[Frame], Frame | None]] = {
        "late": lambda f: Frame(f.sequence, (0.2, 0.2), 5),
        "missing": lambda _: None,
        "stale_seq": lambda f: Frame(f.sequence - 1, (0.2, 0.2), 3),
        "nonfinite": lambda f: Frame(f.sequence, (float("nan"), 0.0), 3),
        "wrong_len": lambda f: Frame(f.sequence, (0.2,), 3),
        "timeout_exc": lambda _: (_ for _ in ()).throw(TimeoutError("NPU deadline")),
        "runtime_exc": lambda _: (_ for _ in ()).throw(RuntimeError("NPU fault")),
    }
    seq = 10
    for key, fn in fault_providers.items():
        plat.register(key, Provider(1, 1, fn))
        ref = Frame(seq, (0.1, 0.1), 0)
        seq += 1
        res = plat.render(key, ref, deadline=4)
        assert res is not None and res.samples == (0.2, 0.2) and plat.trace == ["compensate", "limit"]
        ok("REQ-MODE-02", f"fallback_{key}")

    # Repeated deadline misses enter degraded state and recover cleanly on valid frame
    assert plat.degraded is True
    assert plat.render("mvdr", Frame(seq, (0.1, 0.1)), deadline=4) is not None
    assert plat.degraded is False
    ok("REQ-MODE-02", "repeated_miss_degraded_and_recovery")

    # Out-of-order / duplicate reference frame dropped safely
    assert plat.render("everyday", Frame(seq, (0.1, 0.1)), deadline=4) is None
    assert plat.trace == ["stale_dropped"]
    ok("REQ-MODE-02", "out_of_order_frame_dropped")

    # Unknown provider key falls back cleanly to everyday reference
    seq += 1
    unk = plat.render("unknown_provider", Frame(seq, (0.1, 0.1)), deadline=4)
    assert unk is not None and unk.samples == (0.2, 0.2)
    ok("REQ-MODE-02", "unknown_provider_fallback")

    # 6. Hard output ceiling clamping & non-finite protection (REQ-SAFE-01)
    seq += 1
    clamped = plat.render("everyday", Frame(seq, (0.9, -0.9)), deadline=4)
    assert clamped is not None and clamped.samples == (0.8, -0.8)
    ok("REQ-SAFE-01", "hard_output_ceiling_clamping")

    seq += 1
    nan_safe = plat.render("everyday", Frame(seq, (float("inf"), float("-inf"))), deadline=4)
    assert nan_safe is not None and nan_safe.samples == (0.0, 0.0)
    ok("REQ-SAFE-01", "nonfinite_output_muted")

    # 7. Admission rejections (REQ-EXT-02)
    for label, key, prov in (
        ("reject_incompatible_version", "bad_ver", Provider(2, 1, lambda f: f)),
        ("reject_over_budget", "over_budget", Provider(1, 3, lambda f: f)),
        ("reject_duplicate_key", "mvdr", Provider(1, 1, lambda f: f)),
        ("reject_reserved_everyday", "everyday", Provider(1, 1, lambda f: f)),
    ):
        try:
            plat.register(key, prov)
        except ValueError:
            ok("REQ-EXT-02", label)
        else:
            raise AssertionError(f"Expected admission rejection for {label}")

    return {
        "passed": passed,
        "total_passed": len(passed),
        "by_requirement": results_by_req,
        "scope": "Deterministic software interface, fitting-integrity, fallback, and safety-limiter checks only. Does not verify acoustic quality, clinical audiological outcomes, or real-time hardware timing.",
    }


if __name__ == "__main__":
    print(json.dumps(exercise(), indent=2))
