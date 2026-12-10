"""Reading one engine arm against another (#3352; the 2.10 plan's Phase 0).

What bug would these catch?
- The parallel-2 recipe qualified against the single-stream one on a reading that drops failed calls,
  counts a prompt-cache hit as speed, or lets validity fall past the pre-registered margin.
- A 2-stream arm credited with throughput it didn't have: tokens over summed wall-clock rather than the
  arm's span, or a call that never ran left out of the denominator.
- A bar defaulted in the script instead of taken from the pre-registration.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location("engine_arms", ROOT / "scripts/dev/engine_arms.py")
ea = importlib.util.module_from_spec(_spec)
sys.modules["engine_arms"] = ea
_spec.loader.exec_module(ea)

pytestmark = pytest.mark.domain_cli


def _plan(envelopes: list[str], seam: str = "build_authoring") -> dict:
    return {
        "sha256": "p",
        "held_out": [
            {"envelope_id": e, "task_type": "qa.test", "seam": seam, "stack": "react"}
            for e in envelopes
        ],
        "order": [[e, 1] for e in envelopes],
        "seeds": {"1": 1001},
    }


def _arm(tmp_path: Path, name: str, calls: dict[str, dict]) -> Path:
    folder = tmp_path / name / "held-out"
    folder.mkdir(parents=True)
    (folder / "summary.jsonl").write_text(
        "".join(json.dumps({"envelope_id": e, "seed": 1001, **c}) + "\n" for e, c in calls.items())
    )
    return tmp_path / name


def _scores(arm: str, passed: dict[str, bool]) -> list[dict]:
    return [
        {
            "arm": arm,
            "envelope_id": e,
            "seed": 1001,
            "part": "held-out",
            "verdict": "pass" if p else "fail",
        }
        for e, p in passed.items()
    ]


def test_a_candidate_slower_than_its_bar_fails_speed_and_a_cache_hit_is_left_out(tmp_path):
    envs = ["a", "b", "c"]
    ref = _arm(tmp_path, "tensorfold-qwen27b-nvfp4", {e: {"wall_s": 10.0} for e in envs})
    cand = _arm(
        tmp_path,
        "tensorfold-qwen27b-nvfp4-parallel2",
        {"a": {"wall_s": 11.0}, "b": {"wall_s": 12.0}, "c": {"wall_s": 1.0, "cached_tokens": 900}},
    )
    passed = dict.fromkeys(envs, True)
    scores = _scores(ref.name, passed) + _scores(cand.name, passed)

    reading = ea.compare(_plan(envs), ref, cand, scores, speed_bar=1.05, margin=0.0, resamples=50)

    assert reading["overall"]["median_ratio"] == pytest.approx(1.15)
    assert reading["overall"]["cache_hits"] == 1
    assert reading["speed_gate"] is False and reading["validity_gate"] is True


@pytest.mark.parametrize(
    ("candidate_passes", "margin", "valid"),
    [(4, 0.25, True), (3, 0.25, False), (5, 0.0, True)],
    ids=["one-drop-within-the-margin", "two-drops-past-it", "no-drop-no-margin"],
)
def test_validity_holds_within_the_pre_registered_margin_and_a_failed_call_is_a_fail(
    tmp_path, candidate_passes, margin, valid
):
    """A call the candidate never answered enters at its deadline and as a failure, never left out."""
    envs = ["a", "b", "c", "d", "e"]
    ref = _arm(tmp_path, "ref", {e: {"wall_s": 10.0} for e in envs})
    cand_calls = {e: {"wall_s": 10.0} for e in envs[:candidate_passes]}
    cand = _arm(tmp_path, "cand", cand_calls)
    scores = _scores("ref", dict.fromkeys(envs, True)) + _scores(
        "cand", dict.fromkeys(envs[:candidate_passes], True)
    )

    reading = ea.compare(
        _plan(envs), ref, cand, scores, speed_bar=10.0, margin=margin, resamples=50
    )

    assert reading["validity_gate"] is valid
    assert reading["overall"]["calls"] == len(envs)
    ratios = [
        p["ratio"]
        for p in ea.pairs(
            _plan(envs), ea.rows(ref / "held-out"), ea.rows(cand / "held-out"), {}, "ref", "cand"
        )
    ]
    assert ratios.count(ea.DEADLINE_S / 10.0) == len(envs) - candidate_passes


def test_two_arms_under_one_name_are_refused(tmp_path):
    a = _arm(tmp_path / "x", "same", {"a": {"wall_s": 1.0}})
    b = _arm(tmp_path / "y", "same", {"a": {"wall_s": 1.0}})
    with pytest.raises(SystemExit, match="both arms are named same"):
        ea.compare(_plan(["a"]), a, b, [], speed_bar=1.0, margin=0.0)


def test_two_streams_are_read_over_the_arms_span_and_each_call_against_its_single_stream_self(
    tmp_path,
):
    """The 1-stream arm ran four 10 s calls back to back; the 2-stream arm ran them two at a time,
    each 14 s. Bug caught: throughput read over summed wall-clock (no gain) instead of the span."""
    envs = ["a", "b", "c", "d"]
    single = _arm(
        tmp_path,
        "one",
        {
            e: {
                "wall_s": 10.0,
                "ttft_s": 1.0,
                "completion_tokens": 100,
                "t_start_s": 10 * i,
                "t_end_s": 10 * i + 10,
            }
            for i, e in enumerate(envs)
        },
    )
    multi = _arm(
        tmp_path,
        "one-streams2",
        {
            e: {
                "wall_s": 14.0,
                "ttft_s": 2.0,
                "completion_tokens": 100,
                "stream": 1 + i % 2,
                "streams": 2,
                "t_start_s": 14 * (i // 2),
                "t_end_s": 14 * (i // 2) + 14,
            }
            for i, e in enumerate(envs)
        },
    )

    reading = ea.streams(_plan(envs), single, multi, throughput_bar=1.3, latency_bar=1.5)

    assert reading["throughput_gain"] == pytest.approx(40 / 28)
    assert reading["median_latency_ratio"] == pytest.approx(1.4)
    assert reading["median_ttft_ratio"] == pytest.approx(2.0)
    assert reading["token_share_by_stream"] == {1: 0.5, 2: 0.5}
    assert reading["throughput_gate"] is True and reading["latency_gate"] is True


def test_a_call_the_multi_stream_arm_never_ran_is_counted_and_every_bar_is_required(tmp_path):
    envs = ["a", "b"]
    single = _arm(tmp_path, "one", {e: {"wall_s": 5.0, "completion_tokens": 50} for e in envs})
    multi = _arm(
        tmp_path, "one-streams2", {"a": {"wall_s": 5.0, "completion_tokens": 50, "streams": 2}}
    )

    reading = ea.streams(_plan(envs), single, multi, throughput_bar=1.0, latency_bar=2.0)

    assert reading["not_run_or_failed"] == 1
    with pytest.raises(SystemExit):
        ea.main(["streams", "plan.json", "--single", "x", "--multi", "y", "--out", "o.json"])


def test_validity_is_read_paired_so_a_gain_offsets_a_loss_and_one_flip_in_a_small_seam_passes(
    tmp_path,
):
    """#3340, the pre-registration's §5. Bug caught: a rate margin failing a 10-envelope seam on
    one flip, or a candidate that lost one envelope and gained another read as a loss."""
    envs = [f"e{i}" for i in range(10)]
    ref = _arm(tmp_path, "ref", {e: {"wall_s": 1.0} for e in envs})
    cand = _arm(tmp_path, "cand", {e: {"wall_s": 1.0} for e in envs})
    ref_passed = dict.fromkeys(envs, True) | {"e9": False}
    cand_passed = dict.fromkeys(envs, True) | {"e0": False}  # lost e0, gained e9
    scores = _scores("ref", ref_passed) + _scores("cand", cand_passed)

    reading = ea.compare(_plan(envs), ref, cand, scores, speed_bar=2.0, margin=0.05, resamples=50)

    assert reading["overall"]["net_loss"] == 0
    assert reading["overall"]["allowed_loss"] == 1
    assert reading["validity_gate"] is True

    cand_lost_two = dict.fromkeys(envs, True) | {"e0": False, "e1": False}
    scores = _scores("ref", dict.fromkeys(envs, True)) + _scores("cand", cand_lost_two)
    reading = ea.compare(_plan(envs), ref, cand, scores, speed_bar=2.0, margin=0.05, resamples=50)
    assert reading["overall"]["net_loss"] == 2 and reading["validity_gate"] is False


def test_a_streams_reading_of_two_arms_on_different_engines_is_refused(tmp_path):
    """#3340. Bug caught: a 2-stream arm on one recipe read against a 1-stream arm on another, so
    the throughput gain measured the recipe change, not the second stream."""
    single = _arm(tmp_path, "one", {"a": {"wall_s": 1.0, "completion_tokens": 10}})
    multi = _arm(tmp_path, "one-streams2", {"a": {"wall_s": 1.0, "completion_tokens": 10}})
    for arm, recipe in (
        (single, "qwen27b-nvfp4.yaml"),
        (multi, "candidates/qwen27b-nvfp4-parallel2.yaml"),
    ):
        (arm / "held-out" / "manifest.json").write_text(
            json.dumps(
                {"settings": {"engine_identity": {"recipe": recipe, "command_line": [recipe]}}}
            )
        )

    with pytest.raises(SystemExit, match="ran on different engines"):
        ea.streams(_plan(["a"]), single, multi, throughput_bar=1.0, latency_bar=2.0)


def test_compare_reads_the_tail_of_the_paired_ratio_across_two_recipes(tmp_path):
    """The parallel-2 pre-registration's C2-against-R1 p90. Bug caught: the tail read from a
    streams reading, which refuses two recipes' arms, so the bar couldn't be taken at all."""
    envs = [f"e{i}" for i in range(10)]
    ref = _arm(tmp_path, "r1", {e: {"wall_s": 10.0} for e in envs})
    cand = _arm(tmp_path, "c2", {e: {"wall_s": 10.0 + 2 * i} for i, e in enumerate(envs)})

    reading = ea.compare(_plan(envs), ref, cand, [], speed_bar=3.0, margin=0.05, resamples=50)

    assert reading["overall"]["p90_ratio"] == pytest.approx(2.8)


def test_compare_reads_two_engines_drafting_and_their_aggregate_rates(tmp_path):
    """The 2.10 Phase 0 engine comparison (1.3.7 against 0.6.6). Bug caught: a speed gap with no
    account of whether rounds kept fewer tokens or cost more, so tuning aims at the wrong setting;
    or two engines' throughput unreadable, since a streams reading refuses two engines."""
    envs = ["e0", "e1", "e2"]

    def call(i, rounds, accepted, decode_s):
        return {
            "wall_s": decode_s + 0.1,
            "t_start_s": 10.0 * i,
            "t_end_s": 10.0 * i + decode_s,
            "completion_tokens": 400,
            "drafting": {
                "rounds": rounds,
                "drafted": 15 * rounds,
                "accepted": accepted,
                "decode_s": decode_s,
            },
        }

    ref = _arm(tmp_path, "a1", {e: call(i, 47, 352, 4.4) for i, e in enumerate(envs)})
    cand = _arm(tmp_path, "b1", {e: call(i, 64, 336, 5.9) for i, e in enumerate(envs)})

    reading = ea.compare(_plan(envs), ref, cand, [], speed_bar=1.1, margin=0.05, resamples=50)

    a, b = reading["drafting"]["reference"], reading["drafting"]["candidate"]
    assert (a["calls"], a["accepted_share"]) == (3, pytest.approx(352 / 705))
    assert b["median_tokens_per_round"] == pytest.approx(400 / 64)
    assert b["median_ms_per_round"] == pytest.approx(5900 / 64)
    assert reading["throughput"]["reference_tokens_per_s"] == pytest.approx(1200 / 24.4)
    assert reading["throughput"]["ratio"] == pytest.approx(24.4 / 25.9)


