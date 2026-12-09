#!/usr/bin/env python3
"""Read one engine arm against another (#3352; the 2.10 plan's Phase 0, §0.1 and 0C).

    engine_arms.py compare PLAN.json --reference ARM_DIR --candidate ARM_DIR --scores SCORES.jsonl \
        --speed-bar R --validity-margin M --out READING.json
    engine_arms.py streams PLAN.json --single ARM_DIR --multi ARM_DIR \
        --throughput-bar R --latency-bar R --out READING.json

``engine_gates.py`` reads one fixed question, TensorFold over Ollama, and stays as it was: it is the 2.3
pre-registration's reader. This reads the questions Phase 0 asks, on arms ``engine_replay.py`` recorded
from one plan.

**``compare``:** a candidate recipe against a reference recipe, call by call over the plan's held-out
order. The rules are ``engine_gates``':
- the denominator is every planned call, and a call that failed or never ran enters at its deadline;
- a pair where either call had a prompt-cache hit is left out of the speed median;
- a 95% interval resamples envelopes with all their generations, and a group with fewer than
  ``MIN_ENVELOPES`` envelopes is unbounded.

Speed is the median wall-clock ratio, candidate over reference, against ``--speed-bar``, with
truncation no higher than the reference's. Validity is read paired, on the same envelopes: the
**net loss** (envelopes the reference passed and the candidate failed, less the reverse) is at most
``max(1, ⌊margin · n⌋)``, overall and in each seam, so a small seam isn't failed by one flip (#3340).
Each arm's engine identity, recorded at its start, is named in the reading, and the cache-free pairs'
90th-percentile ratio (``p90_ratio``) beside the median: the tail against a reference on another recipe,
which a streams reading refuses as two engines.

**``streams``:** an arm at N streams against the same calls at one stream:
- **aggregate throughput:** completion tokens over the arm's span, ``max(t_end_s) - min(t_start_s)``, the
  N-stream arm's against the one-stream arm's, against ``--throughput-bar``;
- **each call's latency:** its wall-clock at N streams over the same call's at one, the median against
  ``--latency-bar``, with the 90th percentile and the time-to-first-token ratio beside it;
- **fairness:** each stream's share of the completion tokens.

Two arms recorded on different engines (their identities, #3340) are refused: a streams reading
compares one engine at two stream counts.

**``tuning``:** a tuning round across two arms: ``compare``'s paired readings over the envelopes both
ran in ``round<N>``, with no gate. **``drift``:** one arm's panel, start against end, by
``engine_gates.drift``'s rule.

Every bar is an argument and none has a default. The bars are the pre-registration's (the plan's §0.7,
deliverables 12 and 13), written before the run, never this script's.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import random
import statistics
import sys
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_spec = importlib.util.spec_from_file_location(
    "engine_gates", Path(__file__).with_name("engine_gates.py")
)
assert _spec is not None and _spec.loader is not None
eg = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(eg)

rows, DEADLINE_S, RESAMPLES, BOOT_SEED, MIN_ENVELOPES = (
    eg.rows,
    eg.DEADLINE_S,
    eg.RESAMPLES,
    eg.BOOT_SEED,
    eg.MIN_ENVELOPES,
)


#: Two calls whose run clocks began within this many seconds are one run's: ``started_at`` is
#: whole seconds, and a resume can't follow a run's start that closely.
SAME_RUN_S = 2.0


def _wall(row: dict | None) -> float:
    return DEADLINE_S if row is None or row.get("error") else float(row["wall_s"])


def _cached(*calls: dict | None) -> bool:
    return any(c and not c.get("error") and c.get("cached_tokens") for c in calls)


def _truncated(row: dict | None) -> bool:
    return bool(row) and row.get("finish") == "length"


def _runaway(row: dict | None) -> bool:
    """Runaway thinking (SIP-0111 §4): a reply cut at its cap with every token spent on thinking,
    so nothing was answered. An engine that reports no reasoning count reads as not runaway."""
    if not _truncated(row):
        return False
    reasoning = row.get("reasoning_tokens")
    return reasoning is not None and reasoning == row.get("completion_tokens")


def pairs(
    plan: dict, ref: dict, cand: dict, verdicts: dict[tuple, str], ref_arm: str, cand_arm: str
) -> list[dict]:
    """One record per planned (envelope, generation): both arms' wall-clock, finish and verdict."""
    meta = {m["envelope_id"]: m for m in plan["held_out"]}
    seeds = {int(g): s for g, s in plan["seeds"].items()}
    out = []
    for eid, g in plan["order"]:
        key = (eid, seeds[g])
        r, c = ref.get(key), cand.get(key)
        out.append(
            {
                **{k: meta[eid][k] for k in ("envelope_id", "task_type", "seam", "stack")},
                "generation": g,
                "ratio": _wall(c) / _wall(r),
                "cache_hit": _cached(r, c),
                "ref_truncated": _truncated(r),
                "cand_truncated": _truncated(c),
                "ref_runaway": _runaway(r),
                "cand_runaway": _runaway(c),
                "ref_pass": verdicts.get((ref_arm, *key)) == "pass",
                "cand_pass": verdicts.get((cand_arm, *key)) == "pass",
            }
        )
    return out