def test_an_arm_whose_engine_sends_no_drafting_account_reads_none_not_zero(tmp_path):
    arm = {
        ("e0", 1001): {"wall_s": 3.0, "completion_tokens": 10},
        ("e1", 1001): {"error": "timeout", "wall_s": 1800},
    }

    assert ea.drafting(arm) == {
        "calls": 0,
        "of": 2,
        "accepted_share": None,
        "median_tokens_per_round": None,
        "median_ms_per_round": None,
    }


def _part(tmp_path: Path, arm: str, part: str, calls: dict[str, dict]) -> Path:
    folder = tmp_path / arm / part
    folder.mkdir(parents=True)
    (folder / "summary.jsonl").write_text(
        "".join(json.dumps({"envelope_id": e, "seed": 1001, **c}) + "\n" for e, c in calls.items())
    )
    return tmp_path / arm


def _round_scores(arm: str, passed: dict[str, bool]) -> list[dict]:
    return [dict(s, part="round1") for s in _scores(arm, passed)]


def test_a_tuning_round_is_read_paired_over_what_both_arms_ran_and_names_the_rest(tmp_path):
    """The engine comparison's tuning stage picks a variant, or stops the counted run, on this
    reading. Bugs caught: a cache hit counted as speed; an envelope one arm never ran dropped
    without a word, so two variants are ranked on different envelopes; a failed call left out
    instead of entering at its deadline."""
    ref = _part(
        tmp_path,
        "a",
        "round1",
        {
            "e0": {"wall_s": 10.0, "ttft_s": 1.0, "seam": "repair"},
            "e1": {"wall_s": 10.0, "ttft_s": 1.0, "seam": "repair"},
            "e2": {"wall_s": 10.0, "ttft_s": 1.0, "cached_tokens": 900},
            "e3": {"wall_s": 10.0, "ttft_s": 1.0},
            "only-a": {"wall_s": 10.0},
        },
    )
    cand = _part(
        tmp_path,
        "b",
        "round1",
        {
            "e0": {"wall_s": 12.0, "ttft_s": 2.0, "finish": "length"},
            "e1": {"wall_s": 14.0, "ttft_s": 1.0},
            "e2": {"wall_s": 1.0, "ttft_s": 0.1},
            "e3": {"error": "ReadTimeout", "wall_s": 3.0},
        },
    )
    scores = _round_scores("a", dict.fromkeys(["e0", "e1", "e2", "e3"], True)) + _round_scores(
        "b", {"e0": True, "e1": False, "e2": True, "e3": False}
    )

    reading = ea.tuning(ref, cand, 1, scores)

    assert reading["pairs"] == 4
    assert reading["only_reference"] == ["only-a"] and reading["only_candidate"] == []
    assert reading["cache_hits"] == 1
    # e2's cache hit is left out; e3's failure enters at the deadline: median of 1.2, 1.4, 180.
    assert reading["median_ratio"] == pytest.approx(1.4)
    assert reading["median_ttft_ratio"] == pytest.approx(1.0)  # 2.0, 1.0, 0.1; e3 failed
    assert reading["failed"] == {"reference": 0, "candidate": 1}
    assert reading["truncated"] == {"reference": 0, "candidate": 1}
    assert reading["passed"] == {"reference": 4, "candidate": 2}
    assert reading["net_loss"] == 2


def test_a_tuning_round_nobody_scored_reads_no_validity_and_refuses_what_it_cant_pair(tmp_path):
    """Bug caught: an arm whose answers were never scored reading as failing every envelope, so a
    variant is dropped for losing validity it was never asked about."""
    ref = _part(tmp_path, "a", "round1", {"e0": {"wall_s": 10.0}})
    cand = _part(tmp_path, "b", "round1", {"e0": {"wall_s": 9.0}})

    reading = ea.tuning(ref, cand, 1, _round_scores("a", {"e0": True}))

    assert (reading["unscored_pairs"], reading["passed"], reading["net_loss"]) == (1, None, None)
    assert reading["median_ratio"] == pytest.approx(0.9)
    with pytest.raises(SystemExit, match="nothing to pair"):
        ea.tuning(ref, cand, 2, [])
    with pytest.raises(SystemExit, match="both arms are named"):
        ea.tuning(ref, ref, 1, [])


@pytest.mark.parametrize(
    ("end_walls", "end_shas", "within"),
    [
        ([10.5, 10.5, 10.5], ["s0", "s1", "other"], True),
        ([10.5, 10.5, 10.5], ["s0", "x", "y"], False),
        ([12.0, 12.0, 12.0], ["s0", "s1", "s2"], False),
    ],
    ids=["one reply differs", "two replies differ", "a fifth slower"],
)
def test_an_arms_drift_is_read_from_its_two_panel_folders(tmp_path, end_walls, end_shas, within):
    """The 2-stream arms' one-stream panels live under a directory of their own, so the reader
    takes the two folders. Bug caught: an arm that slowed, or whose replies changed, read as
    steady; or a missing panel read as no drift."""
    arm = _part(
        tmp_path,
        "a",
        "panel-start",
        {f"e{i}": {"wall_s": 10.0, "text_sha": f"s{i}"} for i in range(3)},
    )
    _part(
        tmp_path,
        "a",
        "panel-end",
        {
            f"e{i}": {"wall_s": w, "text_sha": s}
            for i, (w, s) in enumerate(zip(end_walls, end_shas))
        },
    )

    reading = ea.panel_drift(arm / "panel-start", arm / "panel-end")

    assert (reading["calls"], reading["within_guide"]) == (3, within)
    with pytest.raises(SystemExit, match="holds no panel calls"):
        ea.panel_drift(arm / "panel-start", arm / "never-run")