def _rate(ps: list[dict], field: str) -> float:
    return sum(p[field] for p in ps) / len(ps) if ps else float("nan")


def _readings(ps: list[dict]) -> dict[str, float]:
    primary = [p["ratio"] for p in ps if not p["cache_hit"]]
    return {
        "median_ratio": statistics.median(primary) if primary else float("nan"),
        "truncation_diff": _rate(ps, "cand_truncated") - _rate(ps, "ref_truncated"),
        "pass_diff": _rate(ps, "cand_pass") - _rate(ps, "ref_pass"),
    }


def interval(ps: list[dict], resamples: int = RESAMPLES, seed: int = BOOT_SEED) -> dict[str, list]:
    """95% intervals of each reading, resampling envelopes with all their generations."""
    by_env: dict[str, list[dict]] = defaultdict(list)
    for p in ps:
        by_env[p["envelope_id"]].append(p)
    envs = sorted(by_env)
    rng = random.Random(seed)
    draws: dict[str, list[float]] = defaultdict(list)
    for _ in range(resamples):
        sample = [p for e in rng.choices(envs, k=len(envs)) for p in by_env[e]]
        for k, v in _readings(sample).items():
            if v == v:
                draws[k].append(v)
    out = {}
    for k, vs in draws.items():
        vs.sort()
        out[k] = [vs[int(0.025 * (len(vs) - 1))], vs[int(0.975 * (len(vs) - 1))]]
    return out


def net_loss(ps: list[dict]) -> int:
    """Validity read paired (#3340; the parallel-2 pre-registration's §5): the envelopes the
    reference passed and the candidate failed, less the reverse, on the same envelopes."""
    return sum(p["ref_pass"] and not p["cand_pass"] for p in ps) - sum(
        p["cand_pass"] and not p["ref_pass"] for p in ps
    )


def allowed_loss(n: int, margin: float) -> int:
    """The net loss a group of ``n`` may carry: ``margin`` of it, and never fewer than one, so a
    small group isn't failed by a single flip."""
    return max(1, int(margin * n))


def gate(ps: list[dict], speed_bar: float, margin: float, resamples: int = RESAMPLES) -> dict:
    """One group's readings and verdicts: observed, and bounded where the interval allows."""
    point = _readings(ps)
    envelopes = len({p["envelope_id"] for p in ps})
    timed = point["median_ratio"] == point["median_ratio"]
    # The tail of the paired ratio (the parallel-2 pre-registration's C2-against-R1 bar): two
    # recipes' arms compared call by call, which a streams reading refuses as two engines.
    tail = _p90([p["ratio"] for p in ps if not p["cache_hit"]])
    reading: dict[str, Any] = {
        "envelopes": envelopes,
        "calls": len(ps),
        "cache_hits": sum(p["cache_hit"] for p in ps),
        **point,
        "median_ratio": point["median_ratio"] if timed else None,
        "p90_ratio": tail,
        "reference_pass_rate": _rate(ps, "ref_pass"),
        "candidate_pass_rate": _rate(ps, "cand_pass"),
        # Counts, beside the rates: the selection guide (SIP-0111 §9a item 6) asks for a
        # candidate's truncations and thinking runaways to be no higher than the reference's.
        "truncated": {
            "reference": sum(p["ref_truncated"] for p in ps),
            "candidate": sum(p["cand_truncated"] for p in ps),
        },
        "runaway": {
            "reference": sum(p["ref_runaway"] for p in ps),
            "candidate": sum(p["cand_runaway"] for p in ps),
        },
        "speed_observed": timed
        and point["median_ratio"] <= speed_bar
        and point["truncation_diff"] <= 0,
        "net_loss": net_loss(ps),
        "allowed_loss": allowed_loss(len(ps), margin),
        "validity_observed": net_loss(ps) <= allowed_loss(len(ps), margin),
    }
    if envelopes < MIN_ENVELOPES:
        return reading | {"bounded": False}
    ci = interval(ps, resamples)
    return reading | {
        "bounded": True,
        "interval": ci,
        "speed_bounded": "median_ratio" in ci
        and ci["median_ratio"][1] <= speed_bar
        and ci["truncation_diff"][1] <= 0,
        "validity_bounded": ci["pass_diff"][0] >= -margin,
    }