def test_the_tuning_and_drift_commands_write_their_readings_without_a_plan(tmp_path, capsys):
    """Entered at ``main``, as the run's script calls them. Bug caught: either command still
    requiring ``compare``'s plan argument, which a tuning round and a panel don't have."""
    ref = _part(tmp_path, "a", "round1", {"e0": {"wall_s": 10.0}})
    cand = _part(tmp_path, "b", "round1", {"e0": {"wall_s": 11.0}})
    scores = tmp_path / "scores.jsonl"
    scores.write_text(
        "".join(
            json.dumps(s) + "\n"
            for s in _round_scores("a", {"e0": True}) + _round_scores("b", {"e0": True})
        )
    )
    _part(tmp_path, "a", "panel-start", {"e0": {"wall_s": 10.0, "text_sha": "s"}})
    _part(tmp_path, "a", "panel-end", {"e0": {"wall_s": 10.2, "text_sha": "s"}})

    tuned = ["tuning", "--reference", str(ref), "--candidate", str(cand), "--round", "1"]
    assert ea.main([*tuned, "--scores", str(scores), "--out", str(tmp_path / "t.json")]) == 0
    panels = ["--start", str(ref / "panel-start"), "--end", str(ref / "panel-end")]
    assert ea.main(["drift", *panels, "--out", str(tmp_path / "d.json")]) == 0

    assert json.loads((tmp_path / "t.json").read_text())["median_ratio"] == pytest.approx(1.1)
    assert json.loads((tmp_path / "d.json").read_text())["within_guide"] is True
    assert '"net_loss": 0' in capsys.readouterr().out


def _timed(start_iso: str, t_start: float, t_end: float, tokens: int = 100, **more) -> dict:
    return {
        "wall_s": t_end - t_start,
        "started_at": start_iso,
        "t_start_s": t_start,
        "t_end_s": t_end,
        "completion_tokens": tokens,
        **more,
    }


def test_a_resumed_arms_throughput_is_read_over_each_runs_own_clock(tmp_path):
    """A call's times are on its run's clock, which starts again on a resume. Bug caught: a
    stopped and resumed arm read over the longer run's span alone with both runs' tokens, so its
    throughput is overstated (here 400 tokens over 100 s instead of over 180 s); or the idle gap
    between the runs counted as sending time."""
    resumed = {
        ("e0", 1001): _timed("2026-12-02T01:00:00Z", 0.0, 50.0),
        ("e1", 1001): _timed("2026-12-02T01:00:50Z", 50.0, 100.0),
        # Stopped; resumed two hours later, the clock back at zero.
        ("e2", 1001): _timed("2026-12-02T03:00:00Z", 0.0, 30.0),
        ("e3", 1001): _timed("2026-12-02T03:00:30Z", 30.0, 80.0),
    }
    unbroken = {k: _timed("2026-12-02T01:00:00Z", 0.0, 180.0) for k in list(resumed)[:1]}

    assert len(ea._sessions(resumed)) == 2
    assert ea._span(resumed) == pytest.approx(180.0)
    assert ea.throughput(unbroken, resumed)["candidate_tokens_per_s"] == pytest.approx(400 / 180)


def test_two_streams_of_one_run_are_one_run_whatever_order_their_rows_were_written(tmp_path):
    """Bug caught: two streams' interleaved rows read as several runs, each stream's span counted
    again, so a 2-stream arm's throughput is understated. ``started_at`` is whole seconds, so one
    run's clock origins differ by up to a second."""
    run = {
        ("long", 1001): _timed("2026-12-02T01:00:00Z", 0.4, 90.0, stream=1),
        ("b", 1001): _timed("2026-12-02T01:00:00Z", 0.9, 40.0, stream=2),
        ("c", 1001): _timed("2026-12-02T01:00:40Z", 40.2, 100.0, stream=2),
    }

    assert len(ea._sessions(run)) == 1
    assert ea._span(run) == pytest.approx(99.6)


def test_rows_from_before_the_start_stamp_are_read_as_one_run(tmp_path):
    old = {("e0", 1001): {"wall_s": 5.0, "t_start_s": 0.0, "t_end_s": 5.0}}
    assert ea._span(old) == pytest.approx(5.0)
    assert ea._span({("e0", 1001): {"wall_s": 7.0}}) == pytest.approx(7.0)  # no clock at all