def compare(
    plan: dict,
    reference: Path,
    candidate: Path,
    scores: list[dict],
    speed_bar: float,
    margin: float,
    resamples: int = RESAMPLES,
) -> dict:
    if reference.name == candidate.name:
        raise SystemExit(
            f"both arms are named {reference.name}: the scores can't tell their answers apart"
        )
    verdicts = {
        (r["arm"], r["envelope_id"], r["seed"]): r["verdict"]
        for r in scores
        if r.get("part") == "held-out"
    }
    ref_rows, cand_rows = rows(reference / "held-out"), rows(candidate / "held-out")
    ps = pairs(plan, ref_rows, cand_rows, verdicts, reference.name, candidate.name)
    by_seam = {
        s: gate([p for p in ps if p["seam"] == s], speed_bar, margin, resamples)
        for s in sorted({p["seam"] for p in ps})
    }
    overall = gate(ps, speed_bar, margin, resamples)
    return {
        "plan_sha256": plan.get("sha256"),
        "reference": reference.name,
        "candidate": candidate.name,
        "reference_engine": identity(reference),
        "candidate_engine": identity(candidate),
        "bars": {"speed": speed_bar, "validity_margin": margin},
        "overall": overall,
        "by_seam": by_seam,
        # A planned call an arm never ran enters every reading at its deadline and as a fail; its
        # count is said, so an arm short of its plan isn't read as a slow, failing one. ``runs``
        # above one is a resumed arm.
        "not_run": {
            "reference": sum(1 for k in _planned(plan) if k not in ref_rows),
            "candidate": sum(1 for k in _planned(plan) if k not in cand_rows),
        },
        "runs": {"reference": len(_sessions(ref_rows)), "candidate": len(_sessions(cand_rows))},
        "throughput": throughput(ref_rows, cand_rows),
        "drafting": {"reference": drafting(ref_rows), "candidate": drafting(cand_rows)},
        "speed_gate": overall["speed_observed"],
        "validity_gate": overall["validity_observed"]
        and all(g["validity_observed"] for g in by_seam.values()),
    }


def identity(arm: Path, part: str = "held-out") -> dict | None:
    """The engine's identity the arm recorded at the start of ``part`` (#3340), or ``None`` for an
    arm recorded before it, or on an engine that records none."""
    manifest = arm / part / "manifest.json"
    if not manifest.exists():
        return None
    return (json.loads(manifest.read_text()).get("settings") or {}).get("engine_identity")