def test_compare_says_how_many_planned_calls_each_arm_never_ran_and_how_many_runs(tmp_path):
    """Bug caught: an arm two calls short of its plan read as two slow, failing calls with no
    word that they never ran; or a resumed arm compared with nothing saying it was resumed."""
    envs = ["e0", "e1", "e2"]
    # One unbroken run: each call's stamp is the run's start plus its own start.
    ref = _arm(
        tmp_path,
        "a1",
        {
            e: _timed(f"2026-12-02T01:00:{10 * i:02d}Z", 10.0 * i, 10.0 * i + 9)
            for i, e in enumerate(envs)
        },
    )
    cand = _arm(tmp_path, "b1", {"e0": _timed("2026-12-02T05:00:00Z", 0.0, 9.0)})

    reading = ea.compare(_plan(envs), ref, cand, [], speed_bar=1.1, margin=0.05, resamples=50)

    assert reading["not_run"] == {"reference": 0, "candidate": 2}
    assert reading["runs"] == {"reference": 1, "candidate": 1}


@pytest.mark.parametrize(
    ("row", "runaway"),
    [
        ({"finish": "length", "completion_tokens": 12288, "reasoning_tokens": 12288}, True),
        ({"finish": "length", "completion_tokens": 12288, "reasoning_tokens": 9000}, False),
        ({"finish": "stop", "completion_tokens": 500, "reasoning_tokens": 500}, False),
        ({"finish": "length", "completion_tokens": 12288}, False),
        (None, False),
    ],
    ids=["cut while thinking", "cut while answering", "ended on its own", "no count", "never ran"],
)
def test_runaway_thinking_is_a_reply_cut_at_its_cap_with_every_token_spent_thinking(row, runaway):
    """SIP-0111 §4's class, which the Flash Next selection guide counts. Bug caught: every
    truncation read as a runaway, or a reply that ended on its own while thinking read as one."""
    assert ea._runaway(row) is runaway


def test_compare_counts_each_arms_truncations_and_runaways(tmp_path):
    """The model comparison's bar: a candidate's truncations and thinking runaways no higher than
    the reference's. Bug caught: only the difference in truncation rates read, so two runaways
    against two ordinary truncations read as no change."""
    envs = ["e0", "e1", "e2", "e3"]
    cut = {"finish": "length", "completion_tokens": 100, "reasoning_tokens": 40}
    ran_away = {"finish": "length", "completion_tokens": 100, "reasoning_tokens": 100}
    ref = _arm(
        tmp_path, "a1", {e: {"wall_s": 10.0, **(cut if e in ("e0", "e1") else {})} for e in envs}
    )
    cand = _arm(
        tmp_path,
        "c1",
        {e: {"wall_s": 10.0, **(ran_away if e in ("e0", "e1") else {})} for e in envs},
    )

    reading = ea.compare(_plan(envs), ref, cand, [], speed_bar=1.1, margin=0.05, resamples=50)

    assert reading["overall"]["truncated"] == {"reference": 2, "candidate": 2}
    assert reading["overall"]["runaway"] == {"reference": 0, "candidate": 2}
    assert reading["overall"]["truncation_diff"] == 0.0


def test_a_tuning_round_is_read_by_seam_for_the_screening_bar(tmp_path):
    """The model comparison's screening reads the plan-writing seam alone. Bug caught: a loss in
    one seam hidden by a gain in another, or a seam's runaways counted across the round."""
    seams = {"e0": "plan_writing", "e1": "plan_writing", "e2": "repair"}
    ran_away = {"finish": "length", "completion_tokens": 100, "reasoning_tokens": 100}
    ref = _part(tmp_path, "a", "round1", {e: {"wall_s": 10.0, "seam": s} for e, s in seams.items()})
    cand = _part(
        tmp_path,
        "c",
        "round1",
        {
            e: {"wall_s": 9.0, "seam": s, **(ran_away if e == "e1" else {})}
            for e, s in seams.items()
        },
    )
    scores = _round_scores("a", {"e0": True, "e1": True, "e2": False}) + _round_scores(
        "c", {"e0": True, "e1": False, "e2": True}
    )

    reading = ea.tuning(ref, cand, 1, scores)

    assert reading["net_loss"] == 0  # the round as a whole hides it
    plan_writing = reading["by_seam"]["plan_writing"]
    assert (plan_writing["pairs"], plan_writing["net_loss"]) == (2, 1)
    assert plan_writing["runaway"] == {"reference": 0, "candidate": 1}
    assert reading["by_seam"]["repair"]["net_loss"] == -1