def _sessions(arm: dict) -> list[list[dict]]:
    """The arm's timed rows, grouped by the run that sent them. A call's ``t_start_s`` and
    ``t_end_s`` are on its own run's clock, which starts again when an arm is resumed, so two runs'
    times can't be subtracted. A run is known by where its clock began: the call's ``started_at``
    less its ``t_start_s``, the same for every call of one run to within a second or two."""
    timed = [r for r in arm.values() if "t_start_s" in r and "t_end_s" in r]
    if not all(r.get("started_at") for r in timed):
        return [timed] if timed else []  # rows from before the stamp: one run, as they were read

    def origin(r: dict) -> float:
        stamp = datetime.strptime(r["started_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
        return stamp.timestamp() - r["t_start_s"]

    out: list[list[dict]] = []
    first = None
    for r in sorted(timed, key=origin):
        if first is None or origin(r) - first > SAME_RUN_S:
            out.append([])
            first = origin(r)
        out[-1].append(r)
    return out


def _span(arm: dict) -> float:
    """The time the arm spent sending: each run's last end less its first start, summed over its
    runs, so a resumed arm's idle gap and its restarted clock are both left out."""
    sessions = _sessions(arm)
    if not sessions:
        return sum(_wall(r) for r in arm.values())
    return sum(
        max(r["t_end_s"] for r in run) - min(r["t_start_s"] for r in run) for run in sessions
    )


def _tokens(arm: dict) -> int:
    return sum(int(r.get("completion_tokens") or 0) for r in arm.values() if not r.get("error"))


def _p90(values: list[float]) -> float | None:
    if not values:
        return None
    values = sorted(values)
    return values[min(len(values) - 1, int(0.9 * len(values)))]


def _planned(plan: dict) -> list[tuple[str, int]]:
    seeds = {int(g): s for g, s in plan["seeds"].items()}
    return [(eid, seeds[g]) for eid, g in plan["order"]]


def throughput(reference: dict, candidate: dict) -> dict[str, float | None]:
    """Each arm's completion tokens over its span, and the candidate's over the reference's: two
    engines' aggregate rates at one stream count, which a streams reading refuses (the 2.10 Phase 0
    engine comparison). A reading, not a gate: the bands are the pre-registration's."""
    ref = _tokens(reference) / _span(reference) if _span(reference) else None
    cand = _tokens(candidate) / _span(candidate) if _span(candidate) else None
    return {
        "reference_tokens_per_s": ref,
        "candidate_tokens_per_s": cand,
        "ratio": cand / ref if ref and cand else None,
    }


def drafting(arm: dict) -> dict[str, Any]:
    """The engine's own account of its drafting, over the arm's calls that carry one: the share of
    drafted tokens accepted, and the medians of tokens a round and decode milliseconds a round. A
    speed gap reads as fewer tokens a round or a dearer round; the two have different remedies."""
    calls = [
        (r, r["drafting"])
        for r in arm.values()
        if not r.get("error")
        and (r.get("drafting") or {}).get("rounds")
        and r.get("completion_tokens")
    ]
    drafted = sum(int(d.get("drafted") or 0) for _, d in calls)
    timed = [d["decode_s"] * 1000 / d["rounds"] for _, d in calls if d.get("decode_s") is not None]
    return {
        "calls": len(calls),
        "of": len(arm),
        "accepted_share": sum(int(d.get("accepted") or 0) for _, d in calls) / drafted
        if drafted
        else None,
        "median_tokens_per_round": statistics.median(
            r["completion_tokens"] / d["rounds"] for r, d in calls
        )
        if calls
        else None,
        "median_ms_per_round": statistics.median(timed) if timed else None,
    }


def streams(
    plan: dict, single: Path, multi: Path, throughput_bar: float, latency_bar: float
) -> dict:
    engines = identity(single), identity(multi)
    if engines[0] is not None and engines[1] is not None and engines[0] != engines[1]:
        raise SystemExit(
            f"{single.name} and {multi.name} ran on different engines "
            f"({engines[0]['recipe']}, {engines[1]['recipe']}): a streams reading compares one "
            "engine at two stream counts"
        )
    one, many = rows(single / "held-out"), rows(multi / "held-out")
    seeds = {int(g): s for g, s in plan["seeds"].items()}
    keys = [(eid, seeds[g]) for eid, g in plan["order"]]
    missing = [k for k in keys if k not in many]
    paired = [k for k in keys if k in one and k in many and not one[k].get("error")]
    latency = [_wall(many[k]) / _wall(one[k]) for k in paired]
    ttft = [
        many[k]["ttft_s"] / one[k]["ttft_s"]
        for k in paired
        if not many[k].get("error") and many[k].get("ttft_s") and one[k].get("ttft_s")
    ]
    one_tps = _tokens(one) / _span(one) if _span(one) else None
    many_tps = _tokens(many) / _span(many) if _span(many) else None
    gain = many_tps / one_tps if one_tps and many_tps else None
    by_stream: dict[int, int] = defaultdict(int)
    for r in many.values():
        if not r.get("error"):
            by_stream[int(r.get("stream") or 1)] += int(r.get("completion_tokens") or 0)
    total = sum(by_stream.values())
    median_latency = statistics.median(latency) if latency else None
    return {
        "plan_sha256": plan.get("sha256"),
        "single": single.name,
        "multi": multi.name,
        "engine": engines[1] or engines[0],
        "streams": max((int(r.get("streams") or 1) for r in many.values()), default=1),
        "bars": {"throughput": throughput_bar, "latency": latency_bar},
        "calls": len(keys),
        "not_run_or_failed": len(missing) + sum(1 for r in many.values() if r.get("error")),
        "runs": {"single": len(_sessions(one)), "multi": len(_sessions(many))},
        "single_tokens_per_s": one_tps,
        "multi_tokens_per_s": many_tps,
        "throughput_gain": gain,
        "median_latency_ratio": median_latency,
        "p90_latency_ratio": _p90(latency),
        "median_ttft_ratio": statistics.median(ttft) if ttft else None,
        "token_share_by_stream": {s: n / total for s, n in sorted(by_stream.items())}
        if total
        else {},
        "throughput_gate": gain is not None and gain >= throughput_bar,
        "latency_gate": median_latency is not None and median_latency <= latency_bar,
    }


def tuning(reference: Path, candidate: Path, round_no: int, scores: list[dict]) -> dict:
    """A tuning round read across two arms (the engine comparison's tuning stage): ``compare``'s
    paired readings over the envelopes both arms ran in ``round<N>``. No gate: the choice among
    variants and the stop are the pre-registration's. An envelope only one arm ran is named, and
    validity is read only when every pair was scored, so an unscored arm never reads as failing."""
    if reference.name == candidate.name:
        raise SystemExit(
            f"both arms are named {reference.name}: the scores can't tell their answers apart"
        )
    folder = f"round{round_no}"
    ref, cand = rows(reference / folder), rows(candidate / folder)
    both = sorted(set(ref) & set(cand))
    if not both:
        raise SystemExit(f"no envelope ran in both arms' {folder}: nothing to pair")
    verdicts = {
        (r["arm"], r["envelope_id"], r["seed"]): r["verdict"]
        for r in scores
        if r.get("part") == folder
    }
    ps, unscored = [], 0
    for key in both:
        r, c = ref[key], cand[key]
        rv, cv = verdicts.get((reference.name, *key)), verdicts.get((candidate.name, *key))
        unscored += rv is None or cv is None
        ps.append(
            {
                "envelope_id": key[0],
                "seam": r.get("seam"),
                "ratio": _wall(c) / _wall(r),
                "cache_hit": _cached(r, c),
                "ref_truncated": _truncated(r),
                "cand_truncated": _truncated(c),
                "ref_runaway": _runaway(r),
                "cand_runaway": _runaway(c),
                "ref_pass": rv == "pass",
                "cand_pass": cv == "pass",
            }
        )
    point = _readings(ps)
    timed = point["median_ratio"] == point["median_ratio"]
    ttft = [
        cand[k]["ttft_s"] / ref[k]["ttft_s"]
        for k in both
        if not ref[k].get("error")
        and not cand[k].get("error")
        and ref[k].get("ttft_s")
        and cand[k].get("ttft_s")
    ]
    scored = unscored == 0
    return {
        "round": round_no,
        "reference": reference.name,
        "candidate": candidate.name,
        "reference_engine": identity(reference, folder),
        "candidate_engine": identity(candidate, folder),
        "pairs": len(ps),
        "only_reference": sorted(k[0] for k in set(ref) - set(cand)),
        "only_candidate": sorted(k[0] for k in set(cand) - set(ref)),
        "cache_hits": sum(p["cache_hit"] for p in ps),
        "failed": {
            "reference": sum(bool(ref[k].get("error")) for k in both),
            "candidate": sum(bool(cand[k].get("error")) for k in both),
        },
        "median_ratio": point["median_ratio"] if timed else None,
        "ratios": {p["envelope_id"]: p["ratio"] for p in ps},
        "median_ttft_ratio": statistics.median(ttft) if ttft else None,
        "truncated": {
            "reference": sum(p["ref_truncated"] for p in ps),
            "candidate": sum(p["cand_truncated"] for p in ps),
        },
        "runaway": {
            "reference": sum(p["ref_runaway"] for p in ps),
            "candidate": sum(p["cand_runaway"] for p in ps),
        },
        "by_seam": {
            seam: {
                "pairs": len(group),
                "net_loss": net_loss(group) if scored else None,
                "truncated": {
                    "reference": sum(p["ref_truncated"] for p in group),
                    "candidate": sum(p["cand_truncated"] for p in group),
                },
                "runaway": {
                    "reference": sum(p["ref_runaway"] for p in group),
                    "candidate": sum(p["cand_runaway"] for p in group),
                },
            }
            for seam in sorted({str(p["seam"]) for p in ps})
            for group in [[p for p in ps if str(p["seam"]) == seam]]
        },
        "unscored_pairs": unscored,
        "passed": {
            "reference": sum(p["ref_pass"] for p in ps),
            "candidate": sum(p["cand_pass"] for p in ps),
        }
        if scored
        else None,
        "net_loss": net_loss(ps) if scored else None,
        "drafting": {
            "reference": drafting({k: ref[k] for k in both}),
            "candidate": drafting({k: cand[k] for k in both}),
        },
    }


def panel_drift(start: Path, end: Path) -> dict:
    """One arm's drift panel, start against end, by the gates' own rule (``engine_gates.drift``):
    all but one reply identical, and the median wall-clock change within a tenth. The two folders
    are named, since a 2-stream arm's one-stream panels are recorded under a directory of their own."""
    first, last = rows(start), rows(end)
    for folder, read in ((start, first), (end, last)):
        if not read:
            raise SystemExit(f"{folder} holds no panel calls")
    return {
        "start": str(start),
        "end": str(end),
        "only_start": len(set(first) - set(last)),
        "only_end": len(set(last) - set(first)),
        **eg.drift(first, last),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("compare")
    c.add_argument("plan", type=Path)
    c.add_argument("--reference", type=Path, required=True)
    c.add_argument("--candidate", type=Path, required=True)
    c.add_argument("--scores", type=Path, required=True)
    c.add_argument("--speed-bar", type=float, required=True)
    c.add_argument("--validity-margin", type=float, required=True)
    c.add_argument("--out", type=Path, required=True)
    s = sub.add_parser("streams")
    s.add_argument("plan", type=Path)
    s.add_argument("--single", type=Path, required=True)
    s.add_argument("--multi", type=Path, required=True)
    s.add_argument("--throughput-bar", type=float, required=True)
    s.add_argument("--latency-bar", type=float, required=True)
    s.add_argument("--out", type=Path, required=True)
    t = sub.add_parser("tuning")
    t.add_argument("--reference", type=Path, required=True)
    t.add_argument("--candidate", type=Path, required=True)
    t.add_argument("--round", type=int, required=True)
    t.add_argument("--scores", type=Path, required=True)
    t.add_argument("--out", type=Path, required=True)
    d = sub.add_parser("drift")
    d.add_argument("--start", type=Path, required=True, help="the arm's panel-start folder")
    d.add_argument("--end", type=Path, required=True, help="the arm's panel-end folder")
    d.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)
    if args.cmd == "drift":
        reading = panel_drift(args.start, args.end)
        args.out.write_text(json.dumps(reading, indent=2))
        print(
            json.dumps(
                {
                    k: reading[k]
                    for k in ("calls", "identical", "median_wall_change", "within_guide")
                }
            )
        )
        return 0
    if args.cmd == "tuning":
        scores = [json.loads(line) for line in args.scores.read_text().splitlines() if line.strip()]
        reading = tuning(args.reference, args.candidate, args.round, scores)
        args.out.write_text(json.dumps(reading, indent=2))
        print(json.dumps({k: reading[k] for k in ("pairs", "median_ratio", "net_loss")}))
        return 0
    plan = json.loads(args.plan.read_text())
    if args.cmd == "compare":
        scores = [json.loads(line) for line in args.scores.read_text().splitlines() if line.strip()]
        reading = compare(
            plan,
            args.reference,
            args.candidate,
            scores,
            args.speed_bar,
            args.validity_margin,
        )
        summary = {k: reading[k] for k in ("speed_gate", "validity_gate")}
    else:
        reading = streams(plan, args.single, args.multi, args.throughput_bar, args.latency_bar)
        summary = {k: reading[k] for k in ("throughput_gain", "median_latency_ratio")}
    args.out.write_text(json.dumps(reading, indent=2))
    print(json.dumps(summary))
    return 0


if __name__ == "__main__":
    sys.exit(main())
