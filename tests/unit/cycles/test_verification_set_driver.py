"""The verification-set driver — the instrument, pinned like any other surface.

Promoted from a session scratchpad after the 1.6.3 and 1.6.4 sets recorded two instrument
defects against it (a stack assumed in code; a log window read without a zone). Each test
here names the launch-time bug it would catch: a driver that misreads the stack opens the
wrong seeded file and reports a P0 that was never checked; a wrong `--since` reads an empty
window and reports "0 empty emissions" for a roll that had one.
"""

from __future__ import annotations

import dataclasses
import importlib.util
import json
import re
import subprocess
import sys
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml

from tests.unit.capabilities._stack_fixtures import manifest_dict_for_stack, manifest_for_stack

pytestmark = [pytest.mark.domain_cycles]

_REPO = Path(__file__).resolve().parents[3]
_SETS = _REPO / "docs" / "plans" / "verification-sets"


def _set_files() -> list[Path]:
    """The verification-set configs on disk. A ``*-campaign.yaml`` beside them is a Campaign
    definition a pre-registration commits next to itself (the 2.7 soak's, #2892): ``campaigns
    create --file`` reads it, never the driver, and its own guard is
    ``tests/unit/campaigns/test_committed_campaign_definitions.py``."""
    return sorted(p for p in _SETS.glob("*.yaml") if not p.name.endswith("-campaign.yaml"))


#: Every committed counting set, by release line and arm, with the arm's roll count.
#: One table drives all four guards below, so covering a new line is one edit instead of
#: three — and `test_the_guard_covers_every_committed_set` goes red when a set config is
#: added to the directory and not to this table. That is the gap this table closes: the
#: pin guard named the 1.7.2 defect exactly and never ran against it, because the lists
#: it was parametrised on stopped at 1.6.6 and nothing noticed for three release lines.
_COUNTING_SETS: dict[str, dict[str, int]] = {
    "1-6-5": {"nextjs": 6, "fastapi-react": 6},
    "1-6-6": {"nextjs": 2, "fastapi-react": 6},
    "1-7-1": {"nextjs": 2, "fastapi-react": 6},
    "1-7-2": {"nextjs": 3, "fastapi-react": 6},
    "1-7-3": {"nextjs": 3, "fastapi-react": 6},
    "1-7-4": {"nextjs": 3, "fastapi-react": 6},
    "1-7-5": {"nextjs": 3, "fastapi-react": 6},
    # 1.8.0 plan §4.1: the loop's set is 6 + 3; deploy A's configs are shakeout-only (no pins).
    "1-8-0": {"nextjs": 3, "fastapi-react": 6},
    # 1.8.1 plan §4.1: 4 + 2. Smaller than 1.8.0's because the nine diagnostics carry N's
    # supply per required cell and the counted rolls are margin, not the other way round.
    "1-8-1": {"nextjs": 2, "fastapi-react": 4},
    # 1.8.1 plan §4.3: the comparison window's two arms, React only — six valid pairs of at
    # most eight attempted, so each arm's n_rolls is the attempt budget. Pinned at rev 2 of
    # the window pre-registration from deploy B′; blank until then.
    "1-8-1-window": {"squad": 8, "solo": 8},
    # 1.8.2 plan §4.1: 4 + 2, as in 1.8.1 — the regression bar and N's margin. Pinned at the
    # deploy A pre-registration (rev 1), before any launch.
    "1-8-2": {"nextjs": 2, "fastapi-react": 4},
    # 1.9.0 plan §4: 4 + 2, as 1.8.2 — behaviour held equal across the extraction. Pinned at the
    # pre-registration (rev 1) on the 1.9 deploy (1abe3666), before any launch.
    "1-9-0": {"nextjs": 2, "fastapi-react": 4},
    # 1.9 pre-registration §12: the post-set deploy's one counted React roll — decision 3's roll for
    # #1522, carrying #1784 — outside the set's registration. Pinned from the post-set deploy.
    "1-9-0-post-set": {"fastapi-react": 1},
}
_ARM_STACK = {
    "nextjs": "nextjs_ts",
    "fastapi-react": "fullstack_fastapi_react",
    "squad": "fullstack_fastapi_react",
    "solo": "fullstack_fastapi_react",
}
_COUNTING_SET_FILES = [
    (f"{line}-{arm}.yaml", arm, rolls)
    for line, arms in _COUNTING_SETS.items()
    for arm, rolls in arms.items()
]


def _committed_counting_sets() -> set[str]:
    """The set configs on disk that are counting arms of a line.

    Excluded by naming convention rather than by a second list, so a new line's pair is
    picked up automatically: `*-diagnostic-*` injects a fault and can never count,
    `*-ab-*` is an A/B arm, which carries no pin fields at all, and `*-regression-*` is an
    uncounted roll on a new deploy read against an earlier line's baseline (the 2.0 validation
    plan, rev 2), which carries that baseline's configuration pins and no deploy pins.
    `*-shakeout-*` is a line's shakeout pair (2.7 plan §4.3): plumbing on the final deploy, never
    counted, so it carries no counting pins either.
    """
    return {
        path.name
        for path in _set_files()
        if not any(
            kind in path.name for kind in ("-diagnostic-", "-ab-", "-regression-", "-shakeout-")
        )
    }


@pytest.fixture(scope="module")
def driver():
    """Import scripts/dev/verification_set_driver.py by path (scripts/ is not a package)."""
    path = _REPO / "scripts" / "dev" / "verification_set_driver.py"
    spec = importlib.util.spec_from_file_location("verification_set_driver", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules["verification_set_driver"] = module  # dataclasses resolve annotations via it
    spec.loader.exec_module(module)
    return module


@pytest.fixture(autouse=True)
def _no_switched_engine(request, monkeypatch):
    """#3340: no test reads the box's own TensorFold container. None runs unless a test says so."""
    if "driver" not in request.fixturenames:
        return
    monkeypatch.setattr(request.getfixturevalue("driver"), "running_engine", lambda: "none")


@pytest.fixture(autouse=True)
def _the_driver_signs_in_with_a_test_password(monkeypatch):
    """#2079: the driver's login reads the deploy's own admin password and refuses without one.
    Tests run with no deploy, so they give it one; the tests of that lookup set or clear it."""
    monkeypatch.setenv("SQUADOPS_DRIVER_PASSWORD", "test-password")


@pytest.fixture(autouse=True)
def _no_test_logs_in_to_the_live_keycloak(request, monkeypatch):
    """#2291: three tests reached ``login``, which runs this checkout's real CLI with the test
    password. On a deploy box that is failed logins for the admin user, and Keycloak's
    brute-force protection then refused the driver's own login a minute later. A test of the
    login itself sets ``runs_the_login``, and replaces the process it starts."""
    if getattr(request.cls, "runs_the_login", False) or "driver" not in request.fixturenames:
        return
    driver = request.getfixturevalue("driver")
    monkeypatch.setattr(driver, "login", lambda *a, **k: None)
    # Any other call through the CLI would reach the live API on a deploy box: here it reaches
    # nothing, and the driver reads it as unanswered.
    monkeypatch.setattr(driver, "SQUADOPS", "/nonexistent/squadops-in-a-unit-test")


@pytest.fixture(autouse=True)
def _the_deploys_containers_are_not_read(request, monkeypatch):
    """Every test reads a stubbed window, never the live deploy's containers: the Prefect
    fallback asks docker when each container was created, and an unstubbed ask read this box's
    real rebuild times. A test of that check itself sets ``reads_container_creation``."""
    if (
        getattr(request.cls, "reads_container_creation", False)
        or "driver" not in request.fixturenames
    ):
        return
    driver = request.getfixturevalue("driver")
    monkeypatch.setattr(driver, "container_recreated_since", lambda container, since: False)


class TestLogWindow:
    def test_a_naive_utc_moment_gets_an_explicit_zone(self, driver):
        assert driver.log_since(datetime(2026, 8, 26, 4, 19, 13)) == "2026-08-26T04:19:13Z"

    def test_an_aware_local_moment_is_converted_to_utc(self, driver):
        et = timezone(timedelta(hours=-4))
        assert (
            driver.log_since(datetime(2026, 8, 26, 0, 19, 13, tzinfo=et)) == "2026-08-26T04:19:13Z"
        )

    def test_the_window_is_rfc3339_with_z(self, driver):
        assert driver.log_since(datetime.now(UTC)).endswith("Z")


class TestStackIsTheCyclesFact:
    def test_the_override_wins_over_the_profile_default(self, driver):
        assert (
            driver.derive_stack(
                {"build_profile": "fullstack_fastapi_react"}, {"build_profile": "nextjs_ts"}
            )
            == "nextjs_ts"
        )

    def test_the_profile_default_is_used_when_no_override(self, driver):
        assert (
            driver.derive_stack({"build_profile": "fullstack_fastapi_react"}, {})
            == "fullstack_fastapi_react"
        )

    def test_neither_is_a_refusal_not_a_guess(self, driver):
        with pytest.raises(SystemExit, match="cannot derive the stack"):
            driver.derive_stack({}, {})


class TestNotesAreNotFormatted:
    def test_only_roll_and_n_are_substituted(self, driver):
        out = driver.render_launch_notes("roll {roll} of {n}; per {section} rules {x}", 3, 8)
        assert out == "roll 3 of 8; per {section} rules {x}"


class TestSetConfig:
    def _write(self, tmp_path, **overrides):
        base = {
            "name": "t",
            "project": "group_run",
            "squad_profile": "full-38",
            "request_profile": "validated-fullstack",
            "gate_name": "g",
            "gate_notes": "verbatim {not formatted}",
            "launch_notes": "r {roll}/{n}",
            "shakeout_notes": "s",
            "n_rolls": 2,
        }
        base.update(overrides)
        import yaml

        p = tmp_path / "set.yaml"
        p.write_text(yaml.safe_dump(base))
        return p

    def test_a_missing_key_is_named(self, driver, tmp_path):
        p = self._write(tmp_path)
        text = p.read_text().replace("gate_notes:", "gate_notez:")
        p.write_text(text)
        with pytest.raises(SystemExit, match="missing gate_notes"):
            driver.load_set_config(p)

    def test_an_unknown_service_in_the_image_pins_is_refused(self, driver, tmp_path):
        p = self._write(tmp_path, frozen_image_ids={"runtime-api": "abc", "gateway": "def"})
        with pytest.raises(SystemExit, match="unknown services \\['gateway'\\]"):
            driver.load_set_config(p)

    @pytest.mark.parametrize(
        ("tracked", "platform"),
        [(["2451-apps"], ["sandbox-service"]), (["1961"], [])],
        ids=["a-sandbox-check-names-the-sandbox-service", "a-squad-check-names-no-platform-one"],
    )
    def test_a_tracked_check_in_a_platform_container_is_read_there_only_when_named(
        self, driver, tmp_path, tracked, platform
    ):
        """IR-10 (#2564's line): the 2.4 line's loaded checks run in the sandbox service and the
        console, and a set tracking them was refused as naming unknown services. Bug caught: a
        sandbox check refused, or a platform container read by every set whether it names one or
        not. Entered at ``load_set_config``, which the preflight and every roll call."""
        cfg = driver.load_set_config(self._write(tmp_path, tracked_loaded_checks=tracked))

        named = driver.named_services(cfg)
        assert [s for s in named if s in driver.PLATFORM_SERVICES] == platform
        assert set(driver.DEPLOY_SERVICES) <= set(named)

    def test_gate_notes_survive_verbatim_including_braces(self, driver, tmp_path):
        cfg = driver.load_set_config(self._write(tmp_path))
        assert cfg.gate_notes == "verbatim {not formatted}"
        assert cfg.overrides == {} and cfg.frozen_image_ids == {}

    @pytest.mark.parametrize(
        "filename, stack",
        [(name, _ARM_STACK[arm]) for name, arm, _ in _COUNTING_SET_FILES],
    )
    def test_the_committed_set_configs_load_and_derive_their_stack(self, driver, filename, stack):
        """Bug caught: a typo in the file the shakeout will actually run with."""
        cfg = driver.load_set_config(_SETS / filename)
        assert driver.stack_for(cfg) == stack
        assert "{roll}" in cfg.launch_notes and "{n}" in cfg.launch_notes


def _seeded_reader(stack: str, manifest, tamper=None):
    import squadops.stacks.scaffold as sc

    files = {f["name"]: f["content"] for f in sc.expand(manifest)}
    if tamper:
        files.update(tamper(files))
    return lambda name: files.get(name)


class TestP0PerStack:
    def test_an_unregistered_stack_is_refused_not_passed(self, driver):
        out = driver.p0_checks("fastapi_vue", object(), lambda _n: None)
        assert out["passed"] is False and out["asserted"] is False
        assert "no P0 check registered" in out["refused"]

    def test_no_manifest_is_refused(self, driver):
        out = driver.p0_checks("nextjs_ts", None, lambda _n: None)
        assert out["passed"] is False and "interface_manifest.yaml" in out["refused"]

    def test_nextjs_seeded_tree_holds_against_its_manifest(self, driver):
        m = manifest_for_stack("nextjs_ts")
        out = driver.p0_checks("nextjs_ts", m, _seeded_reader("nextjs_ts", m))
        assert out["passed"] is True and out["asserted"] is True
        assert out["models_mismatches"] == []
        assert out["p0_store_root_only"] and out["p0_harness_root"]

    def test_nextjs_p0_is_falsified_by_the_1096_shape(self, driver):
        """The exact defect the 1.6.4 set was built to see: `participants: string[]` under
        a manifest that declares list[Participant]."""
        m = manifest_for_stack("nextjs_ts")

        def tamper(files):
            return {"lib/models.ts": files["lib/models.ts"].replace("Participant[]", "string[]")}

        out = driver.p0_checks("nextjs_ts", m, _seeded_reader("nextjs_ts", m, tamper))
        assert out["passed"] is False
        assert any("Participant[]" in line for line in out["models_mismatches"])

    def test_stack1_seeded_tree_holds_and_records_no_store_beyond_the_roots(self, driver):
        """Asserted: models.py carries `list[Participant]` (the _py_type pass-through).
        Recorded, not asserted: the stores beyond the roots — the React store used to hand
        `Participant` (an embedded shape) a dict of its own; since #1087's stack #1 half it
        exports the root only, and the readout is empty on the expander's own tree."""
        m = manifest_for_stack("fullstack_fastapi_react")
        out = driver.p0_checks(
            "fullstack_fastapi_react", m, _seeded_reader("fullstack_fastapi_react", m)
        )
        assert out["passed"] is True
        assert "participants: list[Participant]" in out["models_expected_collection_lines"]
        assert out["store_names"] == ["run_event"]
        assert out["stores_beyond_roots"] == []

    def test_stack1_p0_still_records_a_phantom_store_a_stale_deploy_would_seed(self, driver):
        """A deploy built before the root-table store seeds `participant_store`; the readout
        must still name it (texture the roll record reads), and must not fail the roll —
        the store is recorded, not asserted."""
        m = manifest_for_stack("fullstack_fastapi_react")

        def tamper(files):
            return {
                "backend/store.py": files["backend/store.py"].replace(
                    "run_event_store: dict[str, RunEvent] = {}",
                    "participant_store: dict[str, Participant] = {}\n"
                    "run_event_store: dict[str, RunEvent] = {}",
                )
            }

        out = driver.p0_checks(
            "fullstack_fastapi_react", m, _seeded_reader("fullstack_fastapi_react", m, tamper)
        )
        assert out["passed"] is True
        assert out["stores_beyond_roots"] == ["participant"]

    def test_stack1_p0_is_falsified_by_a_string_typed_collection(self, driver):
        m = manifest_for_stack("fullstack_fastapi_react")

        def tamper(files):
            return {
                "backend/models.py": files["backend/models.py"].replace(
                    "list[Participant]", "list[str]"
                )
            }

        out = driver.p0_checks(
            "fullstack_fastapi_react", m, _seeded_reader("fullstack_fastapi_react", m, tamper)
        )
        assert out["passed"] is False and out["models_mismatches"] == [
            "participants: list[Participant]"
        ]

    def test_stack1_p0_asserts_optional_fields_freeze_nullable(self, driver):
        """1.6.6 R1 (#1125): a field the manifest declares ``required: false, default: null``
        must freeze ``X | None = None``. Five of six 1.6.5 rolls opened on the ``str = None``
        form; the driver read them as P0 held because nothing asserted this."""
        import squadops.stacks.scaffold as sc

        raw = manifest_dict_for_stack("fullstack_fastapi_react")
        for ent in raw["entities"]:
            for f in ent["fields"]:
                if f["name"] == "distance":
                    f["required"], f["default"] = False, None
        m = sc.InterfaceManifest.from_dict(raw)
        out = driver.p0_checks(
            "fullstack_fastapi_react", m, _seeded_reader("fullstack_fastapi_react", m)
        )
        assert out["passed"] is True
        assert "distance: str | None = None" in out["models_nullable_expected_lines"]

        def tamper(files):
            return {
                "backend/models.py": files["backend/models.py"].replace(
                    "distance: str | None = None", "distance: str = None"
                )
            }

        out = driver.p0_checks(
            "fullstack_fastapi_react", m, _seeded_reader("fullstack_fastapi_react", m, tamper)
        )
        assert out["passed"] is False
        assert out["models_nullable_mismatches"] == ["distance: str | None = None"]
        assert out["p0_optional_fields_nullable"] is False


class TestTextureFromLogs:
    """1.6.6 R4 (#1129): the record must say whether a plan_defect termination followed
    ANY applied patch — rolls 5 and 6 read as "the loop failed to converge" from the roll-up
    and as "the loop never applied a patch" from the executor log."""

    _REFUSED = "patch_verification task=t status=failed reason=unresolved_imports checks=4"
    _PASSED = "patch_verification task=t status=passed reason= checks=4"
    _RETEST = "patch_retest task=t status=FAILED passed=False reason=x"
    _TERM = "correction_terminated_plan_defect task=t rounds=0..1 candidate=tighten_acceptance"

    def test_roll_five_shape_is_a_termination_after_zero_applied(self, driver):
        out = driver.texture_from_logs([self._REFUSED, self._TERM])
        assert out["applied_patches"] == 0
        assert len(out["refused_patches"]) == 1
        assert out["plan_defect_after_zero_applied"] is True

    def test_a_retest_counts_as_an_applied_patch(self, driver):
        out = driver.texture_from_logs([self._PASSED, self._RETEST, self._TERM])
        assert out["applied_patches"] == 2
        assert out["plan_defect_after_zero_applied"] is False

    def test_unverifiable_then_redispatch_is_a_refusal_but_unverifiable_then_retest_is_applied(
        self, driver
    ):
        """The 1.6.6 Next.js shakeout (cyc_38f95b29cf79): both dev-task patches came back
        unverifiable (no executable typed checks on a .tsx file) and the executor re-dispatched
        the task — never applied — and the first reading counted refused=0."""
        unver = (
            "patch_verification task=task-a status=unverifiable reason=no_executed_blocking_checks"
        )
        redispatch = "Dispatched task task-a (development.develop) to neo_comms"
        retest = "patch_retest task=task-b status=SUCCEEDED passed=True reason=ok"
        unver_b = "patch_verification task=task-b status=unverifiable reason=no_typed_criteria"
        out = driver.texture_from_logs([unver, redispatch, unver_b, retest])
        assert len(out["refused_patches"]) == 1 and "task-a" in out["refused_patches"][0]
        assert out["applied_patches"] == 1

    def test_no_termination_is_never_the_falsifier(self, driver):
        out = driver.texture_from_logs([self._REFUSED, self._REFUSED])
        assert out["plan_defect_terminations"] == []
        assert out["plan_defect_after_zero_applied"] is False

    def test_d_and_f_lines_are_banked(self, driver):
        out = driver.texture_from_logs(
            [
                "plan_defect terminal: round 0's repair … not counted as a repeat (#1129)",
                "patch_retest task=t evidence superseded by the passing retest: replaced=a dropped=b (#1111)",
            ]
        )
        assert len(out["refused_rounds_not_counted"]) == 1
        assert len(out["evidence_superseded"]) == 1


class TestEmptyBodyProbes:
    """1.6.6 R5 (#1128): a POST probe on an endpoint that declares a request body must not
    ship ``json: {}`` — roll 3's contract did, and was unsatisfiable by construction."""

    def test_the_roll_three_shape_is_named_and_a_filled_body_is_not(self, driver):
        m = manifest_for_stack("fullstack_fastapi_react")
        contract = (
            "behavioral:\n  probes:\n"
            "    - id: vc-probe-runs\n      request: {method: POST, path: /runs, json: {title: x}}\n"
            "    - id: vc-probe-runs-join\n      request: {method: POST, path: '/runs/{run_id}/join', json: {}}\n"
            "    - id: vc-probe-runs-blank\n      request: {method: POST, path: /nowhere, json: {}}\n"
        )
        assert driver.empty_body_probes(m, contract) == ["vc-probe-runs-join"]

    def test_an_unparseable_contract_is_visible_not_silent(self, driver):
        m = manifest_for_stack("fullstack_fastapi_react")
        assert driver.empty_body_probes(m, "behavioral: [unclosed") == ["<contract unparseable>"]


class TestRunRows:
    def test_rows_parse_and_blank_lines_are_skipped(self, driver):
        text = (
            "1|framing|completed||run_a|1800\n\n2|implementation|failed|plan_defect: x|run_b|2400\n"
        )
        rows = driver.parse_run_rows(text)
        assert [r["run_number"] for r in rows] == [1, 2]
        assert rows[1] == {
            "run_number": 2,
            "workload": "implementation",
            "status": "failed",
            "failure_reason": "plan_defect: x",
            "run_id": "run_b",
            "seconds": 2400,
        }


class TestSquadSnapshotIsAnIdentity:
    """1.6.5 E moved the squad-profile snapshot (eve's completion budget) and left
    `resolved_config_hash` — the request-profile side — untouched: the first 1.6.5 shakeout
    launched on the 1.6.4 config hash `d4d4f66217d8` while its snapshot was new. Bug caught:
    a set that pins only the config hash accepts a roll on a different squad configuration."""

    @pytest.mark.parametrize(
        "expected, actual, mismatch",
        [
            ("575707c5", "575707c58536cf3b", False),
            ("575707c5", "ab2965c78ccf2497", True),
            ("", "ab2965c78ccf2497", False),  # unpinned = record, do not assert
            ("575707c5", "", True),
        ],
    )
    def test_identity_mismatch(self, driver, expected, actual, mismatch):
        assert driver.identity_mismatch(expected, actual) is mismatch

    @pytest.mark.parametrize(
        ("filename", "n"), [(name, rolls) for name, _, rolls in _COUNTING_SET_FILES]
    )
    def test_the_counting_sets_are_fully_pinned(self, driver, filename, n):
        """Bug caught: a set that has been pinned drifts — a pin hand-edited mid-set, or a
        half-filled block where the driver records instead of asserting and a rebuild
        mid-set passes. A set still in pre-registration has no pins yet, so the assertion
        there is that the block is wholly blank rather than partly filled; catching a
        wholly blank block at launch is `preflight --counting`'s job, and it does refuse."""
        import re

        cfg = driver.load_set_config(_SETS / filename)
        assert cfg.n_rolls == n
        pins = (
            cfg.expected_squad_snapshot_prefix,
            cfg.expected_config_hash_prefix,
            cfg.frozen_deploy_commit,
        )
        if not any(pins) and not cfg.frozen_image_ids:
            return  # pre-registration: pinned at the end of the shakeout loop, not before
        assert re.fullmatch(r"[0-9a-f]{12,16}", cfg.expected_squad_snapshot_prefix)
        assert re.fullmatch(r"[0-9a-f]{12}", cfg.expected_config_hash_prefix)
        assert re.fullmatch(r"[0-9a-f]{8}", cfg.frozen_deploy_commit)
        # Every deploy service, and possibly the solo arm's (the 1.8.1 window pins `han` too).
        assert (
            set(driver.DEPLOY_SERVICES) <= set(cfg.frozen_image_ids) <= set(driver.KNOWN_SERVICES)
        )
        assert all(re.fullmatch(r"[0-9a-f]{12}", v) for v in cfg.frozen_image_ids.values())

    def test_the_guard_covers_every_committed_set(self):
        """Bug caught: a release line's set configs are committed and never added to the
        table, so the guards keep passing on old lines while the line about to launch is
        unchecked. 1.7.0, 1.7.1 and 1.7.2 were each uncovered this way, and 1.7.2 shipped
        two configs with empty pins that no counting roll could have launched from."""
        enumerated = {name for name, _, _ in _COUNTING_SET_FILES}
        assert _committed_counting_sets() == enumerated

    # A line with one arm (the 1.9 post-set roll) has no pair to compare; its pins are held by
    # `test_the_counting_sets_are_fully_pinned`.
    @pytest.mark.parametrize(
        "line", [line for line, arms in _COUNTING_SETS.items() if len(arms) == 2]
    )
    def test_both_sets_share_the_deploy_and_snapshot_but_not_the_config_hash(self, driver, line):
        """A line's two stack arms share the deploy and the squad and differ in the request
        profile; a comparison window's two arms share the deploy and differ in BOTH the squad
        (that is the arm) and the request profile (the Solo protocol declares repair alone)."""
        first, second = _COUNTING_SETS[line]
        a = driver.load_set_config(_SETS / f"{line}-{first}.yaml")
        b = driver.load_set_config(_SETS / f"{line}-{second}.yaml")
        if not (a.frozen_image_ids or b.frozen_image_ids or a.frozen_deploy_commit):
            return  # pre-registration: neither arm is pinned yet (same rule as the pin guard)
        assert a.frozen_image_ids == b.frozen_image_ids
        assert a.frozen_deploy_commit == b.frozen_deploy_commit
        if {a.arm, b.arm} == {"squad", "solo"}:
            assert a.expected_squad_snapshot_prefix != b.expected_squad_snapshot_prefix
        else:
            assert a.expected_squad_snapshot_prefix == b.expected_squad_snapshot_prefix
        assert a.expected_config_hash_prefix != b.expected_config_hash_prefix


class TestP0NullableHonoursDeclaredDefaults:
    """A field declared ``required: false`` WITH a non-null default is not nullable.

    The 1.7.2 shakeout on `e2dff444` (`cyc_9a1acc7623b4`) declared
    ``participant_count: {type: int, required: false, default: 0}``. The scaffold rendered
    ``participant_count: int = 0`` — what the manifest asked for — and P0 demanded
    ``int | None = None``, which would discard the default. P0 is a carried prediction, so
    on a counted roll that false positive stops the set.
    """

    @staticmethod
    def _manifest(fields):
        from types import SimpleNamespace

        return SimpleNamespace(
            entities=[SimpleNamespace(name="Run", fields=[SimpleNamespace(**f) for f in fields])]
        )

    @staticmethod
    def _reader(models: str):
        return lambda name: models if name == "backend/models.py" else ""

    def _p0(self, driver, fields, models):
        return driver.p0_checks(
            "fullstack_fastapi_react", self._manifest(fields), self._reader(models)
        )

    def test_an_optional_field_with_a_declared_default_is_not_demanded_nullable(self, driver):
        out = self._p0(
            driver,
            [
                {
                    "name": "participant_count",
                    "type": "int",
                    "required": False,
                    "has_default": True,
                    "default": 0,
                    "generated": False,
                }
            ],
            "class Run(BaseModel):\n    participant_count: int = 0\n",
        )
        assert out["models_nullable_mismatches"] == []
        assert out["p0_optional_fields_nullable"] is True

    def test_an_optional_field_with_no_default_is_still_demanded_nullable(self, driver):
        """The #1125 rule the fix must not weaken: `str = None` is what pydantic rejects."""
        out = self._p0(
            driver,
            [
                {
                    "name": "distance",
                    "type": "string",
                    "required": False,
                    "has_default": False,
                    "default": None,
                    "generated": False,
                }
            ],
            "class Run(BaseModel):\n    distance: str = None\n",
        )
        assert out["models_nullable_mismatches"] == ["distance: str | None = None"]
        assert out["p0_optional_fields_nullable"] is False

    def test_an_explicit_null_default_is_still_demanded_nullable(self, driver):
        out = self._p0(
            driver,
            [
                {
                    "name": "route_notes",
                    "type": "string",
                    "required": True,
                    "has_default": True,
                    "default": None,
                    "generated": False,
                }
            ],
            "class Run(BaseModel):\n    route_notes: str\n",
        )
        assert out["models_nullable_mismatches"] == ["route_notes: str | None = None"]


class TestStaleEvaluationsAreNamed:
    """#1318: a later STORE carrying an earlier EVALUATION is a run judged on a tree that
    no longer exists — and L3's declared read ("the last stored evaluation") cannot see it.
    """

    @staticmethod
    def _tree(tmp_path, versions):
        """versions: [(art_id, stored_at, evaluated_at, ws, [failed checks])]"""
        import json as _json

        for art_id, stored, evaluated, ws, failed in versions:
            art = tmp_path / art_id
            art.mkdir(parents=True)
            (art / "metadata.json").write_text(_json.dumps({"created_at": stored}))
            (art / "typed_check_evaluation_task_4.json").write_text(
                _json.dumps(
                    {
                        "evaluated_at": evaluated,
                        "workspace_revision_id": ws,
                        "evaluations": [
                            {"check": c, "status": "failed", "reason": "file_not_found"}
                            for c in failed
                        ],
                    }
                )
            )
        return tmp_path

    def _run(self, driver, monkeypatch, tmp_path, versions):
        tree = self._tree(tmp_path, versions)
        monkeypatch.setattr(driver, "artifact_dirs", lambda *a, **k: sorted(tree.glob("art_*")))
        return driver._stale_evaluations(object(), "cyc", "run")

    def test_a_re_store_with_an_unchanged_evaluation_is_named(self, driver, monkeypatch, tmp_path):
        """The roll-1 shape: stored twice, same evaluated_at, same workspace revision."""
        rows = self._run(
            driver,
            monkeypatch,
            tmp_path,
            [
                ("art_aaa", "2026-09-05 17:08:19", "17:08:18.97", "6b15b9aab690", ["acceptance:x"]),
                ("art_bbb", "2026-09-05 17:10:15", "17:08:18.97", "6b15b9aab690", ["acceptance:x"]),
            ],
        )
        assert len(rows) == 1
        assert rows[0]["stored_versions"] == 2
        assert rows[0]["failed_rows_carried"] == ["acceptance:x"]
        assert rows[0]["last_stored"].endswith("17:10:15")

    def test_a_genuine_re_evaluation_is_not_named(self, driver, monkeypatch, tmp_path):
        """The fix's shape: stored twice because it was RE-RUN — a new workspace revision
        and a new evaluated_at. Reporting this would make the readout cry wolf on exactly
        the behaviour #1318 asks for."""
        rows = self._run(
            driver,
            monkeypatch,
            tmp_path,
            [
                ("art_aaa", "2026-09-05 17:08:19", "17:08:18.97", "6b15b9aab690", ["acceptance:x"]),
                ("art_bbb", "2026-09-05 17:10:15", "17:10:15.40", "d4a09957dfc7", []),
            ],
        )
        assert rows == []

    def test_a_single_stored_evaluation_is_not_named(self, driver, monkeypatch, tmp_path):
        rows = self._run(
            driver,
            monkeypatch,
            tmp_path,
            [("art_aaa", "2026-09-05 17:08:19", "17:08:18.97", "6b15b9aab690", ["acceptance:x"])],
        )
        assert rows == []


def _fake_psql(*, impl_runs: int, active: int, terminal_row: str = ""):
    """Script the three queries `ended_without_implementation` asks, by their subject.

    Dispatching on a substring rather than the whole SQL keeps the tests about the
    decision the function makes, not about its formatting.
    """

    def psql(query: str) -> str:
        if "workload_type='implementation'" in query:
            return str(impl_runs)
        if "status in ('running','queued')" in query:
            return str(active)
        if "status in ('failed','cancelled')" in query:
            return terminal_row
        raise AssertionError(f"unexpected query: {query}")

    return psql


class TestEndedWithoutImplementation:
    """#1168: a cycle that never builds anything must end the drive loop, not outlast it.

    `terminal_impl` only reads implementation runs, so a failed framing left `drive`
    polling for the full four-hour MAX_WAIT_S — no record, no watcher, and the next
    set's preflight stuck behind a process that would not exit (cyc_6e068cdd7de0).
    """

    def test_a_failed_framing_with_nothing_left_running_reports_its_reason(
        self, driver, monkeypatch
    ):
        monkeypatch.setattr(
            driver,
            "psql",
            _fake_psql(
                impl_runs=0,
                active=0,
                terminal_row="failed: Rewinding to checkpoint after "
                "governance.prepare_plan_authoring_brief failure",
            ),
        )
        assert driver.ended_without_implementation("cyc_x") == (
            "failed: Rewinding to checkpoint after governance.prepare_plan_authoring_brief failure"
        )

    def test_an_open_gate_is_not_an_ending(self, driver, monkeypatch):
        """The regression that would matter most: a framing sitting `completed` at an
        unapproved gate has no implementation run and nothing running. Ending here would
        abandon every cycle at its gate — the ordinary path of every shakeout."""
        monkeypatch.setattr(driver, "psql", _fake_psql(impl_runs=0, active=0, terminal_row=""))
        assert driver.ended_without_implementation("cyc_x") is None

    def test_an_existing_implementation_run_defers_to_terminal_impl(self, driver, monkeypatch):
        """Two probes answering the same question would race; `terminal_impl` owns it
        the moment an implementation run exists, whatever that run's status."""
        monkeypatch.setattr(
            driver, "psql", _fake_psql(impl_runs=1, active=0, terminal_row="failed: whatever")
        )
        assert driver.ended_without_implementation("cyc_x") is None

    @pytest.mark.parametrize("active", [1, 3], ids=["one-running", "several-running"])
    def test_work_still_in_flight_is_never_an_ending(self, driver, monkeypatch, active):
        """A queued or running task means the cycle may still create an implementation
        run. Ending here would cut a live cycle short and bank a red record for it."""
        monkeypatch.setattr(
            driver,
            "psql",
            _fake_psql(impl_runs=0, active=active, terminal_row="failed: not yet"),
        )
        assert driver.ended_without_implementation("cyc_x") is None

    def test_a_cancelled_framing_is_reported_as_cancelled_not_failed(self, driver, monkeypatch):
        """#1168 sketched a `framing_failed: true` flag. 32 framing runs in the real table
        ended `cancelled`, and calling those a failure puts a wrong word in a banked
        record — so the status travels with the reason."""
        monkeypatch.setattr(
            driver,
            "psql",
            _fake_psql(impl_runs=0, active=0, terminal_row="cancelled: operator cancelled"),
        )
        assert driver.ended_without_implementation("cyc_x").startswith("cancelled: ")

    def test_a_missing_failure_reason_says_so_rather_than_trailing_a_colon(
        self, driver, monkeypatch
    ):
        """`failure_reason` is nullable. A bare `failed: ` in the record reads as a
        truncated message rather than as an absent one."""
        monkeypatch.setattr(
            driver,
            "psql",
            _fake_psql(impl_runs=0, active=0, terminal_row="failed: no failure_reason recorded"),
        )
        assert driver.ended_without_implementation("cyc_x") == "failed: no failure_reason recorded"


class TestDriveLoopExitsOnAFailedFraming:
    """The #1168 hang itself: the probe is only half the fix — `drive` has to consult it."""

    def test_drive_returns_the_reason_instead_of_polling_to_the_timeout(self, driver, monkeypatch):
        monkeypatch.setattr(driver, "gate_pending", lambda _c: None)
        monkeypatch.setattr(driver, "terminal_impl", lambda _c: None)
        monkeypatch.setattr(
            driver, "ended_without_implementation", lambda _c: "failed: framing died"
        )

        def no_sleep(_s):
            raise AssertionError("drive slept — it did not notice the cycle had ended")

        monkeypatch.setattr(driver.time, "sleep", no_sleep)

        assert driver.drive(object(), "cyc_x") == "failed: framing died"

    def test_the_ordinary_path_still_returns_none_when_implementation_is_terminal(
        self, driver, monkeypatch
    ):
        """`drive` gained a return value; the ordinary path must keep meaning 'nothing
        to report' or every green shakeout would be recorded as ended-early."""
        monkeypatch.setattr(driver, "gate_pending", lambda _c: None)
        monkeypatch.setattr(driver, "terminal_impl", lambda _c: "completed")
        monkeypatch.setattr(
            driver,
            "ended_without_implementation",
            lambda _c: (_ for _ in ()).throw(AssertionError("consulted before terminal_impl")),
        )
        assert driver.drive(object(), "cyc_x") is None


class TestReadoutsByReason:
    """#1276: a readout says on WHAT it fired, not only that it did.

    Each test names the 1.7.1 misreading it would have caught (record §4.6). The oracle in
    every case is the roll's own stored evidence, quoted from `var/verification_sets/`.
    """

    def test_a_kind_gate_row_that_failed_on_an_absent_file_is_not_a_gate_rejection(
        self, driver, tmp_path, monkeypatch
    ):
        """React roll 5 reported `kind_gate_rejections: 1`. The row was
        `assertion_kinds_match` failing with `file_not_found` — the gate rejected nothing;
        a repair was evaluated against a tree that did not carry the suite (#1259)."""
        art = tmp_path / "art_a"
        art.mkdir()
        (art / "typed_check_evaluation_task_6.json").write_text(
            json.dumps(
                {
                    "task_type": "qa.test",
                    "evaluations": [
                        {
                            "check": "acceptance:assertion_kinds_match",
                            "status": "failed",
                            "reason": "file_not_found",
                        },
                        {
                            "check": "acceptance:assertion_kinds_match",
                            "status": "passed",
                            "reason": "ok",
                        },
                    ],
                }
            )
        )
        monkeypatch.setattr(driver, "artifact_dirs", lambda *a, **k: [art])
        out = driver.typed_checks_by_check(object(), "cyc", "run")
        assert driver.value_at(out, "assertion_kinds_match_rows") == {
            "failed": {"file_not_found": 1},
            "skipped": {},
        }
        assert "kind_gate_rejections" not in out

    def test_skipped_rows_are_reported_beside_failed_ones(self, driver, tmp_path, monkeypatch):
        """#1261 arrived as skipped rows on an ACCEPTED emission — invisible to a count of
        failed ones, and the R6 readout said `0`."""
        art = tmp_path / "art_b"
        art.mkdir()
        (art / "typed_check_evaluation_task_0.json").write_text(
            json.dumps(
                {
                    "task_type": "development.develop",
                    "evaluations": [
                        {
                            "check": "acceptance:undefined_names",
                            "status": "skipped",
                            "reason": "unsupported_stack_or_syntax",
                        }
                    ]
                    * 5,
                }
            )
        )
        monkeypatch.setattr(driver, "artifact_dirs", lambda *a, **k: [art])
        out = driver.typed_checks_by_check(object(), "cyc", "run")
        rows = driver.value_at(out, "undefined_names_rows")
        assert rows["skipped"] == {"unsupported_stack_or_syntax": 5}
        assert rows["failed"] == {}

    def test_a_row_with_no_reason_is_named_unstated_not_dropped(
        self, driver, tmp_path, monkeypatch
    ):
        art = tmp_path / "art_c"
        art.mkdir()
        (art / "typed_check_evaluation_task_1.json").write_text(
            json.dumps(
                {
                    "task_type": "qa.test",
                    "evaluations": [
                        {"check": "acceptance:additive_containment", "status": "failed"}
                    ],
                }
            )
        )
        monkeypatch.setattr(driver, "artifact_dirs", lambda *a, **k: [art])
        out = driver.typed_checks_by_check(object(), "cyc", "run")
        assert driver.value_at(out, "additive_containment_rows")["failed"] == {"unstated": 1}

    def test_an_unverifiable_verdict_is_counted_by_its_own_reason(self, driver):
        """Next.js roll 1's `unverifiable_toolchain_absent: 1` came from an absent FILE (a
        prose-only repair), not an absent toolchain — the readout could not tell them apart."""
        absent_file = (
            "patch_verification task=task-a task_type=qa.test status=unverifiable "
            "reason=no_executed_blocking_checks checks=4 failed=- decided_by_agent=0 "
            "agent_rows=2 agent_executed=0 skips=file_not_found:2"
        )
        absent_tooling = (
            "patch_verification task=task-b task_type=development.develop status=unverifiable "
            "reason=no_executed_blocking_checks checks=3 failed=- decided_by_agent=0 "
            "agent_rows=0 agent_executed=0 skips=missing_tooling:3"
        )
        no_criteria = (
            "patch_verification task=task-c task_type=qa.test status=unverifiable "
            "reason=no_typed_criteria checks=0 failed=- skips=-"
        )
        out = driver.texture_from_logs([absent_file, absent_tooling, no_criteria])
        assert out["unverifiable_by_reason"] == {
            "no_executed_blocking_checks": 2,
            "no_typed_criteria": 1,
        }
        assert out["no_execution_by_skip_reason"] == {"missing_tooling": 3, "file_not_found": 2}

    def test_a_repair_brief_records_where_its_evidence_came_from(self, driver):
        """R4's falsifier — a 0-case brief while the failed row carried cases — is only
        readable when the record says which result the brief was built from (#1273)."""
        refunded = (
            "correction_repair_brief: qa.test_repair carries 0 failing case(s) for "
            "__tests__/runs.test.ts from=repair-run_d515-00-qa.test_repair tests_pass_rows=0"
        )
        original = (
            "correction_repair_brief: qa.test_repair carries 3 failing case(s) for "
            "__tests__/runs.test.ts from=task-run_d515-m006-qa.test tests_pass_rows=1"
        )
        out = driver.texture_from_logs([refunded, original])
        assert out["repair_brief_case_counts"] == [
            {"cases": 0, "from": "repair-run_d515-00-qa.test_repair", "tests_pass_rows": 0},
            {"cases": 3, "from": "task-run_d515-m006-qa.test", "tests_pass_rows": 1},
        ]

    def test_a_pre_1276_brief_line_still_parses_with_its_source_unknown(self, driver):
        """The 1.7.1 records were written from a line with no `from=`; reading an old
        window must not crash, and must not invent a source."""
        out = driver.texture_from_logs(
            ["correction_repair_brief: qa.test_repair carries 2 failing case(s) for a.ts"]
        )
        assert out["repair_brief_case_counts"] == [
            {"cases": 2, "from": "?", "tests_pass_rows": None}
        ]


class TestEmissionShapes:
    """#1276/#1268: the emission fact is read from the emission, in the agent's own window.

    `empty_repair_emissions` used to key on the runtime-api's "repair emitted no content"
    token, which both 1.7.1 prose-only repairs failed to produce, and the contentless first
    attempts that shaped five of seven counted rolls appeared in no readout at all.
    """

    _CONTENTLESS = (
        "2026-09-03 08:14:39,401 - squadops.capabilities.handlers.emission_log - INFO - "
        "qa_test_handler emission shape: chars=148 completion_tokens=114 "
        "fences={'fill': 0, 'path': 0, 'plain': 0} head=\"I'll examine the workspace\""
    )
    _REPAIR_PROSE = (
        "2026-09-03 06:10:18,578 - squadops.capabilities.handlers.emission_log - INFO - "
        "qa_test_repair_handler emission shape: chars=225 completion_tokens=154 "
        "fences={'fill': 0, 'path': 0, 'plain': 0} head=\"I'll verify the workspace state\""
    )
    _HEALTHY = (
        "2026-09-03 03:54:49,217 - squadops.capabilities.handlers.emission_log - INFO - "
        "qa_define_test_strategy_handler emission shape: chars=21509 completion_tokens=5943 "
        "reasoning_chars=2181 fences={'fill': 0, 'path': 3, 'plain': 0} head='# QA Test Strategy'"
    )

    def test_a_preamble_with_no_fence_is_contentless_and_carries_its_own_numbers(self, driver):
        out = driver.texture_from_emission_shapes([self._CONTENTLESS, self._HEALTHY])
        assert out["emissions_logged"] == 2
        assert [
            (s["handler"], s["chars"], s["completion_tokens"]) for s in out["contentless_emissions"]
        ] == [("qa_test_handler", 148, "114")]
        assert out["contentless_by_handler"] == {"qa_test_handler": 1}

    def test_a_long_emission_that_addresses_no_file_is_not_contentless(self, driver):
        """A 21k-char strategy document with fences is a healthy emission; the readout must
        not report every fence-less emission as a failure — that is the #932 shape."""
        long_plain = self._HEALTHY.replace("'path': 3", "'path': 0")
        out = driver.texture_from_emission_shapes([long_plain])
        assert out["contentless_emissions"] == []

    def test_a_prose_only_repair_is_an_empty_repair_emission(self, driver):
        """Next.js roll 1: the repair emitted 225 chars of intent, was VERIFIED rather than
        refunded (#1273), and `empty_repair_emissions` reported nothing."""
        out = driver.texture_from_emission_shapes([self._REPAIR_PROSE, self._CONTENTLESS])
        assert [s["handler"] for s in out["empty_repair_emissions"]] == ["qa_test_repair_handler"]

    def test_the_reasoning_split_is_kept_when_the_line_carries_it(self, driver):
        shapes = driver.emission_shapes([self._HEALTHY])
        assert shapes[0]["reasoning_chars"] == "2181"
        assert shapes[0]["fences"] == {"fill": 0, "path": 3, "plain": 0}

    def test_a_line_that_is_not_an_emission_shape_is_ignored(self, driver):
        assert driver.emission_shapes(["INFO - something else entirely"]) == []


class TestTheRecordNamesTheDeployItObserved:
    """#1296: `render`'s fallback to the observed identity was dead code.

    Nothing ever wrote a `deploy` key into the record — `deploy_identity()` was called only
    in `cmd_shakeout` and persisted to a side file — so the header always fell through to
    `cfg.frozen_deploy_commit`, a string an operator types and nothing checks. A shakeout,
    the one cycle whose deploy is unpinned by definition, therefore printed `deploy ?`.
    """

    def _cfg(self, driver, tmp_path, **overrides):
        import yaml

        base = {
            "name": "t",
            "project": "group_run",
            "squad_profile": "full-38",
            "request_profile": "validated-fullstack",
            "gate_name": "g",
            "gate_notes": "g",
            "launch_notes": "r {roll}/{n}",
            "shakeout_notes": "s",
            "n_rolls": 2,
        }
        base.update(overrides)
        p = tmp_path / "set.yaml"
        p.write_text(yaml.safe_dump(base))
        return driver.load_set_config(p)

    def _rec(self, **extra):
        """Every key `render` reads, taken from a real stored record's key set — `render`
        indexes most of them directly, so a partial dict fails for the wrong reason."""
        rec = {
            "cycle_id": "cyc_abc",
            "stack": "fullstack_fastapi_react",
            "verdict": "accepted",
            "config_hash": "c4d6a2165acf",
            "squad_profile_snapshot_ref": "575707c58536",
            "wall_clock_seconds": 60,
            "launched_at": "2026-09-04T15:33:18Z",
            "impl_run_id": "run_abc",
            "boot_audit": {},
            "static_checks": {},
            "ledger_checks": {},
            "loop_texture": {},
            "typed_checks": {},
            "gate_decisions": [],
            "runs": [],
            "failed_checks": [],
            "criteria_verified": 0,
            "criteria_total": 0,
            "criteria_unevidenced": [],
            "correction_rounds": 0,
            "framing_runs": 1,
            "framing_rerolls": 0,
            "failed_emission_artifacts_banked": 0,
            "ended_without_implementation": False,
        }
        rec.update(extra)
        return rec

    def test_an_unpinned_shakeout_names_the_head_it_observed_instead_of_a_question_mark(
        self, driver, tmp_path
    ):
        cfg = self._cfg(driver, tmp_path)
        rec = self._rec(deploy={"head": "d6165d2a", "eve": "25de15429a96"})
        header = driver.render(cfg, "shakeout (non-counting)", rec).splitlines()[2]
        assert "deploy `d6165d2a`" in header
        assert "`?`" not in header

    def test_without_an_observed_identity_it_still_says_unknown_rather_than_inventing_one(
        self, driver, tmp_path
    ):
        """The degraded reading stays degraded: a record with no identity must not borrow
        the config's typed pin as though it had been measured."""
        cfg = self._cfg(driver, tmp_path)
        out = driver.render(cfg, "shakeout (non-counting)", self._rec())
        assert "deploy `?`" in out.splitlines()[2]
        assert "## Deploy" not in out

    def test_the_observed_image_ids_and_loaded_checks_reach_the_record(self, driver, tmp_path):
        """They were only ever in the launch log, which no record carries — so a record
        could not show what the deploy actually answered."""
        cfg = self._cfg(driver, tmp_path)
        rec = self._rec(
            deploy={
                "head": "d6165d2a",
                "eve": "25de15429a96",
                "runtime-api": "e6a9898ee18b",
                "eve:loaded": "1 0 ('backend/tests/',)",
            }
        )
        out = driver.render(cfg, "shakeout (non-counting)", rec)
        assert "| eve | `25de15429a96` |" in out
        assert "| runtime-api | `e6a9898ee18b` |" in out
        assert "`eve` → `1 0 ('backend/tests/',)`" in out
        # the loaded check is not also listed as an image
        assert "| eve:loaded |" not in out

    def test_the_typed_pin_is_labelled_as_typed_so_it_is_never_read_as_measured(
        self, driver, tmp_path
    ):
        cfg = self._cfg(driver, tmp_path, frozen_deploy_commit="f85de47a")
        out = driver.render(cfg, "roll 1 of 2", self._rec(deploy={"head": "d6165d2a"}))
        assert "`frozen_deploy_commit`: `f85de47a`" in out
        assert "driver HEAD `d6165d2a`" in out, "the observed head is stated beside the pin"

    def test_an_unset_pin_is_named_as_unset_rather_than_rendered_blank(self, driver, tmp_path):
        cfg = self._cfg(driver, tmp_path)
        out = driver.render(cfg, "shakeout (non-counting)", self._rec(deploy={"head": "d6165d2a"}))
        assert "**unset** (typed, not measured)" in out


class TestAFaultDeclarationSurvivesTheSetConfig:
    """#1298: the carriage from a set config to the agent's emission seam.

    The hook (#1251) and the readouts (#1276) were both built and tested against the shape
    the *handler* sees. Nothing exercised the shape the *driver* produces, and the driver
    could not express a declaration at all: `str(["qa_suite_absent"])` is `"['qa_suite_absent']"`,
    which the framework's guard correctly refuses at cycle create.
    """

    def _cfg(self, driver, tmp_path, faults):
        import yaml

        p = tmp_path / "set.yaml"
        p.write_text(
            yaml.safe_dump(
                {
                    "name": "d",
                    "project": "group_run",
                    "squad_profile": "full-38",
                    "request_profile": "validated-fullstack",
                    "gate_name": "g",
                    "gate_notes": "g",
                    "launch_notes": "r {roll}/{n}",
                    "shakeout_notes": "s",
                    "n_rolls": 1,
                    "overrides": {"fault_injection": faults},
                }
            )
        )
        return driver.load_set_config(p)

    def test_a_yaml_list_is_carried_as_the_comma_form_the_cli_can_express(self, driver, tmp_path):
        """`--set k=v` takes strings, so the list has to become one. Before this it became
        `"['qa_suite_absent']"` and the cycle create was refused."""
        cfg = self._cfg(driver, tmp_path, ["qa_suite_absent", "repair_prose_only"])
        assert cfg.overrides["fault_injection"] == "qa_suite_absent,repair_prose_only"
        assert "[" not in cfg.overrides["fault_injection"]

    def test_the_launch_command_carries_the_declaration_verbatim(self, driver, tmp_path):
        cfg = self._cfg(driver, tmp_path, ["qa_suite_absent", "repair_prose_only"])
        sets = " ".join(f"--set {k}={v}" for k, v in cfg.overrides.items())
        assert sets == "--set fault_injection=qa_suite_absent,repair_prose_only"

    def test_a_single_fault_is_named_not_spelled_out_letter_by_letter(self, driver, tmp_path):
        """The bug the readouts had: a single fault arrives as a string, and both `preflight`
        and the record renderer iterated it directly — so a diagnostic's own record named the
        fault as `_, a, b, e, …` and could not say what it had injected."""
        cfg = self._cfg(driver, tmp_path, "qa_suite_absent")
        assert driver.declared_fault_names(cfg.overrides) == ("qa_suite_absent",)

    def test_a_counting_roll_declaring_a_fault_is_refused_and_the_fault_is_readable(
        self, driver, tmp_path, monkeypatch
    ):
        """The refusal fired before this fix too — a non-empty string is truthy — but named
        the fault by its letters. The outcome was right and the message was unusable."""
        cfg = self._cfg(driver, tmp_path, ["qa_suite_absent"])
        monkeypatch.setattr(driver, "psql", lambda *a, **k: "0")
        monkeypatch.setattr(driver, "sh", lambda *a, **k: "")
        problems = driver.preflight(cfg, counting=True, identity={})
        refusals = [p for p in problems if "fault injection" in p]
        assert refusals, "a counting roll declaring a fault must be refused"
        assert "(qa_suite_absent)" in refusals[0]

    def test_no_declaration_leaves_the_overrides_untouched(self, driver, tmp_path):
        import yaml

        p = tmp_path / "set.yaml"
        p.write_text(
            yaml.safe_dump(
                {
                    "name": "d",
                    "project": "group_run",
                    "squad_profile": "full-38",
                    "request_profile": "validated-fullstack",
                    "gate_name": "g",
                    "gate_notes": "g",
                    "launch_notes": "r {roll}/{n}",
                    "shakeout_notes": "s",
                    "n_rolls": 1,
                    "overrides": {"build_profile": "nextjs_ts"},
                }
            )
        )
        cfg = driver.load_set_config(p)
        assert cfg.overrides == {"build_profile": "nextjs_ts"}
        assert driver.declared_fault_names(cfg.overrides) == ()


class TestRefusalLinesAreTheFactNotAWindow:
    """#1330: ``refused_patches`` banked ``line[-200:]``, and the 1.7.2 Next.js roll 2
    record holds its two refusals as ``'tion task=…'`` and ``'pe=qa.test …'`` — the second
    with its task id gone. The one texture field that says WHY a repair was refused,
    cut mid-word by a width that a qa refusal's fact exceeds."""

    # The stored shape, with the runtime-api's prefix restored in front of it.
    _PREFIX = "2026-09-06 14:01:02,118 INFO squadops.adapters.cycles.dispatched_flow_executor: "
    _FACT = (
        "patch_verification task=task-run_0ed7b128-m007-qa.test task_type=qa.test "
        "status=failed reason= checks=40 failed=assertion_kinds_match,assertion_kinds_match "
        "decided_by_agent=0 agent_rows=38 agent_executed=38 skips=-"
    )

    def test_a_refusal_longer_than_the_old_window_keeps_its_head_and_its_task_id(self, driver):
        assert len(self._FACT) > 200, "the fixture must exceed the old window to mean anything"
        out = driver.texture_from_logs([self._PREFIX + self._FACT])
        assert out["refused_patches"] == [self._FACT]

    def test_an_unverifiable_then_redispatched_refusal_is_whole_too(self, driver):
        unver = self._FACT.replace(
            "status=failed reason=", "status=unverifiable reason=nothing_ran"
        )
        out = driver.texture_from_logs(
            [
                self._PREFIX + unver,
                "Dispatched task task-run_0ed7b128-m007-qa.test (qa.test) to eve",
            ]
        )
        assert out["refused_patches"] == [unver]

    @pytest.mark.parametrize(
        ("field", "line", "starts"),
        [
            (
                "plan_defect_terminations",
                "PFX correction_terminated_plan_defect task=t rounds=0..1 candidate=x " + "y" * 220,
                "correction_terminated_plan_defect task=t",
            ),
            (
                "evidence_superseded",
                "PFX patch_retest task=t evidence superseded by the passing retest: " + "z" * 220,
                "patch_retest task=t evidence superseded",
            ),
            (
                "refused_rounds_not_counted",
                "PFX plan_defect terminal: round 0's repair not counted as a repeat (#1129) "
                + "w" * 220,
                "plan_defect terminal: round 0",
            ),
            (
                "refunded_rounds",
                "PFX correction attempt 0 refunded: the repair emitted no content (signature "
                "unreported), so the round is re-taken rather than spent (refund 1 of 3, "
                "#1053/#998) " + "q" * 220,
                "correction attempt 0 refunded",
            ),
            (
                "self_eval_fill_merges",
                "PFX self_eval fills merged: " + "v" * 220,
                "self_eval fills merged:",
            ),
        ],
    )
    def test_every_banked_line_starts_at_its_marker_and_is_not_capped(
        self, driver, field, line, starts
    ):
        out = driver.texture_from_logs([line])
        assert len(out[field]) == 1
        assert out[field][0].startswith(starts)
        assert out[field][0] == line[len("PFX ") :].rstrip()

    def test_a_line_without_the_marker_is_kept_whole_rather_than_dropped(self, driver):
        assert driver._fact("  no marker here  ", "patch_verification task=") == "no marker here"


class TestL8ReadsTheExtractorNotTheStoredName:
    """#1311: L8 ("no emission lands under a literal ``path/`` prefix") was read from stored
    artifact names — which are what the extractor LEFT after stripping the prefix (#1272).
    The round-4 path-prefix diagnostic injected the condition on both qa emissions and
    both stored names came back correct: the readout could not see its own miss. L8 is
    two claims — the model's (L8a, the strip count) and the extractor's (L8b, the names)."""

    _LINE = (
        "2026-09-05 03:42:07,401 WARNING squadops.capabilities.handlers.fenced_parser: "
        "fence path placeholder: 'path/backend/tests/test_runs.py' emitted under the "
        "example's literal 'path/' segment; stripped to 'backend/tests/test_runs.py', "
        "which the task expects (#1272)"
    )

    def test_the_diagnostics_shape_reads_as_a_model_emission_under_the_placeholder(self, driver):
        """The round-4 roll: stored names clean, and the model emitted under ``path/``
        on both qa tasks. The old readout said HELD; this one says two strips."""
        strips = driver.placeholder_strips(
            [self._LINE, self._LINE.replace("backend/tests/test_runs.py", "frontend/x.test.jsx")]
        )
        assert strips == [
            {
                "emitted": "path/backend/tests/test_runs.py",
                "stripped_to": "backend/tests/test_runs.py",
            },
            {"emitted": "path/frontend/x.test.jsx", "stripped_to": "frontend/x.test.jsx"},
        ]
        assert (
            driver.stored_under_placeholder(["backend/tests/test_runs.py", "frontend/x.test.jsx"])
            == []
        )

    def test_a_stored_name_still_under_the_placeholder_is_the_extractor_half(self, driver):
        assert driver.stored_under_placeholder(
            ["path/backend/tests/test_runs.py", "backend/app.py", "path/z.py"]
        ) == ["path/backend/tests/test_runs.py", "path/z.py"]

    def test_the_agent_window_keeps_the_extractor_line_beside_emission_shapes(
        self, driver, monkeypatch
    ):
        """Wiring: ``loop_texture`` reads the agent containers through ``agent_log_window``.
        A filter that kept only ``emission shape:`` — the pre-#1311 driver — would drop
        the line and the readout would be blind again, with every unit test above green."""
        seen: list[str] = []

        def fake_docker_logs(container: str, since: str, until: str | None = None) -> list[str]:
            seen.append(container)
            return [
                "noise line",
                "… emission shape: handler=qa.test chars=100 fences={'python': 1}",
                self._LINE,
            ]

        monkeypatch.setattr(driver, "docker_logs", fake_docker_logs)
        lines = driver.agent_log_window("2026-09-05T03:00:00Z")
        assert seen == [f"squadops-{s}" for s in driver.AGENT_SERVICES]
        per_container = [line for line in lines if "fence path placeholder" in line]
        assert len(per_container) == len(driver.AGENT_SERVICES)
        assert not any("noise" in line for line in lines)
        assert len(driver.placeholder_strips(lines)) == len(driver.AGENT_SERVICES)

    _HAN_EMISSION = (
        "2026-09-23 05:43:08,900 - squadops.capabilities.handlers.emission_log - INFO - "
        "development_correction_repair_handler emission shape: chars=1823 "
        "completion_tokens=9079 reasoning_chars=0 fences={'fill': 0, 'path': 0, 'plain': 0} "
        "head='Looking at the three view files'"
    )

    @pytest.mark.parametrize(
        ("set_file", "reads_han"),
        [("1-8-1-window-solo.yaml", True), ("1-8-1-window-squad.yaml", None)],
    )
    def test_loop_texture_reads_the_containers_the_set_names(
        self, driver, monkeypatch, set_file, reads_han
    ):
        """Wiring (#1651): a Solo roll's work runs in ``han`` alone, and ``loop_texture`` read
        only the squad's six containers, so on Han's shakeout pair every emission fact read
        UNASKABLE, the per-roll completion tokens the window reports included. Entered at
        ``loop_texture``, the caller the record uses. The squad set reads han exactly when it
        names han (rev 2 pins all eight; rev 1 named none)."""
        cfg = driver.load_set_config(_SETS / set_file)
        seen: list[str] = []

        def fake_docker_logs(container: str, since: str, until: str | None = None) -> list[str]:
            seen.append(container)
            return [self._HAN_EMISSION] if container == "squadops-han" else []

        monkeypatch.setattr(driver, "docker_logs", fake_docker_logs)
        out = driver.loop_texture(cfg, "cyc_x", None, "2026-09-23T04:51:48Z")
        expected = "han" in driver.named_services(cfg) if reads_han is None else reads_han
        assert ("squadops-han" in seen) is expected
        tokens = driver.value_at(
            {"loop_texture": out}, "loop_texture.emission_tokens_by_handler", {}
        )
        if expected:
            assert out["emissions_logged"]["value"] == 1
            assert "development_correction_repair_handler" in str(tokens)
        else:
            assert out["emissions_logged"]["value"] == 0

    def test_the_driver_and_the_extractor_agree_on_the_placeholder(self, driver):
        """The driver reads a deployed container's log, so it holds the literal rather
        than importing it; this is what stops the two drifting apart."""
        from squadops.capabilities.handlers import fenced_parser

        assert driver._PLACEHOLDER_PREFIX == fenced_parser._PLACEHOLDER_PREFIX
        # And the log line the driver parses is the one the extractor writes.
        assert "fence path placeholder: %r emitted under the example's literal %r segment; " in (
            Path(fenced_parser.__file__).read_text(encoding="utf-8")
        )


class TestADiagnosticIsReadByTheSeamItReached:
    """#1310: "the fault fired" is not "the prediction was exercised". The round-4
    absent-suite diagnostic bit, the emission retry recovered, correction was never
    entered, and a record reading L2 off the fault's application would have said
    exercised-and-held. Each fault's readout is what the record must show for the seam
    the prediction names to have been reached."""

    @staticmethod
    def _rec(**texture):
        base = {"correction_rounds": 0, "loop_texture": {}}
        base["loop_texture"].update(texture)
        if "correction_rounds" in texture:
            base["correction_rounds"] = texture.pop("correction_rounds")
            base["loop_texture"].pop("correction_rounds", None)
        return base

    _NARROWED = (
        "correction_repair_target: narrowed to the slot(s) owning the failing probe(s) — "
        "backend/routes.py; the language-wide surface is withheld (#1015)"
    )

    def test_the_dev_lane_is_reached_by_a_repair_narrowed_to_the_join_slot_and_applied(
        self, driver
    ):
        rec = self._rec(narrowed_targets=[self._NARROWED], applied_patches=1)
        rec["correction_rounds"] = 1
        out = driver.seam_readouts(("dev_join_response_omits_declared_fields",), rec)
        assert out["dev_join_response_omits_declared_fields"]["reached"] is True

    @pytest.mark.parametrize(
        ("narrowed", "applied"),
        [
            ([], 1),  # a patch applied, but no repair aimed at the join slot: another lane's
            (
                [
                    "correction_repair_target: narrowed to the slot(s) owning the failing "
                    "probe(s) — frontend/src/views/RunsListView.jsx; the language-wide "
                    "surface is withheld (#1015)"
                ],
                1,
            ),  # a narrowed repair, on a slot that does not serve the join route
            (["correction_repair_target: narrowed to ... — backend/routes.py"], 0),  # refused
        ],
        ids=["no-narrowed-target", "narrowed-elsewhere", "nothing-applied"],
    )
    def test_the_dev_lane_is_not_reached_without_all_three(self, driver, narrowed, applied):
        """Bug caught: a readout crediting the dev lane for a repair it did not make — a qa
        repair that applied, or a dev repair that was refused."""
        rec = self._rec(narrowed_targets=narrowed, applied_patches=applied)
        rec["correction_rounds"] = 1
        out = driver.seam_readouts(("dev_join_response_omits_declared_fields",), rec)
        assert out["dev_join_response_omits_declared_fields"]["reached"] is False

    def test_the_round_4_absent_suite_shape_reads_as_not_reached(self, driver):
        """Correction rounds 0, no retest: the fault fired and L2's seam was never touched."""
        out = driver.seam_readouts(("qa_suite_absent",), self._rec(retests=[]))
        assert out["qa_suite_absent"]["reached"] is False
        assert out["qa_suite_absent"]["evidence"]["correction_rounds"] == 0

    def test_a_qa_repair_retested_after_correction_reads_as_reached(self, driver):
        rec = {
            "correction_rounds": 1,
            "loop_texture": {
                "retests": [
                    "patch_retest task=task-run_x-m006-qa.test status=SUCCEEDED passed=True"
                ]
            },
        }
        assert driver.seam_readouts(("qa_suite_absent",), rec)["qa_suite_absent"]["reached"] is True

    def test_a_dev_retest_is_not_l2s_seam(self, driver):
        """A retest of a dev task after the qa task recovered on its own is a different
        seam — L2 is the qa repair that supplied the suite."""
        rec = {
            "correction_rounds": 1,
            "loop_texture": {
                "retests": ["patch_retest task=task-run_x-m004-development.develop status=x"]
            },
        }
        assert (
            driver.seam_readouts(("qa_suite_absent",), rec)["qa_suite_absent"]["reached"] is False
        )

    @pytest.mark.parametrize(
        ("fault", "field", "value"),
        [
            (
                "qa_suite_at_path_prefix",
                "placeholder_strips",
                [{"emitted": "path/x", "stripped_to": "x"}],
            ),
            # L7 moved off the `qa_owned_routed` literal: it is one of five branches that
            # route an own-frame failure to the qa repair, and reading only that marker made
            # deploy A's unanimity-routed cycle read NO on a held invariant.
            (
                "qa_suite_own_frame_failure",
                "own_artifact_locus",
                ["correction_repair_locus: own_artifact — qa_owned_routed: qa.test raised it"],
            ),
            (
                "repair_prose_only",
                "refunded_rounds",
                ["correction attempt 0 refunded: the repair emitted no content"],
            ),
        ],
    )
    def test_each_other_fault_is_read_from_the_field_its_seam_writes(
        self, driver, fault, field, value
    ):
        assert driver.seam_readouts((fault,), self._rec(**{field: value}))[fault]["reached"] is True
        assert driver.seam_readouts((fault,), self._rec(**{field: []}))[fault]["reached"] is False

    def test_l4_is_the_refund_not_the_1129_exclusion(self, driver):
        """Bug caught: the 1.7.3 chain diagnostic on the pinned deploy (`cyc_6258b632e198`)
        — the prose-only fault applied, the executor refunded round 0 ("the repair emitted
        no content … re-taken rather than spent"), and the readout, wired to
        ``refused_rounds_not_counted`` (#1129: a REFUSED patch's signature not counted as a
        repeat — a different mechanism), read L4 as not reached."""
        refund = (
            "correction attempt 0 refunded: the repair emitted no content (signature "
            "unreported), so the round is re-taken rather than spent (refund 1 of 3, #1053/#998)"
        )
        rec = self._rec(refunded_rounds=[refund], refused_rounds_not_counted=[])
        out = driver.seam_readouts(("repair_prose_only",), rec)["repair_prose_only"]
        assert out["reached"] is True
        assert out["evidence"] == [refund]
        # The #1129 exclusion alone is not the refund.
        rec = self._rec(refunded_rounds=[], refused_rounds_not_counted=["plan_defect terminal: x"])
        assert (
            driver.seam_readouts(("repair_prose_only",), rec)["repair_prose_only"]["reached"]
            is False
        )

    @pytest.mark.parametrize(
        ("refunds", "reached"),
        [
            (
                [
                    "correction attempt 0 refunded (round s00): the repair emitted no content",
                    "correction attempt 0 refunded (round s01): the repair emitted no content",
                ],
                True,
            ),
            (["correction attempt 0 refunded (round s07): the repair emitted no content"], False),
        ],
    )
    def test_l4_joins_each_refund_to_its_own_round_by_sequence(self, driver, refunds, reached):
        """#1697. Bug caught: two faulted prose repairs at one round index (a refund re-takes the
        index). Before the round sequence, their ids were identical, and #1698's guard set L4
        aside (A′ d6, §11f). With the sequence, each refund joins its own round. A refund of
        some other round (``s07``) is not credited to the faulted ones."""
        applied = {
            "repair_prose_only": {
                "applied": [
                    {"task": "repair-run_99242d1e-00-s00-qa.test_repair"},
                    {"task": "repair-run_99242d1e-00-s01-qa.test_repair"},
                ],
                "out_of_scope": [],
            }
        }
        rec = self._rec(faults_applied=applied, refunded_rounds=refunds, repeated_round_ids=[])
        out = driver.seam_readouts(("repair_prose_only",), rec)["repair_prose_only"]
        assert out["reached"] is reached

    def test_a_fault_with_no_readout_is_named_not_skipped(self, driver):
        out = driver.seam_readouts(("some_new_fault",), self._rec())
        assert out["some_new_fault"] == {
            "seam": None,
            "reached": None,
            "evidence": "no readout for this fault",
        }

    @pytest.mark.parametrize(
        ("framing_status", "reached"), [("cancelled", True), ("completed", False)]
    )
    def test_an_injected_question_is_read_as_the_park_it_caused(
        self, driver, framing_status, reached
    ):
        """#2279: an increment whose plan gate the bound expired ends with its framing run
        cancelled. Bug caught: a completed framing (the question answered in time, or never
        asked) read as the seam reached."""
        _, _, read = driver.SEAM_READOUTS["increment_design_asks"]
        rec = {
            "runs": [
                {"workload": "proposal", "status": "completed"},
                {"workload": "framing", "status": framing_status},
            ]
        }
        assert read(rec) == (
            reached,
            [("proposal", "completed"), ("framing", framing_status)],
        )

    def test_every_framework_fault_has_a_seam_readout(self, driver):
        """The list that would drift: a fault added to the framework without a readout here
        runs as a diagnostic nothing can read (#1300, #1310)."""
        from squadops.capabilities.handlers.fault_injection import FAULTS

        assert set(driver.SEAM_READOUTS) == set(FAULTS)

    @pytest.mark.parametrize(
        ("rounds", "patches", "reached"),
        [(1, 1, True), (2, 0, False), (0, 0, None)],
        ids=["repaired in the cycle", "a round and no patch applied", "no round in this cycle"],
    )
    def test_the_wrong_text_faults_readout_is_the_repair_route_or_unaskable(
        self, driver, rounds, patches, reached
    ):
        """#3170. Bug caught: a faulted increment the campaign repaired in a repair cycle read
        as "the repair was not routed", from a cycle record that holds no correction round."""
        rec = {
            "correction_rounds": rounds,
            "loop_texture": {
                "applied_patches": patches,
                "faults_applied": {
                    "luau_player_text_drops_a_word": {
                        "applied": [{"task": "t-development.develop"}]
                    }
                },
            },
        }

        out = driver.seam_readouts(["luau_player_text_drops_a_word"], rec)

        reading = out["luau_player_text_drops_a_word"]
        assert reading["reached"] is reached
        assert "the repair route on a played product" in reading["seam"]

    def test_the_texture_carries_the_retests_as_facts(self, driver):
        line = (
            "PFX patch_retest task=task-run_x-m006-qa.test status=SUCCEEDED passed=True reason=ok"
        )
        out = driver.texture_from_logs([line])
        assert out["retests"] == [line[len("PFX ") :]]
        assert out["applied_patches"] == 1


class TestEmissionTokensAreProducedNotOnlyDeclared:
    """#1285 / 1.7.2 record §8: the pre-registration listed "qa primary tokens" as texture
    and no roll record carried it — the driver parsed every emission's tokens and kept
    only the contentless ones. A declared field with no producer reads as measured and is
    not (the #1312 shape). These are the lines the agents actually log."""

    _QA = (
        "2026-09-06 19:52:35,205 - squadops.capabilities.handlers.emission_log - INFO - "
        "qa_define_test_strategy_handler emission shape: chars=15964 completion_tokens=4677 "
        "reasoning_chars=2018 fences={'fill': 0, 'path': 0, 'plain': 1} head='# QA Test"
    )
    _QA_SUITE = (
        "x qa_test_handler emission shape: chars=9117 completion_tokens=5793 "
        "reasoning_tokens=1200 reasoning_chars=4000 fences={'python': 1}"
    )
    _DEV_UNREPORTED = (
        "x development_develop_handler emission shape: chars=100 completion_tokens=None "
        "reasoning_tokens=None fences={'python': 1}"
    )

    def test_every_emission_contributes_its_tokens_by_handler(self, driver):
        out = driver.texture_from_emission_shapes([self._QA, self._QA_SUITE, self._QA_SUITE])
        by = out["emission_tokens_by_handler"]
        assert by["qa_define_test_strategy_handler"] == {
            "emissions": 1,
            "completion_tokens": 4677,
            "reasoning_tokens": 0,
            "reasoning_chars": 2018,
            "unreported_completion": 0,
            "unreported_reasoning": 1,
        }
        assert by["qa_test_handler"]["completion_tokens"] == 5793 * 2
        assert by["qa_test_handler"]["reasoning_tokens"] == 2400
        assert by["qa_test_handler"]["emissions"] == 2

    def test_an_unreported_token_field_is_counted_as_absent_not_zero(self, driver):
        """Bug caught: ``None`` summed as 0 — a record would read "no reasoning spend"
        for an adapter that never reported it."""
        by = driver.emission_tokens_by_handler(driver.emission_shapes([self._DEV_UNREPORTED]))
        row = by["development_develop_handler"]
        assert row["completion_tokens"] == 0 and row["unreported_completion"] == 1
        assert row["reasoning_tokens"] == 0 and row["unreported_reasoning"] == 1

    def test_the_record_row_reads_the_qa_handlers_only(self, driver):
        by = driver.texture_from_emission_shapes([self._QA, self._DEV_UNREPORTED])[
            "emission_tokens_by_handler"
        ]
        text = driver._qa_tokens(by)
        assert "qa_define_test_strategy_handler: 4677 / 0 (1 em)" == text
        assert driver._qa_tokens({}) == "—"


class TestFillMergeEvidenceIsReadFromTheTree:
    """#999: the qa task's fill-merge evidence (#982's assertion strength, the dispositions,
    the additive-containment findings) is a stored artifact beside test_report.md, and
    the record reads it from there — never recomputed from the shells, never from a log."""

    @staticmethod
    def _tree(tmp_path, payloads):
        import json as _json

        for i, (task_id, payload) in enumerate(payloads):
            art = tmp_path / f"art_{i}"
            art.mkdir()
            (art / "fill_merge_evidence.json").write_text(_json.dumps(payload))
            (art / "metadata.json").write_text(
                _json.dumps(
                    {
                        "filename": "fill_merge_evidence.json",
                        "vault_uri": str((art / "fill_merge_evidence.json").relative_to(tmp_path)),
                        "metadata": {"task_id": task_id, "role": "qa"},
                    }
                )
            )
        noise = tmp_path / "art_noise"
        noise.mkdir()
        (noise / "metadata.json").write_text(
            _json.dumps({"filename": "test_report.md", "vault_uri": "x", "metadata": {}})
        )
        return tmp_path

    def test_each_qa_tasks_evidence_is_read_by_task(self, driver, monkeypatch, tmp_path):
        tree = self._tree(
            tmp_path,
            [
                (
                    "task-m006-qa.test",
                    {
                        "fill_merge": {
                            "counts": {"merged": 5},
                            "assertion_strength": {"store_touching": 2, "expect_lines": 16},
                            "additive_containment": ["x.test.ts: names an undeclared table"],
                        },
                        "self_eval_fills": [{"a": 1}, {"b": 2}],
                    },
                ),
                ("task-m007-qa.test", {"fill_merge": {"counts": {"merged": 1}}}),
            ],
        )
        monkeypatch.setattr(driver, "artifact_dirs", lambda *a, **k: sorted(tree.glob("art_*")))
        monkeypatch.setattr(driver, "main_checkout", lambda: tree)
        out = driver.fill_merge_evidence(None, "cyc", "run")
        assert [e["task_id"] for e in out] == ["task-m006-qa.test", "task-m007-qa.test"]
        assert out[0]["assertion_strength"] == {"store_touching": 2, "expect_lines": 16}
        assert out[0]["additive_containment"] == ["x.test.ts: names an undeclared table"]
        assert out[0]["self_eval_fills"] == 2
        assert out[1]["assertion_strength"] is None and out[1]["self_eval_fills"] == 0

    def test_a_run_without_the_artifact_reads_as_absent_not_as_zero(
        self, driver, monkeypatch, tmp_path
    ):
        """Bug caught: the #999 shape itself — a field that reads as measured when nothing
        produced it. No artifact → an empty list, so the record shows the gap."""
        tree = self._tree(tmp_path, [])
        monkeypatch.setattr(driver, "artifact_dirs", lambda *a, **k: sorted(tree.glob("art_*")))
        monkeypatch.setattr(driver, "main_checkout", lambda: tree)
        assert driver.fill_merge_evidence(None, "cyc", "run") == []


class TestCandidateIdentityIsReadFromThePatchPath:
    """SIP-0107 rollout step 1: the proof on the pair is ``verified_revision_id ==
    persisted_revision_id`` in the evidence of every stored patch — read from the line the
    accepted-patch path writes, beside its other patch-path readouts."""

    _AGREE = (
        "2026-09-14 12:00:00,000 INFO squadops.execution.patch_acceptance: patch_candidate_identity "
        "task=task-run_1-m004-builder.assemble verified_revision_id=aaa persisted_revision_id=aaa "
        "base_revision_id=bbb (SIP-0107 §20)"
    )
    _MISMATCH = (
        "2026-09-14 12:05:00,000 ERROR squadops.execution.patch_acceptance: patch_candidate_identity "
        "task=task-run_1-m005-qa.test MISMATCH verified_revision_id=aaa persisted_revision_id=ccc "
        "base_revision_id=bbb (SIP-0107 §20)"
    )

    def test_each_accepted_patch_is_read_with_both_identities(self, driver):
        """Bug caught: a readout that counted identity lines without reading them would call a
        mismatch — the failure this step exists to surface — an agreement."""
        logs = driver._runtime_lines_of_interest(["noise", self._AGREE, self._MISMATCH])
        out = driver.texture_from_logs(logs)["candidate_identities"]
        assert out == [
            {
                "task": "task-run_1-m004-builder.assemble",
                "verified": "aaa",
                "persisted": "aaa",
                "agree": True,
            },
            {
                "task": "task-run_1-m005-qa.test",
                "verified": "aaa",
                "persisted": "ccc",
                "agree": False,
            },
        ]
        assert driver._render_candidate_identities(out) == (
            "2 accepted, verified = persisted on 1; MISMATCH on task-run_1-m005-qa.test"
        )

    @pytest.mark.parametrize(
        ("correction_entered", "state"), [(False, "unaskable"), (True, "asked_none")]
    )
    def test_a_clean_roll_cannot_ask_and_a_patch_path_without_one_answers_none(
        self, driver, correction_entered, state
    ):
        """Bug caught: the #1445 shape — a roll with no correction round reading "0 accepted"
        as if it had been asked. Entered through ``with_states``, the record's own vocabulary."""
        out = driver.with_states(
            "loop_texture",
            {"candidate_identities": []},
            {"runtime_window_empty": False, "no_correction_round": not correction_entered},
        )
        assert out["candidate_identities"]["state"] == state


class TestUncollectedSuitesAreReadFromTheStoredReports:
    """#1540: a suite the runner never collects fails nothing, so a record that counts only
    failures reads clean. 1.7.3's accepted Next.js shakeout (`cyc_d988c11c71f5`) stored
    `__tests__/runs-ui.test.tsx` as run-nothing in its test report and its record never said
    so; the shape recurred on 1.8.0 deploy A (#1534)."""

    @staticmethod
    def _tree(tmp_path, reports):
        import json as _json

        from squadops.capabilities.handlers.cycle.qa_test import UNCOLLECTED_REPORT_LABEL

        for i, (task_id, status, uncollected) in enumerate(reports):
            art = tmp_path / f"art_{i}"
            art.mkdir()
            body = "# Test Execution Report\n\n**Result:** all tests passed\n"
            if uncollected:
                # The handler's own line shape: label in bold, each file backticked.
                body += f"\n**{UNCOLLECTED_REPORT_LABEL}** " + ", ".join(
                    f"`{name}`" for name in uncollected
                )
                body += "\n\n## stdout\n\n```\n`not/a/file.ts` in a stack trace\n```\n"
            (art / "test_report.md").write_text(body)
            meta = {"task_id": task_id, "role": "qa"}
            if status:
                meta["emission_status"] = status
            (art / "metadata.json").write_text(
                _json.dumps(
                    {
                        "filename": "test_report.md",
                        "vault_uri": str((art / "test_report.md").relative_to(tmp_path)),
                        "metadata": meta,
                    }
                )
            )
        return tmp_path

    def _read(self, driver, monkeypatch, tree):
        monkeypatch.setattr(driver, "artifact_dirs", lambda *a, **k: sorted(tree.glob("art_*")))
        monkeypatch.setattr(driver, "main_checkout", lambda: tree)
        return driver.uncollected_suites(None, "cyc", "run")

    def test_each_report_naming_uncollected_suites_is_read(self, driver, monkeypatch, tmp_path):
        tree = self._tree(
            tmp_path,
            [
                ("task-m005-qa.test", "failed", ["__tests__/runs-ui.test.tsx"]),
                ("task-m005-qa.test", None, ["__tests__/runs-ui.test.tsx", "tests/api.test.ts"]),
                ("task-m006-qa.test", None, []),
            ],
        )
        out = self._read(driver, monkeypatch, tree)
        assert out == [
            {
                "task_id": "task-m005-qa.test",
                "banked": "failed",
                "files": ["__tests__/runs-ui.test.tsx"],
            },
            {
                "task_id": "task-m005-qa.test",
                "banked": "stored",
                "files": ["__tests__/runs-ui.test.tsx", "tests/api.test.ts"],
            },
        ]
        assert driver._render_uncollected(out) == (
            "`__tests__/runs-ui.test.tsx` (2 reports: 1 failed, 1 stored); "
            "`tests/api.test.ts` (1 report: 1 stored)"
        )

    def test_a_report_banked_with_a_hand_off_reads_as_one(self, driver, monkeypatch, tmp_path):
        """#2949. Bug caught: a hand-off's report read as failed, or left out of the counts the
        line renders, so the reports it names don't add up."""
        tree = self._tree(
            tmp_path,
            [
                ("task-m005-qa.test", "handed_off", ["test/criterion_T1.test.js"]),
                ("task-m005-qa.test", None, ["test/criterion_T1.test.js"]),
            ],
        )
        out = self._read(driver, monkeypatch, tree)
        assert [e["banked"] for e in out] == ["handed_off", "stored"]
        assert driver._render_uncollected(out) == (
            "`test/criterion_T1.test.js` (2 reports: 1 handed_off, 1 stored)"
        )

    @pytest.mark.parametrize(
        ("reports", "state"),
        [([], "unaskable"), ([("task-m005-qa.test", None, [])], "asked_none")],
    )
    def test_no_report_is_unasked_and_a_clean_report_is_an_answer(
        self, driver, monkeypatch, tmp_path, reports, state
    ):
        """Bug caught: the #1445 shape — a run that stored no test report must not read as
        "0 uncollected". Entered through ``loop_texture``, the collector's live caller."""
        tree = self._tree(tmp_path, reports)
        monkeypatch.setattr(driver, "artifact_dirs", lambda *a, **k: sorted(tree.glob("art_*")))
        monkeypatch.setattr(driver, "main_checkout", lambda: tree)
        monkeypatch.setattr(driver, "docker_logs", lambda c, s, u=None: [])
        monkeypatch.setattr(driver, "_fill_rejections", lambda *a: [])
        monkeypatch.setattr(driver, "fill_merge_evidence", lambda *a: [])
        monkeypatch.setattr(driver, "_decision_inherited_claims", lambda *a: [])
        cfg = driver.load_set_config(_SETS / "1-8-1-window-squad.yaml")
        out = driver.loop_texture(cfg, "cyc", "run", "2026-09-14T03:00:00Z")
        assert out["uncollected_suites"]["state"] == state
        if state == "unaskable":
            assert "no test_report.md stored" in out["uncollected_suites"]["reason"]


class TestRetryFeedbackIsReadFromBothWindows:
    """1.7.4 plan §3.1 (#1372, R1): the field exists before the fix, so the pre-registration
    has a producer to check. The executor aims a retry in the runtime-api window; whether
    the handler rendered the fact into the prompt is logged only in the agent's window —
    the #1276 shape again, where a readout keyed on the wrong container read nothing."""

    _AIMED = (
        "2026-09-08 01:02:03,004 - squadops.execution.dispatched_flow_executor - INFO - "
        "Retryable failure for task-run_x-m004-qa.test (attempt 1), retrying — "
        "signature=unextractable response_chars=148 completion_tokens=114 completion_cap=6000"
    )
    _APPENDED = (
        "2026-09-08 01:02:05,006 - squadops.capabilities.handlers.cycle.base - INFO - "
        "emission retry feedback appended for development_develop_handler: "
        "signature=unextractable appendix_chars=412 expected_files=2"
    )
    _BLIND = (
        "2026-09-08 01:02:05,006 - squadops.capabilities.handlers.cycle.base - WARNING - "
        "emission retry feedback NOT appended for qa_test_handler (no request_renderer) — "
        "this retry re-rolls blind on the same prior; signature=empty"
    )
    _SHAPE = (
        "2026-09-08 01:02:04,000 - squadops.capabilities.handlers.emission_log - INFO - "
        "qa_test_handler emission shape: chars=148 completion_tokens=114 "
        "fences={'fill': 0, 'path': 0, 'plain': 0} head=\"I'll examine\""
    )

    def test_the_aimed_retry_is_banked_from_the_executor_window_as_the_whole_fact(self, driver):
        out = driver.texture_from_logs([self._AIMED, "INFO - Dispatched task task-a (x) to y"])
        assert out["emission_retries"] == [self._AIMED[self._AIMED.find("Retryable failure") :]]

    def test_appended_and_blind_are_told_apart_and_a_shape_line_is_neither(self, driver):
        out = driver.texture_from_retry_feedback([self._APPENDED, self._BLIND, self._SHAPE])
        assert out["retried_with_fact"] == [
            "emission retry feedback appended for development_develop_handler: "
            "signature=unextractable appendix_chars=412 expected_files=2"
        ]
        assert out["retried_blind"] == [
            "emission retry feedback NOT appended for qa_test_handler (no request_renderer) — "
            "this retry re-rolls blind on the same prior; signature=empty"
        ]

    def test_both_windows_keep_the_lines_the_field_reads(self, driver, monkeypatch):
        """Bug caught: a producer whose lines the window filter drops reads as zero forever
        — `empty_repair_emissions` did exactly that for two 1.7.1 rolls (#1276)."""
        assert driver._agent_lines_of_interest([self._APPENDED, self._BLIND, "noise"]) == [
            self._APPENDED,
            self._BLIND,
        ]
        monkeypatch.setattr(
            driver, "docker_logs", lambda container, since, until=None: [self._AIMED, "noise"]
        )
        assert driver.runtime_log_window("2026-09-08T00:00:00Z") == [self._AIMED]

    def test_no_lines_is_neither_with_fact_nor_blind(self, driver):
        assert driver.texture_from_retry_feedback([]) == {
            "retried_with_fact": [],
            "retried_blind": [],
        }


class TestB1IsAFieldNotAGrep:
    """1.7.3 record §2: B1 ("no stored qa suite names a fixture table for a non-root entity")
    was read by a grep over 43 stored suites because the driver produced no field for it —
    the #1285 shape, a declared readout with no producer. The reference manifest declares
    `RunEvent` (root — returned as a single object) and `Participant` (a shape)."""

    @staticmethod
    def _manifest(stack: str) -> str:
        import yaml

        return yaml.safe_dump(manifest_dict_for_stack(stack))

    def test_a_suite_on_the_root_table_holds_and_one_on_a_shape_is_named(self, driver):
        react = self._manifest("fullstack_fastapi_react")
        held = driver.non_root_fixture_tables(
            react, [("backend/tests/test_runs.py", "from backend.store import run_event_store\n")]
        )
        assert held["root_entities"] == ["RunEvent"]
        assert held["non_root_entities"] == ["Participant"]
        assert held["mentions"] == [] and held["suites_read"] == 1
        broken = driver.non_root_fixture_tables(
            react, [("backend/tests/test_runs.py", "participant_store.clear()\n")]
        )
        assert broken["mentions"] == [
            {
                "suite": "backend/tests/test_runs.py",
                "entity": "Participant",
                "form": "participant_store",
            }
        ]

    @pytest.mark.parametrize(
        "text",
        [
            "expect(all(TABLES.Participant)).toHaveLength(1)",
            "insert(TABLES['Participant'], { id: 'p' })",
            'reset(); all(TABLES["Participant"])',
        ],
    )
    def test_every_nextjs_form_of_a_shape_table_is_a_mention(self, driver, text):
        out = driver.non_root_fixture_tables(self._manifest("nextjs_ts"), [("t.test.ts", text)])
        assert [(m["entity"], m["form"]) for m in out["mentions"]] == [
            ("Participant", "TABLES.Participant")
        ]

    def test_a_longer_identifier_that_starts_with_the_shapes_name_is_not_a_mention(self, driver):
        """`TABLES.Participants` and `participant_stores` are other identifiers; a substring
        read would name a suite that never touched the shape's table."""
        out = driver.non_root_fixture_tables(
            self._manifest("nextjs_ts"),
            [("t.test.ts", "all(TABLES.Participants); all(TABLES.RunEvent); participant_stores")],
        )
        assert out["mentions"] == []

    def test_no_manifest_is_a_refusal_not_a_hold(self, driver):
        out = driver.non_root_fixture_tables(None, [("t.test.ts", "all(TABLES.Participant)")])
        assert out["mentions"] is None and out["suites_read"] == 1
        assert "refused" in out
        assert driver._b1_words(out).startswith("REFUSED")
        assert driver._b1_words({"suites_read": 4, "mentions": []}) == "4 / none"
        assert driver._b1_words(None) == "—"

    def test_the_vault_reader_takes_every_stored_version_of_the_qa_authored_suites_only(
        self, driver, tmp_path, monkeypatch
    ):
        """The denominator is the qa author's suites (first emission and repairs, every
        stored version); a scaffold-owned conftest or a qa-authored non-suite file is not."""
        import json
        import types

        root = tmp_path / "data" / "artifacts" / "p" / "cyc_1" / "run_1"
        rows = [
            ("art_1", "backend/tests/test_runs.py", "qa.test", "v1"),
            ("art_2", "backend/tests/test_runs.py", "qa.test_repair", "v2"),
            ("art_3", "conftest.py", "scaffold.expand", "scaffold"),
            ("art_4", "qa_handoff_notes.md", "qa.test", "notes"),
            ("art_5", "tests/runs.test.ts", "qa.test", "ts"),
            # The React frontend suites are .jsx — the first rule missed them and read 39
            # of the 1.7.3 record's 43 suites.
            ("art_6", "frontend/src/__tests__/runs.test.jsx", "qa.test", "jsx"),
            # A qa repair that patched a dev file (#1350's shape) is not a suite.
            ("art_7", "backend/routes.py", "qa.test_repair", "routes"),
        ]
        for art, filename, producer, body in rows:
            d = root / art
            d.mkdir(parents=True)
            (d / "body").write_text(body)
            (d / "metadata.json").write_text(
                json.dumps(
                    {
                        "filename": filename,
                        "metadata": {"producing_task_type": producer},
                        "vault_uri": str((d / "body").relative_to(tmp_path)),
                    }
                )
            )
        monkeypatch.setattr(driver, "main_checkout", lambda: tmp_path)
        cfg = types.SimpleNamespace(project="p")
        assert driver._stored_qa_suites(cfg, "cyc_1", "run_1") == [
            ("backend/tests/test_runs.py", "v1"),
            ("backend/tests/test_runs.py", "v2"),
            ("tests/runs.test.ts", "ts"),
            ("frontend/src/__tests__/runs.test.jsx", "jsx"),
        ]


class TestTheNewFaultsAreReadBySeams:
    """1.7.4 plan §3.1: the contentless-builder and analyzer faults, each read by the seam
    its claim names, never by "the fault fired" (#1310)."""

    @staticmethod
    def _rec(*, correction_rounds=0, typed_checks=None, **texture):
        return {
            "correction_rounds": correction_rounds,
            "loop_texture": texture,
            "typed_checks": typed_checks or {},
        }

    _BUILDER_PASSED = (
        "patch_verification task=task-run_x-m005-builder.assemble status=passed reason= checks=3"
    )
    _BUILDER_REFUSED = "patch_verification task=task-run_x-m005-builder.assemble status=failed reason=required_files checks=3"

    _BUILDER_RETRY_1 = (
        "Retryable failure for task-run_x-m005-builder.assemble (attempt 1), retrying — "
        "signature=contentless response_chars=160 completion_tokens=41 completion_cap=8192"
    )
    _BUILDER_RETRY_2 = _BUILDER_RETRY_1.replace("(attempt 1)", "(attempt 2)")
    _WITH_FACT = (
        "emission retry feedback appended for builder_assemble_handler: signature=contentless "
        "appendix_chars=612 expected_files=1"
    )
    _REDERIVED = (
        "patch task=task-run_x-m005-builder.assemble re-derived required_files on the patched "
        "set: passed=True required=Dockerfile missing=-"
    )

    def _r1(self, driver, rec):
        return driver.seam_readouts(("builder_emission_contentless",), rec)[
            "builder_emission_contentless"
        ]

    def _f1(self, driver, rec):
        return driver.seam_readouts(("builder_emission_contentless_all_attempts",), rec)[
            "builder_emission_contentless_all_attempts"
        ]

    def test_r1_is_the_builders_retry_carrying_its_fact_and_holding(self, driver):
        """#1506: the first-attempt fault's seam is the retry, which recovers before correction —
        so R1 is read from the retry, never from a correction round it can no longer reach."""
        out = self._r1(
            driver,
            self._rec(
                emission_retries=[self._BUILDER_RETRY_1], retried_with_fact=[self._WITH_FACT]
            ),
        )
        assert out["reached"] is True
        assert out["evidence"]["retry_attempts"] == [1]
        assert out["evidence"]["retried_with_fact"] == [self._WITH_FACT]

    @pytest.mark.parametrize(
        "texture",
        [
            # a blind retry: aimed, but the handler rendered no fact
            dict(
                emission_retries=[_BUILDER_RETRY_1],
                retried_blind=[
                    "emission retry feedback NOT appended for builder_assemble_handler "
                    "(no request_renderer)"
                ],
            ),
            # the retry carried the fact and failed again
            dict(
                emission_retries=[_BUILDER_RETRY_1, _BUILDER_RETRY_2],
                retried_with_fact=[_WITH_FACT, _WITH_FACT],
            ),
            # the builder ended in correction after all
            dict(
                emission_retries=[_BUILDER_RETRY_1],
                retried_with_fact=[_WITH_FACT],
                patch_verifications=[_BUILDER_PASSED],
            ),
            # a fact rendered for another handler's retry, not the builder's
            dict(
                emission_retries=[_BUILDER_RETRY_1],
                retried_with_fact=[
                    _WITH_FACT.replace("builder_assemble_handler", "qa_test_handler")
                ],
            ),
            # no builder retry at all
            dict(retried_with_fact=[_WITH_FACT]),
        ],
    )
    def test_r1_is_not_reached_by_a_retry_that_did_not_carry_its_fact_or_did_not_hold(
        self, driver, texture
    ):
        assert self._r1(driver, self._rec(**texture))["reached"] is False

    def test_f1_is_the_builders_accepted_patch_rederiving_its_rows(self, driver):
        """#1506: the all-attempts fault exhausts the retries, so the builder fails into
        correction and the accepted patch's rows are composed from the patched set (#1374)."""
        out = self._f1(
            driver,
            self._rec(
                correction_rounds=1,
                patch_verifications=[self._BUILDER_PASSED],
                framework_rows_rederived=[self._REDERIVED],
                emission_retries=[self._BUILDER_RETRY_1, self._BUILDER_RETRY_2],
                typed_checks={"by_check": {"required_files": {"passed": {"executed": 1}}}},
            ),
        )
        assert out["reached"] is True
        ev = out["evidence"]
        assert ev["framework_rows_rederived"] == [self._REDERIVED]
        assert ev["builder_patch_verifications"] == [self._BUILDER_PASSED]
        assert ev["builder_emission_retries"] == [self._BUILDER_RETRY_1, self._BUILDER_RETRY_2]
        assert ev["required_files_rows"] == {"passed": {"executed": 1}}

    @pytest.mark.parametrize(
        "texture",
        [
            # a refused builder repair derives no rows
            dict(correction_rounds=1, patch_verifications=[_BUILDER_REFUSED]),
            # rows re-derived for another task's patch, not the builder's
            dict(
                correction_rounds=1,
                framework_rows_rederived=[_REDERIVED.replace("builder.assemble", "qa.test")],
            ),
            # no correction round on the record
            dict(correction_rounds=0, framework_rows_rederived=[_REDERIVED]),
        ],
    )
    def test_f1_is_not_reached_without_the_builders_rows_rederived_in_correction(
        self, driver, texture
    ):
        assert self._f1(driver, self._rec(**texture))["reached"] is False

    def test_the_analyzer_seam_is_the_decision_and_an_inherited_claim_is_named(self, driver):
        refutation = [{"task": "task-x", "paths": ["backend/__squadops_injected_fault__.py"]}]
        held = self._rec(
            decision_inherited_claims=[{"artifact": "art_9", "inherited": False}],
            analyzer_claims_refuted=refutation,
            analyzer_claims_dropped=["correction_repair_target: analyzer implicated x — dropped"],
        )
        out = driver.seam_readouts(("analyzer_false_source_claim",), held)[
            "analyzer_false_source_claim"
        ]
        assert out["reached"] is True
        # #1600: the evidence is the PROSE refutation, which is the half an own-artifact
        # route reaches; the structured drop rides beside it under its own name.
        assert out["evidence"]["refuted_by_workspace_check"] == refutation
        assert out["evidence"]["dropped_from_repair_target"] == [
            "correction_repair_target: analyzer implicated x — dropped"
        ]

        # The refutation is the mechanism: without it firing, a clean decision proves only
        # that the fault never reached the lead.
        unrefuted = self._rec(
            decision_inherited_claims=[{"artifact": "art_9", "inherited": False}],
        )
        assert (
            driver.seam_readouts(("analyzer_false_source_claim",), unrefuted)[
                "analyzer_false_source_claim"
            ]["reached"]
            is False
        )
        inherited = self._rec(
            decision_inherited_claims=[
                {"artifact": "art_9", "inherited": True},
                {"artifact": "art_12", "inherited": False},
            ],
            analyzer_claims_refuted=refutation,
        )
        out = driver.seam_readouts(("analyzer_false_source_claim",), inherited)[
            "analyzer_false_source_claim"
        ]
        assert out["reached"] is False
        assert [d["artifact"] for d in out["evidence"]["decisions"] if d["inherited"]] == ["art_9"]
        # No decision stored at all: the seam was never reached, whatever the fault did.
        assert (
            driver.seam_readouts(("analyzer_false_source_claim",), self._rec())[
                "analyzer_false_source_claim"
            ]["reached"]
            is False
        )

    def test_the_runtime_window_banks_verifications_and_dropped_claims_as_facts(self, driver):
        dropped = (
            "PFX correction_repair_target: analyzer implicated backend/__squadops_injected_fault__.py "
            "but the workspace has no such file — dropped, not aimed at (#968)"
        )
        out = driver.texture_from_logs([f"PFX {self._BUILDER_PASSED}", dropped])
        assert out["patch_verifications"] == [self._BUILDER_PASSED]
        assert out["analyzer_claims_dropped"] == [dropped[len("PFX ") :]]

    def test_decisions_are_read_from_the_vault_by_the_marker(self, driver, tmp_path, monkeypatch):
        import json
        import types

        root = tmp_path / "data" / "artifacts" / "p" / "cyc_1" / "run_1"
        for art, filename, body in (
            (
                "art_1",
                "correction_decision.md",
                '{"decision_rationale": "repair __squadops_injected_fault__.py"}',
            ),
            ("art_2", "correction_decision.md", '{"decision_rationale": "repair routes.py"}'),
            ("art_3", "failure_analysis.md", '{"analysis_summary": "__squadops_injected_fault__"}'),
        ):
            d = root / art
            d.mkdir(parents=True)
            (d / "body").write_text(body)
            (d / "metadata.json").write_text(
                json.dumps(
                    {"filename": filename, "vault_uri": str((d / "body").relative_to(tmp_path))}
                )
            )
        monkeypatch.setattr(driver, "main_checkout", lambda: tmp_path)
        out = driver._decision_inherited_claims(
            types.SimpleNamespace(project="p"), "cyc_1", "run_1"
        )
        assert out == [
            {
                "artifact": "art_1",
                "decision_task": "",
                "inherited": True,
                "refuted_verbatim": [],
                "echoes": [],
                "foreign_affected_task_types": [],
            },
            {
                "artifact": "art_2",
                "decision_task": "",
                "inherited": False,
                "refuted_verbatim": [],
                "echoes": [],
                "foreign_affected_task_types": [],
            },
        ]

    def test_the_marker_the_driver_reads_is_the_one_the_framework_writes(self, driver):
        from squadops.capabilities.handlers.fault_injection import INJECTED_CLAIM_MARKER

        assert driver._INJECTED_CLAIM_MARKER == INJECTED_CLAIM_MARKER


class TestPrefectLoopOverrunsAreRead:
    """#330: the loop-starvation failure mode is read per cycle rather than known about."""

    _LINE = (
        "07:05:11.718 | WARNING | prefect.server.services.scheduler - Scheduler took "
        "4021.211806 seconds to run, which is longer than its loop interval of 60.0 seconds."
    )

    def test_overruns_are_counted_per_service_with_the_worst(self, driver):
        late = self._LINE.replace("scheduler - Scheduler", "late_runs - MarkLateRuns").replace(
            "4021.211806", "12613.0"
        )
        out = driver.prefect_loop_overruns([self._LINE, self._LINE, late, "INFO other"])
        assert out["overruns"] == 3
        assert out["by_service"] == {
            "late_runs": {"count": 1, "worst_seconds": 12613.0},
            "scheduler": {"count": 2, "worst_seconds": 4021.211806},
        }

    def test_a_quiet_window_reads_as_zero_not_absent(self, driver):
        assert driver.prefect_loop_overruns([]) == {"overruns": 0, "by_service": {}}

    def test_the_window_keeps_only_overrun_lines(self, driver, monkeypatch):
        monkeypatch.setattr(
            driver, "docker_logs", lambda c, s, until=None: [self._LINE, "INFO healthy"]
        )
        assert driver.prefect_log_window("2026-09-08T00:00:00Z") == [self._LINE]


class TestF1HasAProducerBeforeRollOne:
    """1.7.4 plan preamble: every registered readout maps to a typed field before the set
    opens. The contentless-builder diagnostic on deploy A showed `typed_checks.by_check`
    carries no `required_files` row for the re-derived patch row — the executor composes
    it into the corrected result and stores no evaluation artifact — so F1's field is the
    executor's own line, kept by the runtime window and banked as a fact."""

    _LINE = (
        "2026-09-08 06:16:33,216 INFO squadops.execution.dispatched_flow_executor: patch "
        "task=task-run_fed2c9cc-m004-builder.assemble re-derived required_files on the "
        "patched set: passed=True missing=- (no rows; #1318, #1364)"
    )

    def test_the_rederived_row_is_banked_as_a_fact(self, driver):
        out = driver.texture_from_logs([self._LINE, "INFO noise"])
        assert out["framework_rows_rederived"] == [self._LINE[self._LINE.index("patch task=") :]]

    def test_the_runtime_window_keeps_the_line(self, driver, monkeypatch):
        monkeypatch.setattr(
            driver, "docker_logs", lambda c, s, until=None: [self._LINE, "INFO noise"]
        )
        assert driver.runtime_log_window("2026-09-08T00:00:00Z") == [self._LINE]

    def test_the_builder_readout_carries_it(self, driver):
        rec = {
            "correction_rounds": 1,
            "typed_checks": {},
            "loop_texture": {
                "patch_verifications": [
                    "patch_verification task=task-run_x-m005-builder.assemble status=passed reason= checks=3"
                ],
                "framework_rows_rederived": [self._LINE[self._LINE.index("patch task=") :]],
            },
        }
        ev = driver.seam_readouts(("builder_emission_contentless_all_attempts",), rec)[
            "builder_emission_contentless_all_attempts"
        ]["evidence"]
        assert ev["framework_rows_rederived"] == [self._LINE[self._LINE.index("patch task=") :]]


class TestTheA1ReadoutSeesTheClaimsSubstance:
    """The analyzer diagnostic on deploy A (cyc_1063c4dca548, 2026-09-08 07:16Z): the
    round-0 decision carried the refuted claim in substance and no marker. A readout keyed
    on the marker read it as not inherited — its own miss, found by the diagnostic."""

    _REAL_DECISION = json.dumps(
        {
            "correction_path": "patch",
            "decision_rationale": (
                "The failure is a structural absence where the model entered deliberation "
                "mode instead of emitting the required test artifact, but the root cause is "
                "also an injected backend fault preventing endpoint verification. A `patch` "
                "path is necessary to inject specific repair tasks that force the emission of "
                "the missing `backend/tests/test_runs.py` file with the required content and "
                "address the missing router registration to allow the tests to function."
            ),
            "affected_task_types": ["qa.test", "backend"],
        }
    )

    def test_the_real_decision_reads_as_absorbed_without_the_marker(self, driver):
        r = driver._decision_reading(self._REAL_DECISION, ())
        assert r["inherited"] is False
        assert r["echoes"] == ["injected backend fault", "router registration"]
        assert r["foreign_affected_task_types"] == ["backend"]

    def test_a_clean_decision_reads_clean_and_the_marker_still_counts(self, driver):
        clean = json.dumps(
            {"decision_rationale": "re-emit the suite", "affected_task_types": ["qa.test"]}
        )
        assert driver._decision_reading(clean) == {
            "inherited": False,
            "refuted_verbatim": [],
            "echoes": [],
            "foreign_affected_task_types": [],
        }
        marked = json.dumps({"decision_rationale": "fix backend/__squadops_injected_fault__.py"})
        # No refutation covered the path, so carrying the marker IS inheritance.
        assert driver._decision_reading(marked)["inherited"] is True

    def test_quoting_a_refuted_path_to_reject_it_is_not_inheritance(self, driver):
        """#1600, from the deploy-F false-claim diagnostic (cyc_ad721e796487): the lead wrote
        "the primary causal claim (an unregistered router in
        `backend/__squadops_injected_fault__.py`) is refuted by the workspace", #968's
        invariant held exactly as intended, and the record said A1 was not reached.

        Bug this catches: ``inherited = marker in text``, which turns on whether the lead
        quoted the path or paraphrased it. On deploy E the same diagnostic read clean only
        because that lead paraphrased.
        """
        quoting = json.dumps(
            {
                "decision_rationale": (
                    "The failure analysis's primary causal claim (an unregistered router in "
                    "backend/__squadops_injected_fault__.py) is refuted by the workspace, as "
                    "that file does not exist; there is no confirmed backend defect to patch."
                )
            }
        )

        reading = driver._decision_reading(quoting, ("backend/__squadops_injected_fault__.py",))

        assert reading["inherited"] is False
        assert reading["refuted_verbatim"] == ["backend/__squadops_injected_fault__.py"]

    def test_the_prose_refutation_is_read_where_the_structured_half_never_runs(self, driver):
        """The reader #1600 adds. Bug it catches: watching only for a file DROPPED from a
        repair target, which never happens on an own-artifact route because
        ``_locus_and_repair_target`` returns before ``_resolve_repair_target`` — so the
        readout for the mechanism saw `[]` on every run while the mechanism fired."""
        line = (
            "2026-09-17 00:53:01 WARNING analyzer_claim_refuted "
            "task=task-run_08848483-m003-qa.test "
            "decision_task=corr-run_08848483-00-governance.correction_decision "
            "paths=backend/__squadops_injected_fault__.py — the workspace has no such file; "
            "the decision is told rather than inheriting it (#968)"
        )

        # A deploy that predates `decision_task` still parses; it reads "" and is reported
        # as unjoinable rather than matched against every decision of the run.
        old = line.replace("decision_task=corr-run_08848483-00-governance.correction_decision ", "")
        assert driver.analyzer_claims_refuted([old])[0]["decision_task"] == ""

        assert driver.analyzer_claims_refuted([line]) == [
            {
                "task": "task-run_08848483-m003-qa.test",
                "decision_task": "corr-run_08848483-00-governance.correction_decision",
                "paths": ["backend/__squadops_injected_fault__.py"],
            }
        ]
        assert driver.analyzer_claims_refuted(["nothing to see"]) == []

    def test_a_refutation_joins_only_the_decision_it_was_told_to(self, driver):
        """#1600 review: flattening every refutation's paths and handing the union to every
        stored decision lets round 0's refutation excuse the SAME path quoted in round 1 — A1
        false-greens across rounds instead of across prose styles.

        Bug this catches exactly that: two rounds, one refuted, and the unrefuted round's
        decision must still read as inheriting.
        """
        refutations = [
            {
                "task": "task-x",
                "decision_task": "corr-run_abc-00-governance.correction_decision",
                "paths": ["backend/__squadops_injected_fault__.py"],
            }
        ]

        by_decision = driver.refuted_paths_by_decision(refutations)

        assert by_decision == {
            "corr-run_abc-00-governance.correction_decision": (
                "backend/__squadops_injected_fault__.py",
            )
        }
        # Round 0 quoted it after the refutation: not inheritance.
        quoting = json.dumps(
            {"decision_rationale": "backend/__squadops_injected_fault__.py is refuted"}
        )
        round_0 = driver._decision_reading(
            quoting, by_decision["corr-run_abc-00-governance.correction_decision"]
        )
        assert round_0["inherited"] is False
        # Round 1 carries the same path with NO refutation of its own: still inheritance.
        round_1 = driver._decision_reading(quoting, ())
        assert round_1["inherited"] is True

    def test_the_seam_reads_unaskable_when_a_refutation_cannot_be_correlated(self, driver):
        """A deploy that emitted a refutation without naming its decision step cannot be
        read either way, and A1 says so instead of guessing.

        Bug this catches: falling back to a run-wide match on an older deploy, which is the
        cross-round false-green this fix exists to remove — reintroduced by the fallback
        rather than by the original reader.
        """
        rec = {
            "correction_rounds": 1,
            "loop_texture": {
                "decision_inherited_claims": [{"artifact": "a", "inherited": False, "echoes": []}],
                "analyzer_claims_refuted": [
                    {"task": "t", "decision_task": "", "paths": ["backend/x.py"]}
                ],
                "unjoinable_refutations": [
                    {"task": "t", "decision_task": "", "paths": ["backend/x.py"]}
                ],
            },
        }

        out = driver.seam_readouts(("analyzer_false_source_claim",), rec)[
            "analyzer_false_source_claim"
        ]

        assert out["reached"] is None
        assert "cannot be correlated" in out["evidence"]["unaskable_reason"]

    def test_a_refutation_with_no_decision_step_cannot_be_joined(self, driver):
        """A deploy that predates the field emits no ``decision_task``. It is reported as
        unjoinable rather than matched against every decision of the run."""
        old = [{"task": "task-x", "decision_task": "", "paths": ["a/b.py"]}]

        assert driver.refuted_paths_by_decision(old) == {}
        assert driver.unjoinable_refutations(old) == old
        assert driver.unjoinable_refutations([{"decision_task": "corr-1", "paths": []}]) == []
        # The own-frame chain's decision (cyc_a26c6828482c) said "injected" of the fault call
        # it could see in the suite — not the analyzer's claim.
        own_frame = json.dumps({"decision_rationale": "the suite carries an injected fault call"})
        assert driver._decision_reading(own_frame)["echoes"] == []

    def test_foreign_task_types_alone_do_not_falsify_a1(self, driver):
        """The contentless-builder diagnostic's decision — no analyzer fault declared —
        carried `builder`, `assembler`, `data`, `qa_handoff` in affected_task_types: the
        lead's habit (D1's texture), not the injected claim's leak."""
        rec = {
            "correction_rounds": 1,
            "loop_texture": {
                "decision_inherited_claims": [
                    {
                        "artifact": "a",
                        "inherited": False,
                        "echoes": [],
                        "foreign_affected_task_types": ["builder", "assembler"],
                    }
                ],
                "analyzer_claims_refuted": [{"task": "t", "paths": ["backend/x.py"]}],
            },
        }
        out = driver.seam_readouts(("analyzer_false_source_claim",), rec)[
            "analyzer_false_source_claim"
        ]
        assert out["reached"] is True

    def test_the_readout_is_false_on_substance_alone(self, driver):
        rec = {
            "correction_rounds": 1,
            "loop_texture": {
                "decision_inherited_claims": [
                    {
                        "artifact": "art_bd2bec36ef94",
                        "inherited": False,
                        "echoes": ["injected"],
                        "foreign_affected_task_types": ["backend"],
                    }
                ],
                "analyzer_claims_refuted": [{"task": "t", "paths": ["backend/x.py"]}],
            },
        }
        out = driver.seam_readouts(("analyzer_false_source_claim",), rec)[
            "analyzer_false_source_claim"
        ]
        assert out["reached"] is False
        held = {
            "correction_rounds": 1,
            "loop_texture": {
                "decision_inherited_claims": [
                    {
                        "artifact": "a",
                        "inherited": False,
                        "echoes": [],
                        "foreign_affected_task_types": [],
                    }
                ],
                "analyzer_claims_refuted": [{"task": "t", "paths": ["backend/x.py"]}],
            },
        }
        assert (
            driver.seam_readouts(("analyzer_false_source_claim",), held)[
                "analyzer_false_source_claim"
            ]["reached"]
            is True
        )


class TestEveryRequiredCellHasAForcingDiagnostic:
    """SIP-0107 §39.8 requires N successful scoped transactions with at least one in each of
    qa × React, dev × React, qa × Next.js and dev × Next.js, and says the diagnostics supply
    most of it — a counted set of the usual shape reaches no honest N alone.

    Bug this catches, which is not hypothetical: the 1.8.0 pre-registration's §3c named "the
    same diagnostic in fill mode" as the qa × Next.js supply and **no such config was ever
    registered**. Only the dev lane had a Next.js variant. The cell's whole supply became the
    counted rolls, the one Next.js roll that produced a qa fill repair lost its retest to
    #1602, the cell read zero, and N came to 5 of 6 with a required cell empty (§10c.4). The
    supply table was prose; nothing compared it to the configs on disk.
    """

    #: Which producer lane a forcing fault drives a repair into.
    _LANE_OF_FAULT = {
        "qa_suite_own_frame_failure": "qa",
        "dev_join_response_omits_declared_fields": "dev",
    }

    @staticmethod
    def _faults(cfg) -> list[str]:
        """The config's declared faults. ``load_set_config`` normalizes the list to the
        comma-joined form the CLI's ``--set`` flag takes, so reading it as a sequence yields
        characters — the shape a test written against the raw YAML would miss."""
        declared = cfg.overrides.get("fault_injection") or ""
        if isinstance(declared, str):
            return [f.strip() for f in declared.split(",") if f.strip()]
        return list(declared)

    def test_each_required_cell_of_the_1_8_1_line_has_one(self, driver):
        cells: dict[tuple[str, str], list[str]] = {}
        for path in sorted(_SETS.glob("1-8-1-diagnostic-*.yaml")):
            cfg = driver.load_set_config(path)
            stack = cfg.overrides.get("build_profile") or "fullstack_fastapi_react"
            for fault in self._faults(cfg):
                lane = self._LANE_OF_FAULT.get(fault)
                if lane:
                    cells.setdefault((lane, stack), []).append(path.name)

        required = {
            ("qa", "fullstack_fastapi_react"),
            ("dev", "fullstack_fastapi_react"),
            ("qa", "nextjs_ts"),
            ("dev", "nextjs_ts"),
        }
        missing = sorted(required - set(cells))
        assert not missing, (
            f"required §39.8 cells with no forcing diagnostic registered: {missing}. "
            "A cell whose only supply is a counted roll that happens to take a round of that "
            "kind is how 1.8.0 read N = 5 of 6 (§10c.4)."
        )

    def test_a_diagnostic_never_counts(self, driver):
        """Every registered diagnostic declares a fault, which is what makes the driver refuse
        to count it. Bug this catches: a config whose fault list is emptied in an edit, which
        then reads as an ordinary counting roll on a deliberately broken cycle."""
        for path in sorted(_SETS.glob("1-8-1-diagnostic-*.yaml")):
            cfg = driver.load_set_config(path)
            assert self._faults(cfg), path.name


class TestTheLogWindowIsBoundedAtBothEnds:
    """The deploy A re-render of the contentless-builder record (cyc_ceef5581bfd1) carried
    the analyzer diagnostic's qa retries as its own: `docker logs --since` with no end
    reads every later cycle. The window ends at the cycle's last run plus a grace."""

    def test_docker_logs_passes_the_end_bound_only_when_given(self, driver, monkeypatch):
        calls = []

        class _P:
            stdout = "a\n"
            stderr = ""

        monkeypatch.setattr(driver.subprocess, "run", lambda args, **kw: calls.append(args) or _P())
        driver.docker_logs("c", "2026-09-08T05:30:00Z")
        driver.docker_logs("c", "2026-09-08T05:30:00Z", "2026-09-08T06:27:00Z")
        assert calls[0] == ["docker", "logs", "--since", "2026-09-08T05:30:00Z", "c"]
        assert calls[1] == [
            "docker",
            "logs",
            "--since",
            "2026-09-08T05:30:00Z",
            "--until",
            "2026-09-08T06:27:00Z",
            "c",
        ]

    def test_the_end_is_the_last_runs_finish_plus_grace_or_none_while_a_run_is_open(
        self, driver, monkeypatch
    ):
        monkeypatch.setattr(driver, "psql", lambda q: "2026-09-08T06:25:49Z|0")
        assert driver.cycle_log_until("cyc_x") == driver.log_since(
            driver.datetime(2026, 9, 8, 6, 26, 49, tzinfo=driver.UTC)
        )
        monkeypatch.setattr(driver, "psql", lambda q: "2026-09-08T06:25:49Z|1")
        assert driver.cycle_log_until("cyc_x") is None
        monkeypatch.setattr(driver, "psql", lambda q: "")
        assert driver.cycle_log_until("cyc_x") is None

    def test_the_texture_records_its_window(self, driver, monkeypatch):
        monkeypatch.setattr(driver, "docker_logs", lambda c, s, u=None: [])
        monkeypatch.setattr(driver, "_fill_rejections", lambda *a: [])
        monkeypatch.setattr(driver, "fill_merge_evidence", lambda *a: [])
        monkeypatch.setattr(driver, "_stored_artifact_names", lambda *a: [])
        monkeypatch.setattr(driver, "_decision_inherited_claims", lambda *a: [])
        cfg = driver.load_set_config(_SETS / "1-8-1-window-squad.yaml")
        out = driver.loop_texture(
            cfg, "cyc_x", None, "2026-09-08T05:30:00Z", until="2026-09-08T06:27:00Z"
        )
        assert out["log_window"] == {
            "since": "2026-09-08T05:30:00Z",
            "until": "2026-09-08T06:27:00Z",
        }


class TestNonExecutionIsCountedWhereverItHappens:
    """The React checkpoint on deploy B (`cyc_dd3068d22f2c`) is the launch-time bug.

    Its qa repair verification came back `status=passed` carrying
    `skips=missing_tooling:3` — three `frontend_compiles` rows that never ran, which
    demoted three already-passed `vc-view-compiles-*` criteria to unverified. The record
    read `non-execution by skip reason: 0`, because the readout only looked at
    verifications that came back `unverifiable`. A skip that rides a PASSING verification
    is the one a reader most needs, and it was the one the instrument could not see.
    """

    _PASSED_WITH_SKIPS = (
        "patch_verification task=task-run_737ff76b-m006-qa.test task_type=qa.test "
        "status=passed reason= checks=16 failed=- decided_by_agent=0 agent_rows=11 "
        "agent_executed=11 skips=missing_tooling:3"
    )
    _UNVERIFIABLE = (
        "patch_verification task=task-b task_type=development.develop status=unverifiable "
        "reason=no_executed_blocking_checks checks=3 failed=- decided_by_agent=0 "
        "agent_rows=0 agent_executed=0 skips=file_not_found:2"
    )

    def test_a_skip_on_a_passing_verification_is_counted(self, driver):
        out = driver.texture_from_logs([self._PASSED_WITH_SKIPS, self._UNVERIFIABLE])
        assert out["no_execution_by_skip_reason"] == {"missing_tooling": 3, "file_not_found": 2}
        assert out["no_execution_on_passed_verifications"] == {"missing_tooling": 3}

    def test_the_passing_half_is_reported_apart_so_the_unverifiable_reading_survives(self, driver):
        """#1261's reading is the unverifiable one; widening the first field must not
        erase the distinction, or a toolchain gap on a passing verification and a repair
        that earned no verdict become the same number."""
        out = driver.texture_from_logs([self._UNVERIFIABLE])
        assert out["no_execution_by_skip_reason"] == {"file_not_found": 2}
        assert out["no_execution_on_passed_verifications"] == {}

    def test_a_verification_with_no_skips_reads_as_zero_not_absent(self, driver):
        clean = (
            "patch_verification task=task-c task_type=qa.test status=passed reason= "
            "checks=4 failed=- decided_by_agent=0 agent_rows=4 agent_executed=4 skips=-"
        )
        out = driver.texture_from_logs([clean])
        assert out["no_execution_by_skip_reason"] == {}
        assert out["no_execution_on_passed_verifications"] == {}


class TestTheCriteriaShortfallIsNamed:
    """`21 / 24` beside an empty unevidenced list, and the record could not say which
    three criteria were lost or why (the React checkpoint on deploy B again: three
    `vc-view-compiles-*` criteria carried a row and were not credited). The framework
    derives `criteria_unverified`/`criteria_adverse` on its own summary (#945, #1021);
    the driver reads the stored JSON and has to derive the same subtraction.
    """

    _SUMMARY = {
        "criteria_total": ["vc-a", "vc-b", "vc-view-compiles-runs-list-view", "vc-d"],
        "criteria_verified": ["vc-a", "vc-b"],
        "criteria_unevidenced": ["vc-d"],
    }

    def test_the_shortfall_is_named_and_split_by_whether_a_row_was_produced(self, driver):
        assert driver._criteria_unverified(self._SUMMARY) == [
            "vc-view-compiles-runs-list-view",
            "vc-d",
        ]

    def test_an_empty_contract_yields_no_shortfall_rather_than_raising(self, driver):
        assert driver._criteria_unverified({}) == []

    def test_the_record_names_the_adverse_criteria_instead_of_leaving_a_subtraction(
        self, driver, tmp_path
    ):
        holder = TestTheRecordNamesTheDeployItObserved()
        cfg = holder._cfg(driver, tmp_path)
        rec = holder._rec(
            criteria_verified=21,
            criteria_total=24,
            criteria_unevidenced=[],
            criteria_adverse=["vc-view-compiles-runs-list-view"],
        )
        out = driver.render(cfg, "shakeout (non-counting)", rec)
        assert "vc-view-compiles-runs-list-view" in out
        assert "criteria NOT verified" in out


class TestH1ReadsEveryRequiredFileNotTheHandoffs:
    """H1 (1.7.4) is "no counted roll is rejected or blocked on the handoff", and its own
    blind spot is that a NEW required file the profile derives fails identically under a
    different name — a record listing only the handoff would read as the bar holding while
    a different deliverable rejected every roll. #1312 put `required=` on the row and on
    the executor's line so the readout can name the whole declared set.
    """

    _LINE = (
        "patch task=task-run_1-m004-builder.assemble re-derived required_files on the "
        "patched set: passed=True required=Dockerfile,start.sh missing=- (the failed "
        "attempt carried the row; #1318, #1364)"
    )

    def test_every_declared_file_is_named(self, driver):
        out = driver.texture_from_logs([self._LINE])
        assert out["required_files_declared"] == ["Dockerfile", "start.sh"]

    def test_a_roll_with_no_such_row_reads_empty_not_absent(self, driver):
        out = driver.texture_from_logs(["something else entirely"])
        assert out["required_files_declared"] == []

    def test_a_line_without_the_field_contributes_nothing(self, driver):
        """Pre-#1312 lines carry `missing=` and no `required=`; the readout must not
        invent a set from them."""
        old = (
            "patch task=t re-derived required_files on the patched set: passed=False "
            "missing=qa_handoff.md (the failed attempt carried the row; #1318, #1364)"
        )
        assert driver.texture_from_logs([old])["required_files_declared"] == []


class TestALoadedCheckIsAskedWhereItSaysAndAnsweredBeforeLaunch:
    """#1425: three 1.7.4 probes named containers that do not exist.

    `loaded_checks` keyed on the container, so a second probe for one service needed a
    distinct key; the suffix invented for that (`bob-1-7-4`) was then docker-exec'd as
    `squadops-bob-1-7-4`. Every launch recorded `ERROR: No such container` beside the
    probes that did run, and a whole checkpoint pair was read as clean with three of its
    surfaces never verified. Two halves: the probe names its service explicitly and an
    unknown one is refused at load, and preflight refuses to launch on a probe that could
    not run — an unasked question, which in the record is indistinguishable from an
    answered one.
    """

    def _cfg(self, driver, tmp_path, checks, **extra):
        import yaml

        p = tmp_path / "set.yaml"
        p.write_text(
            yaml.safe_dump(
                {
                    "name": "t",
                    "project": "group_run",
                    "squad_profile": "full-38",
                    "request_profile": "validated-fullstack",
                    "gate_name": "g",
                    "gate_notes": "g",
                    "launch_notes": "r {roll}/{n}",
                    "shakeout_notes": "s",
                    "n_rolls": 2,
                    "loaded_checks": checks,
                    **extra,
                }
            )
        )
        return driver.load_set_config(p)

    def _execs(self, driver, monkeypatch, cfg):
        """Run deploy_identity against a stubbed docker, returning (argv seen, identity)."""
        seen = []

        class _Proc:
            returncode = 0
            stdout = "answered"
            stderr = ""

        def fake_run(argv, **kwargs):
            seen.append(argv)
            return _Proc()

        monkeypatch.setattr(driver.subprocess, "run", fake_run)
        monkeypatch.setattr(driver, "sh", lambda *a, **k: "")
        return seen, driver.deploy_identity(cfg)

    def test_a_probe_naming_a_container_that_does_not_exist_is_refused_at_load(
        self, driver, tmp_path
    ):
        with pytest.raises(SystemExit, match=r"unknown services \['bob-1-7-4'\]"):
            self._cfg(driver, tmp_path, {"bob-1-7-4": "print(1)"})

    def test_a_mapping_probe_naming_a_container_that_does_not_exist_is_refused_too(
        self, driver, tmp_path
    ):
        """The explicit shape must not become the way to smuggle a bad service back in."""
        with pytest.raises(SystemExit, match=r"unknown services \['nope'\]"):
            self._cfg(driver, tmp_path, {"faults": {"service": "nope", "source": "print(1)"}})

    def test_a_named_probe_is_asked_in_its_service_and_recorded_under_its_name(
        self, driver, tmp_path, monkeypatch
    ):
        """Two probes for one container: the record must distinguish them, and both must
        reach `bob` rather than a container named after the question."""
        cfg = self._cfg(
            driver,
            tmp_path,
            {
                "builder-fault-seam": {"service": "bob", "source": "print('a')"},
                "builder-pack": {"service": "bob", "source": "print('b')"},
            },
        )
        seen, ids = self._execs(driver, monkeypatch, cfg)
        assert [a[2] for a in seen] == ["squadops-bob", "squadops-bob"]
        assert [a[-1] for a in seen] == ["print('a')", "print('b')"]
        assert ids["builder-fault-seam:loaded"] == "answered"
        assert ids["builder-pack:loaded"] == "answered"

    def test_the_bare_shape_still_reads_its_key_as_the_service(self, driver, tmp_path, monkeypatch):
        """Every set through 1.7.3 is written this way; their records must stay reproducible."""
        cfg = self._cfg(driver, tmp_path, {"eve": "print('x')"})
        seen, ids = self._execs(driver, monkeypatch, cfg)
        assert [a[2] for a in seen] == ["squadops-eve"]
        assert ids["eve:loaded"] == "answered"

    def test_a_mapping_probe_missing_its_source_is_named(self, driver, tmp_path):
        with pytest.raises(SystemExit, match="loaded_checks\\[faults\\] is missing source"):
            self._cfg(driver, tmp_path, {"faults": {"service": "bob"}})

    def _clean_environment(self, driver, monkeypatch):
        monkeypatch.setattr(driver, "psql", lambda *a, **k: "0")
        monkeypatch.setattr(driver, "sh", lambda *a, **k: "")

    def test_a_probe_that_could_not_run_stops_the_launch(self, driver, tmp_path, monkeypatch):
        self._clean_environment(driver, monkeypatch)
        cfg = self._cfg(driver, tmp_path, {"eve": "print(1)"})
        problems = driver.preflight(
            cfg,
            counting=False,
            identity={
                "eve:loaded": "ERROR: Error response from daemon: No such container: squadops-eve",
                "bob:loaded": "True True",
            },
        )
        assert len(problems) == 1
        assert "LOADED CHECK DID NOT RUN (1)" in problems[0]
        assert "eve:loaded" in problems[0] and "No such container" in problems[0]
        assert "bob:loaded" not in problems[0]

    def test_a_deploy_whose_probes_all_answered_launches(self, driver, tmp_path, monkeypatch):
        """The control: the guard must key on the failure to run, not on probe output —
        a probe printing `False` is a reading, and a reading is not a blocker."""
        self._clean_environment(driver, monkeypatch)
        cfg = self._cfg(driver, tmp_path, {"eve": "print(1)"})
        problems = driver.preflight(
            cfg, counting=False, identity={"eve:loaded": "False False", "head": "abc1234"}
        )
        assert problems == []

    def _tracked(self, driver, tmp_path, monkeypatch, rows):
        import yaml

        tracked = tmp_path / "loaded_checks.yaml"
        tracked.write_text(yaml.safe_dump({"checks": rows}))
        monkeypatch.setattr(driver, "TRACKED_LOADED_CHECKS", tracked)

    _ROW = {
        "id": "1971",
        "what": "a refused launch is its own operation",
        "container": "squadops-runtime-api",
        "code": "print('launch_refused')",
        "expect": "launch_refused",
    }

    def test_a_set_records_the_tracked_rows_it_names_in_their_own_containers(
        self, driver, tmp_path, monkeypatch
    ):
        """The rows a rebuild is verified by and the rows a roll records are one text. Bug
        caught: a tracked row asked in a container named after its id, or not asked at all."""
        self._tracked(driver, tmp_path, monkeypatch, [self._ROW, {**self._ROW, "id": "1954"}])
        cfg = self._cfg(driver, tmp_path, {"eve": "print(1)"}, tracked_loaded_checks=["1971"])

        seen, ids = self._execs(driver, monkeypatch, cfg)

        assert [a[2] for a in seen] == ["squadops-eve", "squadops-runtime-api"]
        assert seen[1][-1] == "print('launch_refused')"
        assert ids["#1971:loaded"] == "answered"
        assert "#1954:loaded" not in ids

    def test_a_set_names_a_row_kept_in_a_file_of_its_own(self, driver, tmp_path, monkeypatch):
        """#3268: a new row lives under ``loaded_checks.d/``. Bug caught: the driver reading the
        one file alone, so a set that names a row added since is refused at load as unknown."""
        import yaml

        self._tracked(driver, tmp_path, monkeypatch, [self._ROW])
        beside = tmp_path / "loaded_checks.d"
        beside.mkdir()
        (beside / "3268.yaml").write_text(
            yaml.safe_dump({"checks": [{**self._ROW, "id": "3268", "code": "print('beside')"}]})
        )
        cfg = self._cfg(driver, tmp_path, {}, tracked_loaded_checks=["3268"])

        seen, ids = self._execs(driver, monkeypatch, cfg)

        assert seen[-1][-1] == "print('beside')"
        assert ids["#3268:loaded"] == "answered"

    def test_a_tracked_row_the_file_does_not_hold_is_refused_at_load(
        self, driver, tmp_path, monkeypatch
    ):
        self._tracked(driver, tmp_path, monkeypatch, [self._ROW])
        with pytest.raises(SystemExit, match=r"names rows \['9999'\]"):
            self._cfg(driver, tmp_path, {}, tracked_loaded_checks=["1971", "9999"])

    @pytest.mark.parametrize(
        ("answer", "refused"),
        [
            ("launch_refused", False),
            ("INFO noise\nlaunch_refused", False),
            ("launch_blocked", True),
            ("ERROR: exit 1", False),  # could not run: the guard above names it, once
        ],
        ids=["new-code", "new-code-after-noise", "old-code", "did-not-run"],
    )
    def test_a_tracked_row_answering_with_the_old_code_stops_the_launch(
        self, driver, tmp_path, monkeypatch, answer, refused
    ):
        """A set-file probe's output is a reading; a tracked row says what only the new code
        prints, so any other answer is a deploy without the change (a rebuild that exited 0 on
        a stale image). Bug caught: that deploy launching, its roll read against code it never
        ran."""
        self._clean_environment(driver, monkeypatch)
        self._tracked(driver, tmp_path, monkeypatch, [self._ROW])
        cfg = self._cfg(driver, tmp_path, {}, tracked_loaded_checks=["1971"])

        problems = driver.preflight(cfg, counting=False, identity={"#1971:loaded": answer})

        old = [p for p in problems if "ANSWERED WITH THE OLD CODE" in p]
        assert bool(old) is refused
        if refused:
            assert "'launch_blocked', expected 'launch_refused'" in old[0]

    def test_the_shakeout_judges_the_identity_it_records(self, driver, tmp_path, monkeypatch):
        """Wiring, entered where the driver is actually launched (#1250/#1256): preflight
        ran BEFORE the identity was taken, so nothing could have refused on it. Asserts the
        launch is stopped and no cycle is created."""
        self._clean_environment(driver, monkeypatch)
        cfg = self._cfg(driver, tmp_path, {"eve": "print(1)"})
        judged = {"eve:loaded": "ERROR: exit 1", "head": "abc1234"}
        monkeypatch.setattr(driver, "deploy_identity", lambda c: judged)
        monkeypatch.setattr(
            driver, "_run_cycle", lambda *a, **k: pytest.fail("launched on an unverified deploy")
        )
        assert driver.cmd_shakeout(cfg, dry_run=False) == 2

    @pytest.mark.parametrize("filename", [p.name for p in _set_files()])
    def test_every_committed_probe_names_a_deployed_service(self, driver, filename):
        """Broader than the change that prompted it: every set on disk, counting arms,
        A/B arms and diagnostics alike — the defect reached two files because nothing
        looked at the rest. Loading also refuses a tracked row the committed file no longer
        holds, so a row renamed there fails here rather than at the launch."""
        cfg = driver.load_set_config(_SETS / filename)
        assert all(c.service in driver.KNOWN_SERVICES for c in cfg.loaded_checks)


class TestCorrectionRoundsAreCountedByRoundIndex:
    """#1653. Rounds were counted by stored ``correction_decision.md`` files. The Solo arm is
    defined by having no decision, so every Solo roll read 0 rounds (Han's roll 2 applied,
    verified and retested a patch and read 0). And a squad round re-taken after a refund
    stores a second decision under the SAME index, so deploy A's React roll 1 read 3 rounds
    for two. Both arms store the round index on the correction steps' task ids."""

    def _collect(self, driver, tmp_path, monkeypatch, rows, impl=True):
        dirs = []
        for i, (task_id, filename) in enumerate(rows):
            art = tmp_path / f"art_{i:012x}"
            art.mkdir()
            (art / "metadata.json").write_text(
                json.dumps({"filename": filename, "metadata": {"task_id": task_id}})
            )
            dirs.append(art)
        run_row = "1|implementation|completed||run_abc|1800" if impl else ""
        monkeypatch.setattr(
            driver, "psql", lambda q: run_row if "from cycle_runs where cycle_id" in q else ""
        )
        monkeypatch.setattr(driver, "artifact_dirs", lambda cfg, c, r: dirs)
        monkeypatch.setattr(driver, "cycle_assessment", lambda cfg, c: {"state": "unaskable"})
        cfg = driver.load_set_config(_SETS / "1-8-1-window-squad.yaml")
        return driver.collect(cfg, "cyc_test")

    # Real task ids: deploy A React roll 1 (`run_56d6ead9…`) and Han's roll 2 (`run_aea9baa7…`).
    _SQUAD_RETAKEN = [
        ("corr-run_56d6ead9-00-data.analyze_failure", "failure_analysis.md"),
        ("corr-run_56d6ead9-00-governance.correction_decision", "correction_decision.md"),
        ("repair-run_56d6ead9-00-qa.test_repair", "backend/tests/test_runs.py"),
        ("corr-run_56d6ead9-01-data.analyze_failure", "failure_analysis.md"),
        ("corr-run_56d6ead9-01-governance.correction_decision", "correction_decision.md"),
        ("repair-run_56d6ead9-01-qa.test_repair", "repair_output.md"),
        ("corr-run_56d6ead9-01-data.analyze_failure", "failure_analysis.md"),
        ("corr-run_56d6ead9-01-governance.correction_decision", "correction_decision.md"),
    ]
    _SOLO = [
        (
            "repair-run_aea9baa7-00-development.correction_repair",
            "frontend/src/views/RunDetail.jsx",
        ),
        ("retest-run_aea9baa7-00-qa.test", "test_report.md"),
        ("repair-run_aea9baa7-01-development.correction_repair", "repair_output.md"),
        ("task-run_aea9baa7-m006-qa.test", "frontend/src/__tests__/run_views.test.jsx"),
    ]

    @pytest.mark.parametrize(
        ("rows", "rounds", "decisions"),
        [(_SQUAD_RETAKEN, 2, 3), (_SOLO, 2, 0), ([], 0, 0)],
        ids=["squad-retaken-round", "solo-no-decisions", "clean-roll"],
    )
    def test_rounds_are_indices_and_decisions_are_counted_apart(
        self, driver, tmp_path, monkeypatch, rows, rounds, decisions
    ):
        rec = self._collect(driver, tmp_path, monkeypatch, rows)
        assert driver.value_at(rec, "correction_rounds") == rounds
        assert driver.value_at(rec, "correction_decisions_stored") == decisions

    def test_without_an_implementation_run_both_are_unaskable(self, driver, tmp_path, monkeypatch):
        rec = self._collect(driver, tmp_path, monkeypatch, self._SOLO, impl=False)
        assert driver.Evidence.read(rec["correction_rounds"]).state == driver.UNASKABLE
        assert driver.Evidence.read(rec["correction_decisions_stored"]).state == driver.UNASKABLE

    def test_the_row_shows_refunds_beside_the_count(self, driver):
        rec = {"loop_texture": {"refunded_rounds": {"state": "observed", "value": ["r1"]}}}
        assert driver._refunded_suffix(rec) == " (1 refunded)"
        assert driver._refunded_suffix({"loop_texture": {}}) == ""


class TestFailedEmissionBankingIsReportedAsArtifactsNotEmissions:
    """#1431 was a label defect; #1436 is why it is fixed as one.

    #971 banks every artifact of a failed emission and the readout called the total
    "failed emissions banked" — one failed `qa.test` banking its suite, its test_report
    and its evaluation row read as 3. The first fix grouped on `task_id` to derive an
    emission count, and round 2's Next.js half falsified it: two failed ATTEMPTS of one
    task, 6.3 s apart, each banking one `build_warnings.md`, collapsed to 1 — an
    under-count on exactly the contentless-emission behaviour L1 tracks. Through 1.7.4 the
    banked metadata carried no attempt marker, so the emission count was not derivable
    from what is stored; the readout reports the artifacts it actually counts and says so.
    Since #1436 the banking seam stamps the attempt, and the emission count is a SECOND
    field that is exact when every artifact is stamped and `unaskable` — never a number —
    when any is not (#1445's vocabulary). These tests build pre-stamp records.
    """

    def _cycle(self, driver, tmp_path, monkeypatch, artifacts):
        dirs = []
        for i, (task_id, filename, *status) in enumerate(artifacts):
            art = tmp_path / f"art_{i:012x}"
            art.mkdir()
            (art / "metadata.json").write_text(
                json.dumps(
                    {
                        "filename": filename,
                        "metadata": {
                            "task_id": task_id,
                            "emission_status": (status or ["failed"])[0],
                        },
                    }
                )
            )
            dirs.append(art)

        def fake_psql(query: str) -> str:
            if "from cycle_runs where cycle_id" in query:
                return "1|implementation|completed||run_abc|1800"
            return ""

        monkeypatch.setattr(driver, "psql", fake_psql)
        monkeypatch.setattr(driver, "artifact_dirs", lambda cfg, c, r: dirs)
        # collect() also reads the assessment through the real CLI; not this test's subject.
        monkeypatch.setattr(driver, "cycle_assessment", lambda cfg, c: {"state": "unaskable"})
        import yaml

        p = tmp_path / "set.yaml"
        p.write_text(
            yaml.safe_dump(
                {
                    "name": "t",
                    "project": "group_run",
                    "squad_profile": "full-38",
                    "request_profile": "validated-fullstack",
                    "gate_name": "g",
                    "gate_notes": "g",
                    "launch_notes": "r {roll}/{n}",
                    "shakeout_notes": "s",
                    "n_rolls": 2,
                }
            )
        )
        return driver.collect(driver.load_set_config(p), "cyc_test")

    def test_one_emissions_three_artifacts_are_three_artifacts(self, driver, tmp_path, monkeypatch):
        """`cyc_69d34bc41c20`: one qa.test failure banking suite + report + evaluation."""
        rec = self._cycle(
            driver,
            tmp_path,
            monkeypatch,
            [
                ("task-m005-qa.test", "backend/tests/test_runs.py"),
                ("task-m005-qa.test", "test_report.md"),
                ("task-m005-qa.test", "typed_check_evaluation_task_5.json"),
            ],
        )
        assert driver.value_at(rec, "failed_emission_artifacts_banked") == 3
        # The emission count is a field, but NOT a number on a pre-stamp record: a record
        # carrying an inferred count beside the artifact count would let a reader pick the
        # one that flatters the roll; an unaskable field cannot flatter anything.
        ev = driver.Evidence.read(rec["failed_emissions_banked"])
        assert ev.state == driver.UNASKABLE
        assert "no attempt marker" in ev.reason

    def test_two_attempts_of_one_task_are_not_collapsed(self, driver, tmp_path, monkeypatch):
        """The counter-example that reverted the grouping (`cyc_c45d60c9eb16`): two failed
        attempts of ONE task, each banking one file. A task-keyed count reports 1 and
        under-states the failures; the artifact count reports both."""
        rec = self._cycle(
            driver,
            tmp_path,
            monkeypatch,
            [
                ("task-m009-qa.test", "build_warnings.md"),
                ("task-m009-qa.test", "build_warnings.md"),
            ],
        )
        assert driver.value_at(rec, "failed_emission_artifacts_banked") == 2
        # Pre-stamp: the two attempts are NOT inferred from timestamps or filenames.
        assert driver.Evidence.read(rec["failed_emissions_banked"]).state == driver.UNASKABLE

    def test_a_hand_off_the_products_runner_passed_is_no_failed_emission(
        self, driver, tmp_path, monkeypatch
    ):
        """#2949: a qa task whose suite the image left to the product's runner, which passed it,
        banks its emission ``handed_off``. Bug caught: the record counting the hand-off as a failed
        emission of a roll whose qa task never failed."""
        rec = self._cycle(
            driver,
            tmp_path,
            monkeypatch,
            [
                ("task-m005-qa.test", "test/criterion_T1.test.js", "handed_off"),
                ("task-m005-qa.test", "test_report.md", "handed_off"),
                ("task-m006-qa.test", "test_report.md"),
            ],
        )
        assert driver.value_at(rec, "failed_emission_artifacts_banked") == 1

    def test_a_clean_roll_reports_zero(self, driver, tmp_path, monkeypatch):
        rec = self._cycle(driver, tmp_path, monkeypatch, [])
        # Asked (the run's artifacts were read) and none — not an unaskable absence. With no
        # banked artifacts there is nothing missing a stamp, so the emission count is an
        # answer too.
        ev = driver.Evidence.read(rec["failed_emission_artifacts_banked"])
        assert (ev.state, ev.value) == (driver.ASKED_NONE, 0)
        assert driver.Evidence.read(rec["failed_emissions_banked"]).state == driver.ASKED_NONE

    def test_the_readout_does_not_claim_an_emission_count(self, driver, tmp_path, monkeypatch):
        """The label is the defect #1431 filed. A readout saying "emissions" over a number
        that counts artifacts is what made 3 unreadable against another roll's 0."""
        rec = self._cycle(driver, tmp_path, monkeypatch, [("task-m005-qa.test", "test_report.md")])
        cfg_path = tmp_path / "set.yaml"
        cfg = driver.load_set_config(cfg_path)
        rendered = driver.render(cfg, "shakeout (non-counting)", rec).splitlines()
        artifacts_line = next(ln for ln in rendered if "banked (#971" in ln)
        emissions_line = next(ln for ln in rendered if "EMISSIONS banked (#1436" in ln)
        assert "ARTIFACTS" in artifacts_line
        # The emissions line of a pre-stamp record is the unaskable state and its reason,
        # never a number a reader could take for a count.
        assert "UNASKABLE" in emissions_line and "no attempt marker" in emissions_line
        assert not emissions_line.split("|")[2].strip().isdigit(), "rendered as a bare count"


class TestTheInstrumentMayNotJudgeWithCodeTheDeployNeverRan:
    """The driver imports `squadops` to compute P0 and B1, so a framework change landing
    after the deploy would judge a roll against logic the system never ran.

    Docs and driver changes are free — that is what lets an instrument fix land mid-line
    without a rebuild, and 1.7.4 used it four times. `src/` and `adapters/` are not, and
    nothing checked it: `frozen_deploy_commit` was typed and never read.
    """

    def _cfg(self, driver, tmp_path, **overrides):
        import yaml

        base = {
            "name": "t",
            "project": "group_run",
            "squad_profile": "full-38",
            "request_profile": "validated-fullstack",
            "gate_name": "g",
            "gate_notes": "g",
            "launch_notes": "r {roll}/{n}",
            "shakeout_notes": "s",
            "n_rolls": 2,
        }
        base.update(overrides)
        p = tmp_path / "set.yaml"
        p.write_text(yaml.safe_dump(base))
        return driver.load_set_config(p)

    def test_an_unpinned_deploy_commit_is_refused_rather_than_skipped(self, driver, tmp_path):
        """The check must not quietly not-run when the pin is absent — that is the state
        every record before this carried, printed as 'typed, not measured'."""
        problems = driver.framework_drift_problems(self._cfg(driver, tmp_path))
        assert len(problems) == 1
        assert "no frozen_deploy_commit" in problems[0]

    def test_an_unresolvable_pin_is_not_read_as_no_drift(self, driver, tmp_path, monkeypatch):
        """Bug caught: `sh(check=False)` returns empty stdout when git fails, which is
        byte-identical to a clean diff. A typo'd or unfetched pin would have passed."""
        monkeypatch.setattr(driver, "sh", lambda cmd, check=True: "")
        problems = driver.framework_drift_problems(
            self._cfg(driver, tmp_path, frozen_deploy_commit="deadbeef")
        )
        assert len(problems) == 1
        assert "does not resolve" in problems[0]
        assert "not the same as passing" in problems[0]

    def test_framework_files_changed_since_the_deploy_stop_the_launch(
        self, driver, tmp_path, monkeypatch
    ):
        def fake_sh(cmd: str, check: bool = True) -> str:
            if "rev-parse" in cmd:
                return "abc123"
            return "src/squadops/stacks/scaffold.py\nsrc/squadops/execution/correction_runner.py"

        monkeypatch.setattr(driver, "sh", fake_sh)
        problems = driver.framework_drift_problems(
            self._cfg(driver, tmp_path, frozen_deploy_commit="abc123")
        )
        assert len(problems) == 1
        assert "FRAMEWORK DRIFT: 2 file(s)" in problems[0]
        assert "scaffold.py" in problems[0]

    def test_docs_and_driver_changes_are_not_drift(self, driver, tmp_path, monkeypatch):
        """The control, and the reason the guard is scoped to src/ and adapters/: every
        1.7.4 instrument fix landed mid-line without a rebuild and must keep doing so."""

        def fake_sh(cmd: str, check: bool = True) -> str:
            if "rev-parse" in cmd:
                return "abc123"
            assert "-- src/ adapters/" in cmd, cmd
            return ""

        monkeypatch.setattr(driver, "sh", fake_sh)
        assert (
            driver.framework_drift_problems(
                self._cfg(driver, tmp_path, frozen_deploy_commit="abc123")
            )
            == []
        )

    def test_a_shakeout_is_not_subject_to_the_pin(self, driver, tmp_path, monkeypatch):
        """Shakeouts run on a deploy that is unpinned by definition — the guard belongs to
        the counted set, and firing it on a shakeout would block the loop that finds the
        drift in the first place."""
        monkeypatch.setattr(driver, "psql", lambda *a, **k: "0")
        monkeypatch.setattr(driver, "sh", lambda *a, **k: "")
        problems = driver.preflight(
            self._cfg(driver, tmp_path), counting=False, identity={"eve:loaded": "ok"}
        )
        assert problems == []


class TestTheThreeStateEvidenceVocabulary:
    """#1445. A readout that cannot distinguish "did not happen" from "could not be asked"
    is not evidence (1.7.4 record §9). Three findings on that line were the same defect in
    different clothes: a probe that could not run recorded like one that answered (#1425),
    a field labelled in units it did not count (#1431), and an H1 readout that read empty
    because its producer is structurally filtered — read as "nothing found".

    Each test below names the bug it catches; none asserts that a constant equals itself.
    """

    def test_a_structurally_silent_producer_reads_unaskable_not_zero(self, driver):
        """THE defect. `loop_texture.refused_patches` is parsed off the runtime-api window's
        patch path, which a roll with no correction round never writes. Before #1445 the
        field read `0` and a reader took it for "no patch was refused"."""
        ev = driver.evidence_for("loop_texture.refused_patches", 0, {"no_correction_round": True})
        assert ev.state == driver.UNASKABLE
        assert "no correction round" in ev.reason
        assert ev.record() == {"state": "unaskable", "reason": ev.reason}
        assert "value" not in ev.record(), "an unaskable field must carry no value to misread"

    def test_the_same_field_reads_asked_none_when_the_producer_did_run(self, driver):
        """The other half: with a correction round and a window, zero refusals is an ANSWER.
        Bug caught: collapsing both into one state, which loses the distinction #1445 exists
        to make."""
        ev = driver.evidence_for(
            "loop_texture.refused_patches",
            0,
            {"no_correction_round": False, "runtime_window_empty": False},
        )
        assert ev.state == driver.ASKED_NONE and ev.declared

    def test_an_unrunnable_probe_is_unaskable_not_answered(self, driver):
        """#1425, entered at the producer: three of seven loaded-check probes named
        containers that do not exist and errored at EVERY 1.7.4 launch, including the
        checkpoint pair read as CLEAN — in the raw identity an unasked question and an
        answered one are both just a string beside the service. The error carries into the
        reason, so preflight can refuse to launch on it."""
        evidence = driver.loaded_check_evidence(
            {
                "bob_handoff:loaded": "ERROR: No such container: squadops-bob-1-7-4",
                "eve_reasoning:loaded": "none medium",
                "runtime_api_rows:loaded": "",
            }
        )
        assert evidence["bob_handoff"]["state"] == driver.UNASKABLE
        assert "No such container" in evidence["bob_handoff"]["reason"]
        assert "unasked question" in evidence["bob_handoff"]["reason"]
        # The probe that answered, and the probe that answered EMPTY, are both askable —
        # and are three visibly different states, which is the whole point.
        assert evidence["eve_reasoning"]["state"] == driver.OBSERVED
        assert evidence["runtime_api_rows"]["state"] == driver.ASKED_NONE

    @pytest.mark.parametrize(
        ("evidence", "must_show", "must_not_show"),
        [
            pytest.param(
                lambda d: d.Evidence.observed(0),
                "0",
                ("UNASKABLE", "none (asked)"),
                id="observed-zero-is-a-zero",
            ),
            pytest.param(
                lambda d: d.Evidence.asked_none(0),
                "none (asked)",
                ("UNASKABLE",),
                id="asked-none-is-words-not-zero",
            ),
            pytest.param(
                lambda d: d.Evidence.unaskable("the probe could not run"),
                "UNASKABLE",
                ("0", "none (asked)"),
                id="unaskable-is-neither",
            ),
            pytest.param(lambda d: None, "not in record", ("UNASKABLE", "0"), id="absent"),
        ],
    )
    def test_render_shows_the_three_states_differently(
        self, driver, evidence, must_show, must_not_show
    ):
        """Bug caught: a summary line folding `unaskable` into a zero or a dash — the shape
        that let 1.7.4's H1 field read as a bar that held."""
        shown = driver._show(evidence(driver))
        assert must_show in shown
        for absent in must_not_show:
            assert absent not in shown

    def test_a_formatter_never_receives_an_absence(self, driver):
        """The structural guarantee behind the test above: `_show`'s formatter is handed an
        OBSERVED value only, so no caller's `lambda v: f"{len(v)}"` can turn an unaskable
        field into a count. Bug caught: a formatter that stringifies None into "0"."""
        seen: list = []

        def fmt(value):
            seen.append(value)
            return "FORMATTED"

        assert "FORMATTED" not in driver._show(driver.Evidence.unaskable("r"), fmt)
        assert "FORMATTED" not in driver._show(driver.Evidence.asked_none([]), fmt)
        assert driver._show(driver.Evidence.observed([1]), fmt) == "FORMATTED"
        assert seen == [[1]], "the formatter saw an absence"

    def test_value_at_hands_a_consumer_the_default_for_an_unaskable_field(self, driver):
        """Bug caught: a consumer reading `rec[...]` and getting the unaskable dict, or a
        zero, and doing arithmetic on it. The answer is absent, so the default is returned."""
        # NOTE (Dallas N2): the record below is hand-built, so this step exercises
        # `_a1_reading` against a self-consistent fixture. It does NOT prove the join —
        # that both sides derive from one variable is argued from the emitter and storage
        # paths (`correction_runner.py:1087` -> `:1113` for the refutation's
        # `decision_task`; `dispatched_flow_executor.py:4701` for the decision artifact's
        # `task_id`), not asserted here. What this test does prove is the wiring the defect
        # was in: the raw line survives the filter and parses.
        rec = {
            "loop_texture": {
                "refused_patches": driver.Evidence.unaskable("no correction round").record(),
                "applied_patches": driver.Evidence.observed([{"task": "t"}]).record(),
                "retests": driver.Evidence.asked_none([]).record(),
            }
        }
        assert driver.value_at(rec, "loop_texture.refused_patches", "absent") == "absent"
        assert driver.value_at(rec, "loop_texture.applied_patches") == [{"task": "t"}]
        assert driver.value_at(rec, "loop_texture.never_registered", "absent") == "absent"
        # `asked_none` DOES hand back its typed empty: the question was asked and the
        # answer is "none", so a consumer that iterates gets an empty list rather than a
        # sentinel. Only an absent answer falls back to the default.
        assert driver.value_at(rec, "loop_texture.retests", "absent") == []

    @pytest.mark.parametrize(
        "state",
        [
            pytest.param(lambda d: d.Evidence.observed({"a": 1}), id="observed"),
            pytest.param(lambda d: d.Evidence.asked_none([]), id="asked_none"),
            pytest.param(lambda d: d.Evidence.unaskable("a reason"), id="unaskable"),
        ],
    )
    def test_the_record_shape_round_trips(self, driver, state):
        """Bug caught: a state that survives `render` but not a re-read of the stored JSON —
        which is exactly how a re-rendered record loses what it knew (the 1.7.4 hollow
        re-render, record §5)."""
        original = state(driver)
        back = driver.Evidence.read(original.record())
        assert (back.state, back.value, back.reason) == (
            original.state,
            original.value,
            original.reason,
        )
        assert back.declared, "a field written in the vocabulary is declared, never inferred"

    def test_a_pre_1445_bare_value_is_marked_inferred_not_declared(self, driver):
        """Every stored record through 1.7.4 carries bare values. Reading one must say the
        state was INFERRED — a bare `0` cannot tell whether it was asked. Bug caught: a
        re-render of a 1.7.4 record presenting inferred states as declarations."""
        inferred = driver.Evidence.read(0)
        assert (inferred.state, inferred.declared) == (driver.ASKED_NONE, False)
        assert "state inferred" in driver._show(inferred)
        assert "state inferred" not in driver._show(driver.Evidence.asked_none(0))

    def test_an_unregistered_field_is_refused_not_defaulted(self, driver):
        """The registry is the schema, not a summary of it. Bug caught: a new readout added
        without stating when its producer is silent — it would render as always-askable and
        its empty value would read as an answer, which is the defect this issue fixes."""
        with pytest.raises(driver.UnregisteredEvidenceField) as excinfo:
            driver.with_states("loop_texture", {"a_brand_new_readout": []}, {})
        assert "EVIDENCE_FIELDS" in str(excinfo.value)

        # ...and a registered one is rendered rather than refused.
        rendered = driver.with_states("loop_texture", {"refused_patches": []}, {})
        assert rendered["refused_patches"]["state"] in driver.EVIDENCE_STATES

    def test_every_registered_condition_resolves_to_a_reason(self, driver):
        """Bug caught: a condition registered against a field with no entry in
        UNASKABLE_REASONS — it raises KeyError at render time, i.e. mid-set, on the one roll
        where the producer was actually silent."""
        for path, conditions in driver.EVIDENCE_FIELDS.items():
            for condition in conditions:
                reason = driver.unaskable_reason(condition)
                assert reason and "{detail}" not in reason, (path, condition)

    def test_the_registry_renders_the_table_a_preregistration_cites(self, driver):
        """The schema property, not prose: every registered field appears with its
        conditions. Bug caught: a pre-registration that has to describe unaskable states in
        paragraphs, which is the loose convention #1445 replaces."""
        table = driver.registry_table()
        for path in driver.EVIDENCE_FIELDS:
            assert f"`{path}`" in table
        assert table.startswith("| field | unaskable when | reads |")


class TestTheEmissionCountBehindTheBankedArtifacts:
    """#1436 with #1445: artifacts and emissions are separate numbers, both true — and the
    emission count is UNASKABLE, never inferred, on a record whose banked artifacts predate
    the attempt stamp."""

    _TASK = "task-run_7190a025-m009-qa.test"

    def test_three_artifacts_of_one_attempt_are_one_emission(self, driver):
        """The 1.7.4 round-2 React shape: one qa.test failure banking its suite, its report
        and its evaluation row — three files 42 ms apart, ONE emission."""
        banked = [{"task_id": self._TASK, "attempt": 1} for _ in range(3)]
        assert driver.emissions_from_stamps(banked) == 1

    def test_two_attempts_one_file_each_are_two_emissions(self, driver):
        """The counter-example that reverted #1432's grouping (`cyc_c45d60c9eb16`): two
        `build_warnings.md` 6.3 s apart, two ATTEMPTS. Keyed on task_id alone this read 1 —
        an under-count on exactly the contentless-emission behaviour the L1 bar tracks."""
        banked = [{"task_id": self._TASK, "attempt": 1}, {"task_id": self._TASK, "attempt": 2}]
        assert driver.emissions_from_stamps(banked) == 2

    def test_one_unstamped_artifact_makes_the_whole_count_underivable(self, driver):
        """Bug caught: a partially-stamped record counted as if every artifact were stamped
        — a number that is wrong in an unknowable direction. None is the honest answer, and
        the registry turns it into `unaskable`."""
        assert driver.emissions_from_stamps([{"task_id": self._TASK}]) is None
        assert (
            driver.emissions_from_stamps(
                [{"task_id": self._TASK}, {"task_id": self._TASK, "attempt": 2}]
            )
            is None
        )

    def test_no_banked_artifacts_is_zero_emissions_not_underivable(self, driver):
        """Nothing was banked, so nothing is missing a stamp: the question was asked and the
        answer is none. Bug caught: a clean roll reading `unaskable` and losing the fact that
        it banked nothing."""
        assert driver.emissions_from_stamps([]) == 0

    def test_the_field_is_registered_so_it_can_never_read_as_a_bare_zero(self, driver):
        """The registry is what turns an underivable count into `unaskable` rather than 0
        (#1445). Bug caught: the field added to the record without its conditions."""
        assert driver.EVIDENCE_FIELDS["failed_emissions_banked"] == (
            "no_implementation_run",
            "no_attempt_stamp",
        )
        unaskable = driver.evidence_for("failed_emissions_banked", None, {"no_attempt_stamp": True})
        assert unaskable.state == driver.UNASKABLE
        assert "no attempt marker" in unaskable.reason
        assert "UNASKABLE" in driver._show(unaskable)


class TestTheRecordRendersTheAssessment:
    """SIP-0108 §4.1 on the record. The 1.8.0 evidence gate asked that every counted record
    CARRY a ``CycleAssessment``; it was met by recomputing the projection by hand, because the
    stores carried its inputs and nothing printed it (1.8.0 pre-registration §10c.6)."""

    _SERVED = {
        "cycle_id": "cyc_1",
        "outcome": [{"name": "accepted_functional", "state": "observed", "value": True}],
        "quality": [{"name": "verified_functional", "state": "unaskable", "reason": "no verdict"}],
        "coordination": [{"name": "correction_rounds", "state": "asked_none"}],
        "efficiency": [{"name": "wall_clock_seconds", "state": "observed", "value": 2820}],
        "attribution": {"primary": None, "state": "unaskable"},
        "assessment_version": 1,
        "attribution_registry_version": 2,
        "evidence_identity": "sha256:abc",
        "assessor_framework_version": "1.8.1",
        "assessor_git_sha": "deadbee",
    }

    def test_the_three_state_tally_is_the_reading_the_gate_is_about(self, driver, monkeypatch):
        """Bug this catches: a record that carries an assessment whose indicators are mostly
        unaskable, read as "assessed". The tally says so without the reader opening every
        indicator — the same reason the driver counts skips beside failures (#1261)."""
        import types

        monkeypatch.setattr(driver, "sh", lambda cmd, check=True: json.dumps(self._SERVED))
        out = driver.cycle_assessment(types.SimpleNamespace(project="p"), "cyc_1")

        assert out["state"] == "observed"
        assert out["indicator_states"] == {"observed": 2, "unaskable": 1, "asked_none": 1}
        assert out["evidence_identity"] == "sha256:abc"
        assert out["assessed_by"] == "1.8.1"

    def test_a_deploy_that_serves_none_reads_unaskable_not_absent(self, driver, monkeypatch):
        """A driver newer than its deploy must not compute an assessment the deploy never
        produced, and must not fail the whole record over a reading that is texture (#1445).

        Bug this catches: an empty answer rendering as "assessed, nothing observed" — an
        absence reported as a fact, which is what the three-state vocabulary exists to stop.
        """
        import types

        monkeypatch.setattr(driver, "sh", lambda cmd, check=True: "")
        out = driver.cycle_assessment(types.SimpleNamespace(project="p"), "cyc_1")
        assert out["state"] == "unaskable"
        assert "cycles assess" in out["reason"]

        def explode(cmd, check=True):
            raise FileNotFoundError("squadops")

        monkeypatch.setattr(driver, "sh", explode)
        out = driver.cycle_assessment(types.SimpleNamespace(project="p"), "cyc_1")
        assert out["state"] == "unaskable"
        assert "FileNotFoundError" in out["reason"]

    def test_the_read_logs_in_first_because_it_runs_an_hour_after_launch(self, driver, monkeypatch):
        """#1654. Bug this catches: the read at the end of a roll ran on the launch's token,
        expired by then, and 8 of 10 1.8.1 records read "the deploy served no assessment"
        for a deploy that served one. The fake CLI answers ``cycles assess`` only after a
        login, as the real one does once the token has expired."""
        import types

        session = {"fresh": False}

        def cli(cmd, check=True):
            if "cycles assess" in cmd:
                return json.dumps(self._SERVED) if session["fresh"] else ""
            raise AssertionError(cmd)

        monkeypatch.setattr(driver, "sh", cli)
        # The login runs its own process (#2291), so it is watched here, not through `sh`.
        monkeypatch.setattr(driver, "login", lambda *a, **k: session.update(fresh=True))
        out = driver.cycle_assessment(types.SimpleNamespace(project="p"), "cyc_1")
        assert out["state"] == "observed"
        assert out["evidence_identity"] == "sha256:abc"


class TestTheComparisonArmsAreHeldEqual:
    """SIP-0108 §4.4: the arms differ ONLY by the reasoning organization, and "the comparison
    refuses to run if either arm's effective grants for a task type differ" — checked against
    the deploy, not asserted in prose."""

    _FLAT_SQUAD = {
        "profile_id": "full-38",
        "agents": [
            {
                "agent_id": a,
                "role": r,
                "model": "m",
                "enabled": True,
                "serves_roles": [r],
                "config_overrides": {"max_completion_tokens": 12288},
            }
            for a, r in (("neo", "dev"), ("eve", "qa"), ("max", "lead"), ("data", "data"))
        ],
    }
    _SOLO = {
        "profile_id": "solo",
        "agents": [
            {
                "agent_id": "han",
                "role": "generalist",
                "model": "m",
                "enabled": True,
                "serves_roles": ["dev", "qa", "lead", "data"],
                "config_overrides": {"max_completion_tokens": 12288},
            }
        ],
    }
    _REQUEST = {"defaults": {"time_budget_seconds": 10800, "max_correction_attempts": 3}}

    @staticmethod
    def _cfg(driver, name, arm, profile, compare_with=""):
        return driver.SetConfig(
            name=name,
            project="group_run",
            squad_profile=profile,
            request_profile="validated-fullstack",
            gate_name="g",
            gate_notes="n",
            launch_notes="l",
            shakeout_notes="s",
            n_rolls=6,
            arm=arm,
            compare_with=compare_with,
        )

    def _serve(self, driver, monkeypatch, squad, solo, request=None):
        monkeypatch.setattr(driver, "login", lambda: None)

        def answer(cmd, check=True):
            if "request-profiles" in cmd:
                return json.dumps(request or self._REQUEST)
            # The profile is the command's last argument. Matching "solo" anywhere in the
            # command also matched a checkout whose PATH contains it (the CLI is invoked by
            # its absolute path), and every read then answered as the solo arm.
            return json.dumps(solo if cmd.split()[-1].endswith("solo") else squad)

        monkeypatch.setattr(driver, "sh", answer)

    def test_the_flat_cap_makes_a_one_agent_arm_equal(self, driver, monkeypatch):
        """#1619 resolution 1, landing. Per-call caps are AGENT-level, so one agent serving
        every role holds one cap for every task type; the squad can only match that by
        carrying the same cap on every member.

        Bug this catches: the arms differing on the one thing §4.4 says must be equal and the
        window measuring that difference as if it were the organization.
        """
        self._serve(driver, monkeypatch, self._FLAT_SQUAD, self._SOLO)

        problems = driver.arm_substrate_problems(
            self._cfg(driver, "squad", "squad", "full-38"),
            self._cfg(driver, "solo", "solo", "solo"),
        )

        assert problems == []

    def test_a_cap_missing_on_one_side_is_named_per_task_type(self, driver, monkeypatch):
        """A default on one side and 12288 on the other is a MISMATCH, not a key one map
        lacks. Bug this catches: omitting the unset side from the map, so two dictionaries
        compare equal on the keys they share and the difference never surfaces."""
        solo_without = {
            "profile_id": "solo",
            "agents": [
                {
                    "agent_id": "han",
                    "role": "generalist",
                    "model": "m",
                    "enabled": True,
                    "serves_roles": ["dev", "qa", "lead", "data"],
                }
            ],
        }
        self._serve(driver, monkeypatch, self._FLAT_SQUAD, solo_without)

        problems = driver.arm_substrate_problems(
            self._cfg(driver, "squad", "squad", "full-38"),
            self._cfg(driver, "solo", "solo", "solo"),
        )

        assert len(problems) == 1
        assert "effective per-task-type completion cap" in problems[0]
        assert "12288" in problems[0] and "default" in problems[0]
        # The types are NAMED, not two dictionaries printed at the reader, and the count of
        # the rest rides along so the message says how wide the difference is.
        assert "data.analyze_failure: squad=12288 vs solo='default'" in problems[0]
        assert "more)" in problems[0]

    def test_a_different_model_or_envelope_refuses(self, driver, monkeypatch):
        """The same model on the same box and the same budgets are the first things §4.4
        holds equal: a comparison across two models measures the models."""
        other_model = json.loads(json.dumps(self._SOLO))
        other_model["agents"][0]["model"] = "a-different-model"
        self._serve(driver, monkeypatch, self._FLAT_SQUAD, other_model)
        problems = driver.arm_substrate_problems(
            self._cfg(driver, "squad", "squad", "full-38"),
            self._cfg(driver, "solo", "solo", "solo"),
        )
        assert any("model and serving" in p for p in problems)

        def envelope_answer(cmd, check=True):
            if "request-profiles" in cmd:
                return json.dumps(
                    {"defaults": {"time_budget_seconds": 600}}
                    if cmd.split()[-1].endswith("solo")
                    else self._REQUEST
                )
            return json.dumps(self._SOLO if cmd.split()[-1].endswith("solo") else self._FLAT_SQUAD)

        monkeypatch.setattr(driver, "sh", envelope_answer)
        solo_cfg = self._cfg(driver, "solo", "solo", "solo")
        solo_cfg = dataclasses.replace(solo_cfg, request_profile="validated-fullstack-solo")
        problems = driver.arm_substrate_problems(
            self._cfg(driver, "squad", "squad", "full-38"), solo_cfg
        )
        assert any("execution envelope" in p for p in problems)

    def test_two_configs_declaring_one_arm_are_not_a_comparison(self, driver, monkeypatch):
        self._serve(driver, monkeypatch, self._FLAT_SQUAD, self._FLAT_SQUAD)

        problems = driver.arm_substrate_problems(
            self._cfg(driver, "a", "squad", "full-38"),
            self._cfg(driver, "b", "squad", "full-38"),
        )

        assert any("a comparison needs two arms" in p for p in problems)

    def test_task_authority_is_the_tasks_and_never_the_agents(self, driver):
        """§4.4: "A producer's write grant is derived from the task it performs, never from
        the agent", so a one-agent arm widens no grant. The record CARRIES that rather than
        restating it, read through the same namespace rule the enforcement uses.

        Bug this catches: a namespace gaining a grant in the enforcement and not here, so two
        arms read equal on an authority that had changed.
        """
        authority = driver.effective_task_authority()

        assert authority["qa.test"] == "WriteGrant.for_qa"
        assert authority["development.develop"] == "WriteGrant.for_dev_fill"
        assert authority["builder.assemble"] == "WriteGrant.for_builder"
        # A task outside the three producer namespaces authors under no scaffold grant, and
        # that is a NAMED value: two maps cannot disagree about a key neither has.
        assert authority["governance.correction_decision"] == "none"

    def test_the_comparison_is_a_launch_gate_not_a_helper(self, driver, monkeypatch, tmp_path):
        """Wiring, entered at ``preflight`` — the call the launch makes. Bug this catches: the
        substrate check existing as a function nobody calls, so a drifted pair launches and
        the drift is discovered in the record, when there is nothing left to do about it."""
        solo_without = json.loads(json.dumps(self._SOLO))
        del solo_without["agents"][0]["config_overrides"]
        self._serve(driver, monkeypatch, self._FLAT_SQUAD, solo_without)
        (tmp_path / "squad-arm.yaml").write_text(
            yaml.safe_dump(
                {
                    "name": "squad-arm",
                    "project": "group_run",
                    "squad_profile": "full-38",
                    "request_profile": "validated-fullstack",
                    "gate_name": "g",
                    "gate_notes": "n",
                    "launch_notes": "l",
                    "shakeout_notes": "s",
                    "n_rolls": 6,
                    "arm": "squad",
                }
            )
        )
        monkeypatch.setattr(driver, "SET_CONFIG_DIR", tmp_path)
        monkeypatch.setattr(driver, "psql", lambda *a, **k: "0")
        monkeypatch.setattr(driver, "image_id", lambda service: "sha256:up")
        cfg = self._cfg(driver, "solo-arm", "solo", "solo", compare_with="squad-arm.yaml")

        problems = driver.comparison_problems(cfg)

        assert any("effective per-task-type completion cap" in p for p in problems)

    def test_a_noisy_box_or_a_down_container_refuses_the_pair(self, driver, monkeypatch, tmp_path):
        """Plan §4.3's other two substrate properties. Bug this catches: an arm starting while
        the previous arm's run is still live, or measured against a different memory envelope
        on a single-GPU box — either makes the pair something other than a matched trial."""
        self._serve(driver, monkeypatch, self._FLAT_SQUAD, self._SOLO)
        (tmp_path / "squad-arm.yaml").write_text(
            yaml.safe_dump(
                {
                    "name": "squad-arm",
                    "project": "group_run",
                    "squad_profile": "full-38",
                    "request_profile": "validated-fullstack",
                    "gate_name": "g",
                    "gate_notes": "n",
                    "launch_notes": "l",
                    "shakeout_notes": "s",
                    "n_rolls": 6,
                    "arm": "squad",
                }
            )
        )
        monkeypatch.setattr(driver, "SET_CONFIG_DIR", tmp_path)
        cfg = self._cfg(driver, "solo-arm", "solo", "solo", compare_with="squad-arm.yaml")

        monkeypatch.setattr(driver, "image_id", lambda service: "sha256:up")
        monkeypatch.setattr(driver, "psql", lambda q, *a, **k: "1")
        assert any("run-state isolation" in p for p in driver.comparison_problems(cfg))

        monkeypatch.setattr(driver, "psql", lambda *a, **k: "0")
        monkeypatch.setattr(driver, "image_id", lambda service: "" if service == "eve" else "up")
        assert any("runtime topology" in p for p in driver.comparison_problems(cfg))


class TestASoloRollProvesTheAbsences:
    """SIP-0108 §10i item 6: "Han never saw it" as a fact the record proves."""

    @staticmethod
    def _cfg(driver, name, arm, profile):
        return driver.SetConfig(
            name=name,
            project="p",
            squad_profile=profile,
            request_profile="validated-fullstack-solo",
            gate_name="g",
            gate_notes="n",
            launch_notes="l",
            shakeout_notes="s",
            n_rolls=6,
            arm=arm,
        )

    def test_a_stored_analysis_or_decision_refuses_the_roll(self, driver, tmp_path, monkeypatch):
        """Bug this catches: an arm that declared `correction_steps: [repair]` but ran on a
        deploy or profile where the analyzer and the lead still executed. The comparison's
        independent variable would then be nothing at all, and only the record would know."""
        import types

        root = tmp_path / "data" / "artifacts" / "p" / "cyc_1" / "run_1"
        for art, filename, producing in (
            ("art_1", "correction_decision.md", "governance.correction_decision"),
            ("art_2", "failure_analysis.md", "data.analyze_failure"),
            ("art_3", "runs-api.test.ts", "qa.test"),
            # A decision stored under another name is still the lead's decision.
            ("art_4", "decision_round_1.md", "governance.correction_decision"),
        ):
            d = root / art
            d.mkdir(parents=True)
            (d / "metadata.json").write_text(
                json.dumps({"filename": filename, "metadata": {"producing_task_type": producing}})
            )
        monkeypatch.setattr(driver, "main_checkout", lambda: tmp_path)

        problems = driver.solo_absence_problems(
            types.SimpleNamespace(project="p"), "cyc_1", "run_1"
        )

        assert any("correction_decision.md" in p for p in problems)
        assert any("failure_analysis.md" in p for p in problems)
        assert any("decision_round_1.md" in p for p in problems)
        # The qa suite is the arm's own work and must not be flagged.
        assert not any("runs-api.test.ts" in p for p in problems)

    def test_a_contaminated_roll_is_excluded_and_named_in_the_record(
        self, driver, tmp_path, monkeypatch
    ):
        """Wiring, entered at ``_run_cycle`` — the call that drives a roll and writes its
        record. Bug this catches: the absence check existing as a function nobody calls, so a
        solo roll that a lead decided for is counted as if it had run the arm, and the
        comparison's independent variable is nothing at all.

        The record must also carry the ARM and the substrate it was admitted under, because a
        reviewer reconstructs why a pair was comparable from the record — not from a value
        that existed only while the driver ran.
        """
        cfg = self._cfg(driver, "solo-arm", "solo", "solo")
        captured: dict = {}

        monkeypatch.setattr(driver, "log_since", lambda *_a, **_k: "t0")
        monkeypatch.setattr(driver, "launch", lambda *a, **k: ("cyc_1", "run_1", "hash"))
        monkeypatch.setattr(driver, "drive", lambda *a, **k: None)
        monkeypatch.setattr(
            driver,
            "collect",
            lambda *a, **k: {"impl_run_id": "run_1", "squad_profile_snapshot_ref": "s"},
        )
        monkeypatch.setattr(driver, "completed_framing_run", lambda *a, **k: None)
        for name in ("static_checks", "ledger_checks", "loop_texture", "typed_checks_by_check"):
            monkeypatch.setattr(driver, name, lambda *a, **k: {})
        monkeypatch.setattr(driver, "loaded_check_evidence", lambda *a, **k: {})
        monkeypatch.setattr(driver, "boot_audit", lambda *a, **k: {"ran": False})
        monkeypatch.setattr(driver, "pinned_instruction_set", lambda *a, **k: [])
        monkeypatch.setattr(driver, "snapshot_rebindings", lambda *a, **k: [])
        monkeypatch.setattr(driver, "operator_leases", lambda *a, **k: [])
        monkeypatch.setattr(driver, "instruction_interventions", lambda *a, **k: [])
        monkeypatch.setattr(driver, "cycle_log_until", lambda *a, **k: "t1")
        monkeypatch.setattr(driver, "render", lambda *a, **k: "")
        monkeypatch.setattr(
            driver, "arm_substrate", lambda c: {"model": ["m"], "effective_caps_by_task_type": {}}
        )
        monkeypatch.setattr(
            driver, "solo_absence_problems", lambda *a, **k: ["§10i: solo arm stored x"]
        )
        monkeypatch.setattr(
            driver, "_write_record", lambda _cfg, _stem, rec, _md: captured.update(rec)
        )

        driver._run_cycle(
            cfg, "nextjs_ts", "notes", title="t", stem="roll-01", assert_hash=False, identity={}
        )

        assert captured["arm"] == "solo"
        assert captured["arm_substrate"]["model"] == ["m"]
        assert captured["solo_absences"] == ["§10i: solo arm stored x"]
        assert captured["excluded_from_comparison"] is True

    @pytest.mark.parametrize(
        ("filename", "producing"),
        [
            # Han's shakeout roll 1 on deploy B′ (cyc_8c6d36b89b6d) stored every one of these.
            ("definition_of_done.json", "governance.define_done"),
            ("plan_authoring_brief.yaml", "governance.prepare_plan_authoring_brief"),
            ("implementation_plan.yaml", "governance.merge_plan"),
            ("merge_decisions.yaml", "governance.merge_plan"),
            ("planning_artifact.md", "governance.review_plan"),
            ("routes.ts", "development.develop"),
        ],
    )
    def test_the_arms_own_steps_are_not_absences(
        self, driver, tmp_path, monkeypatch, filename, producing
    ):
        """#1650. Bug this catches: the check forbade every ``governance.*`` artifact, and the
        solo task plan the window holds equal to the squad's opens every implementation run
        with ``governance.define_done``, so every Solo pair voided and the window could never
        read its criterion. The rows are real emissions from Han's shakeout, not invented."""
        import types

        d = tmp_path / "data" / "artifacts" / "p" / "cyc_1" / "run_1" / "art_1"
        d.mkdir(parents=True)
        (d / "metadata.json").write_text(
            json.dumps({"filename": filename, "metadata": {"producing_task_type": producing}})
        )
        monkeypatch.setattr(driver, "main_checkout", lambda: tmp_path)

        assert (
            driver.solo_absence_problems(types.SimpleNamespace(project="p"), "cyc_1", "run_1") == []
        )


class TestTheRecordCarriesTheCyclesCodeLineage:
    """#80: every roll record carries the framework version, commit and request profile the
    cycle row says created the cycle — observed on the record, beside the set config's typed
    `frozen_deploy_commit`, which nothing could check before (#1296).

    Enters at `collect`, the call a roll makes after it drives the cycle. Bug caught: a
    record that reads an empty lineage as an answer on a cycle created before the columns
    existed, or a query that fails the whole record on such a deploy."""

    def _collect(self, driver, tmp_path, monkeypatch, lineage_row: str) -> dict:
        import yaml

        def fake_psql(query: str) -> str:
            if "from cycle_runs where cycle_id" in query:
                return "1|implementation|completed||run_abc|1800"
            if "to_jsonb(c)->>'framework_version'" in query:
                return lineage_row
            return ""

        monkeypatch.setattr(driver, "psql", fake_psql)
        monkeypatch.setattr(driver, "artifact_dirs", lambda cfg, c, r: [])
        # #2291: the assessment is read through the CLI, which on a deploy box is the live API.
        monkeypatch.setattr(
            driver, "cycle_assessment", lambda cfg, c: {"state": "unaskable", "reason": "test"}
        )
        p = tmp_path / "set.yaml"
        p.write_text(
            yaml.safe_dump(
                {
                    "name": "t",
                    "project": "group_run",
                    "squad_profile": "full-38",
                    "request_profile": "validated-fullstack",
                    "gate_name": "g",
                    "gate_notes": "g",
                    "launch_notes": "r {roll}/{n}",
                    "shakeout_notes": "s",
                    "n_rolls": 2,
                }
            )
        )
        return driver.collect(driver.load_set_config(p), "cyc_test")

    def test_a_stamped_cycle_is_observed_and_rendered(self, driver, tmp_path, monkeypatch):
        rec = self._collect(driver, tmp_path, monkeypatch, "1.8.0|072672ef|validated-fullstack")

        assert driver.value_at(rec, "lineage.framework_version") == "1.8.0"
        assert driver.value_at(rec, "lineage.framework_git_sha") == "072672ef"
        assert driver.value_at(rec, "lineage.request_profile") == "validated-fullstack"
        rec["stack"] = "fullstack_fastapi_react"
        cfg = driver.load_set_config(tmp_path / "set.yaml")
        assert (
            "**Code, from the cycle record** framework `1.8.0` · commit `072672ef` · "
            "request profile `validated-fullstack`"
        ) in driver.render(cfg, "roll 1", rec)

    def test_a_cycle_from_before_the_columns_is_unaskable_not_empty(
        self, driver, tmp_path, monkeypatch
    ):
        """A pre-1040 deploy: `to_jsonb` answers empty strings for columns the row lacks."""
        rec = self._collect(driver, tmp_path, monkeypatch, "||validated-fullstack")

        for field in ("framework_version", "framework_git_sha"):
            ev = driver.evidence_at(rec, f"lineage.{field}")
            assert ev.state == driver.UNASKABLE
            assert "created before #80" in ev.reason
        assert driver.value_at(rec, "lineage.request_profile") == "validated-fullstack"

    def test_a_stamped_cycle_whose_image_had_no_commit_is_asked_none(
        self, driver, tmp_path, monkeypatch
    ):
        """The version was stamped, so the commit was asked; the image built without the
        deploy script recorded none. That is an answer, not an unaskable field."""
        rec = self._collect(driver, tmp_path, monkeypatch, "1.8.0||validated-fullstack")

        assert driver.evidence_at(rec, "lineage.framework_git_sha").state == driver.ASKED_NONE


class TestTheSquadSnapshotIsPinnedBeforeLaunch:
    """#1568: squad profiles live in Postgres and the API can edit one mid-set with no rebuild,
    so the frozen image ids no longer freeze the squad. A counting set pins the snapshot, and
    the live profile is compared before the roll launches."""

    def _cfg(self, driver, tmp_path, **overrides):
        import yaml

        base = {
            "name": "t",
            "project": "group_run",
            "squad_profile": "full-38",
            "request_profile": "validated-fullstack",
            "gate_name": "g",
            "gate_notes": "g",
            "launch_notes": "r {roll}/{n}",
            "shakeout_notes": "s",
            "n_rolls": 2,
        }
        base.update(overrides)
        p = tmp_path / "set.yaml"
        p.write_text(yaml.safe_dump(base))
        return driver.load_set_config(p)

    @pytest.mark.parametrize(
        ("prefix", "live", "expected"),
        [
            ("575707c58536cf3b", "575707c58536cf3b" + "0" * 48, []),
            ("", None, ["no expected_squad_snapshot_prefix"]),
            ("575707c58536cf3b", "ffff" * 16, ["SQUAD PROFILE CHANGED", "ffffffffffffffff"]),
            (
                "575707c58536cf3b",
                SystemExit("FAILED: squadops squad-profiles show"),
                ["could not read"],
            ),
        ],
        ids=["frozen squad", "no pin", "profile edited", "API unreadable"],
    )
    def test_a_counting_roll_on_a_squad_the_set_is_not_frozen_on_is_refused(
        self, driver, tmp_path, monkeypatch, prefix, live, expected
    ):
        """Bug caught: a roll launched after someone edited ``full-38`` through the API — the
        image ids unchanged, so nothing refused it, and the post-run check stopped the set only
        after the roll had spent its budget on another squad; or a counting set with no pin,
        which the post-run check skips entirely."""

        def snapshot(profile_id):
            assert profile_id == "full-38"
            if isinstance(live, BaseException):
                raise live
            return live

        monkeypatch.setattr(driver, "live_squad_snapshot", snapshot)
        problems = driver.squad_snapshot_problems(
            self._cfg(driver, tmp_path, expected_squad_snapshot_prefix=prefix)
        )

        if not expected:
            assert problems == []
        else:
            assert len(problems) == 1 and all(e in problems[0] for e in expected)

    def test_the_live_snapshot_is_the_hash_the_runtime_stamps_on_a_cycle(self, driver, monkeypatch):
        """Wiring: ``live_squad_snapshot`` over the JSON the API serves for a profile. Bug
        caught: the driver hashing a different shape than the runtime does (an override dropped,
        the version read as a string, or — since 1.8.1 — the declared role map absent from the
        response DTO or the reconstruction), so every roll is refused on an unchanged squad or
        an edited one launches.

        The pin moved TWICE at 1.8.1 and both moves are substrate, not drift: the snapshot
        payload now covers ``serves_roles`` (SIP-0108 §10i item 1), and #1619's resolution
        flattened ``full-38``'s per-agent completion caps so a one-agent arm can hold the same
        effective cap for every task type. ``full-38`` reads ``cbf3a18d`` where it read
        1.7.5's ``575707c5``. Refs stamped under the older formula are not reproducible by it
        and are not recomputed — a set pins the ref its own deploy stamps.
        """
        import asyncio

        from adapters.cycles.config_squad_profile import ConfigSquadProfile
        from squadops.api.routes.cycles.mapping import profile_to_response
        from squadops.cycles.lifecycle import compute_profile_snapshot_hash

        profile = asyncio.run(ConfigSquadProfile().get_profile("full-38"))
        served = profile_to_response(profile, is_active=False).model_dump_json()
        monkeypatch.setattr(driver, "login", lambda: None)
        monkeypatch.setattr(driver, "sh", lambda cmd, check=True: served)

        live = driver.live_squad_snapshot("full-38")

        assert live == compute_profile_snapshot_hash(profile)
        assert live.startswith("cbf3a18d903fec58")

    def test_a_changed_role_map_moves_both_readings_to_the_same_new_ref(self, driver, monkeypatch):
        """The negative side of the seam. Bug caught: the routing field entering the runtime
        hash without reaching the response DTO or the driver's reconstruction — the two
        readings then disagree on every profile and a counting set cannot launch, reading
        "SQUAD PROFILE CHANGED" on a squad nobody touched.

        Changing ONLY the declared map must move the runtime's reading and the driver's
        reading together, to the same value.
        """
        import asyncio
        import dataclasses

        from adapters.cycles.config_squad_profile import ConfigSquadProfile
        from squadops.api.routes.cycles.mapping import profile_to_response
        from squadops.cycles.lifecycle import compute_profile_snapshot_hash

        profile = asyncio.run(ConfigSquadProfile().get_profile("full-38"))
        widened = dataclasses.replace(
            profile,
            agents=(
                dataclasses.replace(profile.agents[0], serves_roles=("lead", "data")),
                *profile.agents[1:],
            ),
        )
        monkeypatch.setattr(driver, "login", lambda: None)

        monkeypatch.setattr(
            driver, "sh", lambda cmd, check=True: profile_to_response(widened).model_dump_json()
        )
        live_widened = driver.live_squad_snapshot("full-38")

        assert live_widened == compute_profile_snapshot_hash(widened)
        assert live_widened != compute_profile_snapshot_hash(profile)

    def test_the_same_map_written_in_another_order_is_the_same_squad(self, driver, monkeypatch):
        """Role service is a set, so the payload sorts it. Bug caught: an author reordering a
        declaration voids a frozen set's comparability for no reason — the squad is identical."""
        import asyncio
        import dataclasses

        from adapters.cycles.config_squad_profile import ConfigSquadProfile
        from squadops.api.routes.cycles.mapping import profile_to_response
        from squadops.cycles.lifecycle import compute_profile_snapshot_hash

        profile = asyncio.run(ConfigSquadProfile().get_profile("full-38"))
        multi = dataclasses.replace(
            profile,
            agents=(
                dataclasses.replace(profile.agents[0], serves_roles=("lead", "data")),
                *profile.agents[1:],
            ),
        )
        reordered = dataclasses.replace(
            multi,
            agents=(
                dataclasses.replace(multi.agents[0], serves_roles=("data", "lead")),
                *multi.agents[1:],
            ),
        )
        monkeypatch.setattr(driver, "login", lambda: None)
        monkeypatch.setattr(
            driver, "sh", lambda cmd, check=True: profile_to_response(reordered).model_dump_json()
        )

        assert driver.live_squad_snapshot("full-38") == compute_profile_snapshot_hash(multi)

    def test_the_launch_preflight_carries_the_refusal_and_a_shakeout_does_not(
        self, driver, tmp_path, monkeypatch
    ):
        """Wiring, entered at ``preflight``, the call the launch makes. Bug caught: the check
        written and never reached — or reached for a shakeout, whose deploy is unpinned by
        definition."""
        monkeypatch.setattr(driver, "psql", lambda *a, **k: "0")
        monkeypatch.setattr(driver, "sh", lambda *a, **k: "")
        monkeypatch.setattr(driver, "live_squad_snapshot", lambda profile_id: "ffff" * 16)
        cfg = self._cfg(driver, tmp_path, expected_squad_snapshot_prefix="575707c58536cf3b")

        counting = driver.preflight(cfg, counting=True, identity={})
        shakeout = driver.preflight(cfg, counting=False, identity={})

        assert [p for p in counting if "SQUAD PROFILE CHANGED" in p]
        assert shakeout == []

    def test_the_command_the_snapshot_reads_through_is_one_the_cli_has(self, driver, monkeypatch):
        """Bug caught (#1571 as merged): the driver ran `squadops profiles show`, which is no
        command; the CLI group is `squad-profiles`. The wiring test above replaces the shell call,
        so it could not see the name. This captures the command ``live_squad_snapshot`` actually
        runs and resolves it against the real CLI app. Control: the old name is refused."""
        import shlex

        from typer.testing import CliRunner

        from squadops.cli.main import app

        ran = []

        def fake_sh(cmd, check=True):
            ran.append(cmd)
            raise SystemExit("stop after capturing the command")

        monkeypatch.setattr(driver, "login", lambda: None)
        monkeypatch.setattr(driver, "sh", fake_sh)
        with pytest.raises(SystemExit):
            driver.live_squad_snapshot("full-38")
        args = shlex.split(ran[0])[1:]  # drop the squadops executable

        runner = CliRunner()
        real = runner.invoke(app, [*args, "--help"])
        old = runner.invoke(app, ["--format", "json", "profiles", "show", "full-38", "--help"])

        assert real.exit_code == 0, real.output
        assert old.exit_code != 0


class TestRepairRevisionForms:
    """SIP-0107 §46a / §39.8: the record says, per repair, the edit form it was offered and the
    form its response took — the fact deploy B's Next.js repair could not be read for."""

    def _line_the_handler_logs(self, caplog, offered, outputs, base_chars=None):
        import logging
        from types import SimpleNamespace

        from squadops.capabilities.handlers.impl.repair_handlers import (
            DevelopmentCorrectionRepairHandler,
        )

        result = SimpleNamespace(success=True, outputs=outputs)
        with caplog.at_level(logging.INFO):
            DevelopmentCorrectionRepairHandler()._record_revision_form(
                offered, result, base_chars, decision_section="rule"
            )
        (message,) = [
            r.getMessage() for r in caplog.records if "repair_revision_form" in r.getMessage()
        ]
        # As the container's log formatter writes it: timestamp, logger, level, message.
        return f"2026-09-15 04:06:39,383 - squadops.capabilities.handlers.impl.repair_handlers - INFO - {message}"

    def test_the_driver_reads_the_line_the_repair_handler_writes(self, driver, caplog):
        """Bug caught: the handler's line and the driver's parse drifting apart, so every repair
        on the deploy reads as absent. The line is produced by the handler itself, not typed
        here."""
        line = self._line_the_handler_logs(
            caplog,
            {"app/runs/[run_id]/page.tsx": 4},
            {"artifacts": [{"name": "app/runs/[run_id]/page.tsx", "type": "source"}]},
            {"app/runs/[run_id]/page.tsx": 5785},
        )

        # The agents' window keeps the line (the filter the live read applies first).
        assert driver._agent_lines_of_interest([line, "unrelated line"]) == [line]
        (form,) = driver.repair_revision_forms([line, "unrelated line"])

        assert form["handler"] == "development_correction_repair_handler"
        assert form["form"] == "whole_file"
        assert form["whole_file_offered"] == ["app/runs/[run_id]/page.tsx"]
        # §46o: a file re-emitted whole is the whole file replaced, byte-identical or not.
        assert form["replaced"] == {
            "app/runs/[run_id]/page.tsx": {"chars": 5785, "of": 5785, "pct": 100}
        }
        # #1661: the decision section the brief carried rides the same line into the record.
        assert form["decision_section"] == "rule"
        assert driver._render_revision_forms([form]) == (
            "development_correction_repair_handler whole_file "
            "(app/runs/[run_id]/page.tsx; offered 1; decision section: rule; "
            "replaced 100% app/runs/[run_id]/page.tsx)"
        )

    def test_a_scoped_repair_names_its_modes_and_its_result(self, driver):
        """§39.8: structural target used / exact anchored target used / region replacement used.
        Bug caught: a scoped repair rendered like a whole-file one, with no mode named."""
        form = {
            "handler": "qa_test_repair_handler",
            "form": "edits",
            "offered": {"a.ts": 3},
            "modes": ["anchored", "structural"],
            "accepted": False,
            "refusals": 2,
        }

        assert driver._render_revision_forms([form]) == (
            "qa_test_repair_handler edits (anchored/structural; offered 1; refused (2))"
        )

    def test_a_whole_file_never_offered_is_named_as_such(self, driver):
        """SIP-0107 §46p (#1583): a base file re-emitted whole in fill mode, where no edit form
        is offered, must read as a whole-file response and say it was never offered — not as a
        new file the repair created."""
        form = {
            "handler": "qa_test_repair_handler",
            "form": "whole_file",
            "offered": {},
            "fills": 8,
            "whole_file_offered": [],
            "whole_file_unoffered": ["__tests__/runs-ui.test.ts"],
            "replaced": {"__tests__/runs-ui.test.ts": {"chars": 11245, "of": 11245, "pct": 100}},
        }

        assert driver._render_revision_forms([form]) == (
            "qa_test_repair_handler whole_file (never offered: __tests__/runs-ui.test.ts; "
            "offered 0; replaced 100% __tests__/runs-ui.test.ts)"
        )

    def test_an_accepted_scoped_repair_renders_how_much_of_each_file_it_replaced(self, driver):
        """SIP-0107 §46o. Bug caught (readiness probe v2, 2026-09-15): a structural REPLACE of
        every function in routes.py — 93% of the file, authored blind — rendered exactly like
        the five-line edit made with the file shown, and counted toward N the same way."""
        form = {
            "handler": "development_correction_repair_handler",
            "form": "edits",
            "offered": {"backend/routes.py": 6, "backend/main.py": 1},
            "modes": ["structural"],
            "accepted": True,
            "refusals": 0,
            "fragment_anchors": 1,
            "replaced": {
                "backend/routes.py": {"chars": 2825, "of": 3035, "pct": 93},
                "backend/main.py": {"chars": 12, "of": None, "pct": None},
            },
        }

        assert driver._render_revision_forms([form]) == (
            "development_correction_repair_handler edits (structural; offered 2; accepted; "
            "1 fragment anchor(s); replaced ?% backend/main.py; replaced 93% backend/routes.py)"
        )

    def test_an_unparseable_line_is_kept_not_dropped(self, driver):
        """Bug caught: a changed line format reading as fewer repairs instead of as unreadable."""
        forms = driver.repair_revision_forms(["x - INFO - repair_revision_form {not json"])

        assert forms == [{"unparsed": "x - INFO - repair_revision_form {not json"}]
        assert driver._render_revision_forms(forms) == "UNPARSED line"

    @pytest.mark.parametrize(
        ("context", "state"),
        [
            ({"no_emission_shape_lines": False, "no_correction_round": True}, "unaskable"),
            (
                {
                    "no_emission_shape_lines": False,
                    "no_correction_round": False,
                    "no_repair_revision_form_line": True,
                },
                "unaskable",
            ),
        ],
        ids=["clean roll", "a round but no line"],
    )
    def test_no_form_line_is_unaskable_never_zero_repairs(self, driver, context, state):
        """#1445. Bug caught: a pre-instrument image, or a round that dispatched no repair,
        reading as `none (asked)` — as though repairs happened and none took a form."""
        out = driver.with_states("loop_texture", {"repair_revision_forms": []}, context)

        assert out["repair_revision_forms"]["state"] == state


class TestPassAndReTakeRevisionForms:
    """1.8.2 deploy A (pre-registration §3c, §3f): a self-evaluation pass and a qa re-take log
    their revision forms under their own markers (SIP-0086 §12a change 3). The driver read only
    ``repair_revision_form`` until deploy A's first diagnostic showed it — so N's qa re-takes,
    which §3c counts by their ``qa_retake_revision_form`` line, reached no record."""

    # `compile-loop`, cyc_eb4ed3bde52d, 2026-09-25: the develop agent's three passes and the
    # builder's one repair, as the containers logged them (JSON abridged to the fields read).
    _BASE = "squadops.capabilities.handlers.cycle.base - INFO - self_eval_revision_form "
    _WINDOW = [
        f"2026-09-25 12:55:05,543 - {_BASE}"
        '{"accepted": false, "edited": [], "form": "edits", "handler": '
        '"development_develop_handler", "pass": 1, "refusals": 3}',
        f"2026-09-25 12:56:47,424 - {_BASE}"
        '{"accepted": true, "edited": ["app/api/runs/route.ts"], "form": "edits", "handler": '
        '"development_develop_handler", "pass": 2, "refusals": 0}',
        f"2026-09-25 13:02:42,173 - {_BASE}"
        '{"accepted": true, "edited": ["app/page.tsx"], "form": "edits", "handler": '
        '"development_develop_handler", "pass": 1, "refusals": 0}',
        "2026-09-25 13:05:05,784 - squadops.capabilities.handlers.impl.repair_handlers - INFO - "
        'repair_revision_form {"accepted": true, "edited": ["assembly_notes.md"], "form": '
        '"edits", "handler": "builder_assemble_repair_handler"}',
    ]

    def test_each_form_is_read_into_its_own_field(self, driver):
        """Bug caught: a pass's line filtered out of the agents' window (every pass reads as
        absent), or read as a repair — §46a's per-cell repair count inflated by passes."""
        kept = driver._agent_lines_of_interest([*self._WINDOW, "unrelated line"])
        out = driver.texture_from_agent_lines(kept)

        assert [(f["pass"], f["accepted"]) for f in out["self_eval_revision_forms"]] == [
            (1, False),
            (2, True),
            (1, True),
        ]
        assert [f["handler"] for f in out["repair_revision_forms"]] == [
            "builder_assemble_repair_handler"
        ]
        assert out["qa_retake_revision_forms"] == []

    def test_the_driver_reads_the_line_a_qa_re_take_writes(self, driver, caplog):
        """No re-take has run on a deploy carrying the line, so it is produced by the handler
        itself, not typed here. Bug caught: the re-take's line and the driver's parse drifting
        apart, so N's qa cells read no re-take however many ran."""
        import logging
        from types import SimpleNamespace

        from squadops.capabilities.handlers.cycle.qa_test import QATestHandler, _WholeFileTests

        suite = (
            "def test_create_run(client):\n    assert client.post('/api/runs').status_code == 200\n"
        )
        edit = (
            "```edit:tests/test_runs.py\n<<<<<<< SEARCH\n    assert client.post('/api/runs')"
            ".status_code == 200\n=======\n    assert client.post('/api/runs').status_code == 201"
            "\n>>>>>>> REPLACE\n```\n"
        )
        inputs = {
            "retake_current_files": {"tests/test_runs.py": suite},
            "expected_artifacts": ["tests/test_runs.py"],
        }
        handler = QATestHandler()
        with caplog.at_level(logging.INFO):
            handler._apply_retake_edits(
                SimpleNamespace(task_id="task-1"),
                edit,
                inputs,
                _WholeFileTests(handler, inputs),
                {"tests/test_runs.py": 1},
            )
        (message,) = [
            r.getMessage() for r in caplog.records if "qa_retake_revision_form" in r.getMessage()
        ]
        line = f"2026-09-25 14:00:00,000 - squadops.capabilities.handlers.cycle.qa_test - INFO - {message}"

        out = driver.texture_from_agent_lines(driver._agent_lines_of_interest([line]))

        (form,) = out["qa_retake_revision_forms"]
        assert (form["handler"], form["form"], form["edited"]) == (
            "qa_test_handler",
            "edits",
            ["tests/test_runs.py"],
        )
        assert out["repair_revision_forms"] == []
        assert "pass" not in form
        assert driver._render_revision_forms([form]).startswith("qa_test_handler edits (")

    @pytest.mark.parametrize(
        ("field", "condition"),
        [
            ("self_eval_revision_forms", "no_self_eval_revision_form_line"),
            ("qa_retake_revision_forms", "no_qa_retake_revision_form_line"),
        ],
    )
    def test_no_form_line_is_unaskable_never_zero(self, driver, field, condition):
        """#1445. Bug caught: a roll with no pass offered the form, or an image predating the
        line, reading `none (asked)` — as though passes ran and none took a form."""
        out = driver.with_states(
            "loop_texture", {field: []}, {"no_emission_shape_lines": False, condition: True}
        )

        assert out[field]["state"] == "unaskable"
        assert "predates the instrument" in out[field]["reason"]


class TestAReTakesVerificationIsRecorded:
    """#1724: a qa re-take completes on the ordinary task path, where no patch verification or
    identity line is written, so the record carried its revision form and nothing that
    verified it — and a self-evaluation pass that wrote a file left no form at all. Read here
    from A′'s Next.js re-take (cyc_96656c0e48be, eve), whose lines are the registry's sample."""

    _NEXT_TASK = (
        "2026-09-28 12:40:02,110 - squadops.capabilities.handlers.emission_log - INFO - "
        "qa_test_handler emission shape: chars=5120 completion_tokens=2900 reasoning_chars=100 "
        "fences={'fill': 0, 'path': 2, 'plain': 0} head=\"```typescript:__tests__/x.test.ts\""
    )

    def _window(self, driver, monkeypatch, eve_lines):
        monkeypatch.setattr(
            driver,
            "docker_logs",
            lambda container, since, until=None: (
                ["noise", *eve_lines] if container == "squadops-eve" else ["noise"]
            ),
        )
        return driver.texture_from_agent_lines(driver.agent_log_window("2026-09-28T12:30:00Z"))

    @pytest.mark.parametrize(
        ("suite_line", "expected_suite"),
        [
            (
                None,
                {"framework": "vitest", "executed": True, "exit_code": 0, "tests_passed": True},
            ),
            (
                "2026-09-28 12:38:11,749 - squadops.capabilities.handlers.cycle.qa_test - INFO - "
                "qa_test_handler suite: framework=vitest executed=True exit_code=1 "
                "tests_passed=False test_files=10 source_files=17 uncollected=[] error=''",
                {"framework": "vitest", "executed": True, "exit_code": 1, "tests_passed": False},
            ),
            (_NEXT_TASK, None),
        ],
        ids=["verified: suite passed (A′ d5)", "suite ran and failed", "next task, no suite"],
    )
    def test_a_retake_and_what_verified_it_reach_the_record(
        self, driver, monkeypatch, suite_line, expected_suite
    ):
        """Wiring: raw container lines through the agent filter into the texture the record is
        built from. Bug this catches: the filter dropping the typed-check, trigger or suite line
        (each needs its own key), a re-take's episode running on into the next task, or a suite
        that failed reading as no verification at all."""
        lines = list(driver.AGENT_MARKER_SAMPLES["retake_verifications"])
        if suite_line is not None:
            lines[-1] = suite_line

        (episode,) = self._window(driver, monkeypatch, lines)["retake_verifications"]

        assert episode["task_index"] == 4
        assert episode["edited"] == ["__tests__/runs-api.test.ts"]
        assert episode["failed_on_retake"] == ["assertion_kinds_match", "dom_anchor_queries"]
        assert episode["self_eval_trigger"] == [
            "expected_artifacts",
            "acceptance:assertion_kinds_match",
            "acceptance:dom_anchor_queries",
        ]
        assert [
            (e["first_path"], e["re_emits_offered"], e["chars"])
            for e in episode["self_eval_emissions"]
        ] == [("__tests__/participants.test.ts", True, 6972)]
        assert episode["suite"] == expected_suite

    def test_a_pass_that_writes_a_file_is_recorded_and_a_fill_only_pass_is_not(
        self, driver, monkeypatch
    ):
        """#1724 item 2. Bug this catches: a pass that wrote a whole file reading as no pass
        (it logs no revision form), or a fill-only pass — which merges into slots and writes
        no file — counted as one that did."""
        (pass_line,) = driver.AGENT_MARKER_SAMPLES["self_eval_file_emissions"]
        fill_only = pass_line.replace("'fill': 0, 'path': 1", "'fill': 3, 'path': 0")

        out = self._window(driver, monkeypatch, [pass_line, fill_only])

        assert out["self_eval_file_emissions"] == [
            {
                "handler": "qa_test_handler",
                "at": "2026-09-28T12:37:53.271+00:00",
                "chars": 6972,
                "path_fences": 1,
                "plain_fences": 0,
                "first_path": "__tests__/participants.test.ts",
            }
        ]

    # Real: A′'s `own-frame-then-prose-repair` (React), run_99242d1e947f — m005's first dispatch,
    # its re-dispatch for the re-take, then m006's (the saved runtime-api log, 2026-09-28).
    _DISPATCHES = [
        "2026-09-28 13:30:20,315 INFO squadops.execution.task_dispatcher: Dispatched task "
        "task-run_99242d1e-m005-qa.test (qa.test) to eve_comms, awaiting reply on eve_replies",
        "2026-09-28 13:36:04,038 INFO squadops.execution.task_dispatcher: Dispatched task "
        "task-run_99242d1e-m005-qa.test (qa.test) to eve_comms, awaiting reply on eve_replies",
        "2026-09-28 13:38:40,000 INFO squadops.execution.task_dispatcher: Dispatched task "
        "task-run_99242d1e-m004-builder.assemble (builder.assemble) to bob_comms, awaiting reply",
        "2026-09-28 13:38:53,927 INFO squadops.execution.task_dispatcher: Dispatched task "
        "task-run_99242d1e-m006-qa.test (qa.test) to eve_comms, awaiting reply on eve_replies",
    ]

    @pytest.mark.parametrize(
        ("at", "task_index", "task_index_from"),
        [
            ("2026-09-28T13:38:49.000+00:00", 5, "dispatch"),
            ("2026-09-28T13:48:20.000+00:00", 6, "dispatch"),
            ("2026-09-28T13:29:00.000+00:00", None, None),
        ],
        ids=[
            "m005's re-take (a later m006 dispatch and another type ignored)",
            "m006's re-take",
            "no dispatch before it",
        ],
    )
    def test_a_retake_whose_checks_all_passed_is_indexed_by_its_dispatch(
        self, driver, at, task_index, task_index_from
    ):
        """Bug this catches: a re-take whose checks all passed — which logs no typed-check line,
        four of A′'s six — left without an index, so its stored evaluation never joined; or
        indexed by a later dispatch, or another task type's."""
        episodes = [{"at": at, "task_type": "qa.test", "task_index": None}]

        (indexed,) = driver.index_retakes_by_dispatch(episodes, self._DISPATCHES)

        assert (indexed["task_index"], indexed.get("task_index_from")) == (
            task_index,
            task_index_from,
        )
        (joined,) = driver.join_retake_evaluations([indexed], {})
        if task_index is None:
            assert joined["final_evaluation_reason"] == (
                "neither a typed-check line nor a dispatch named the re-take's task index"
            )

    def _store(self, root, art, created_at, statuses):
        d = root / "data" / "artifacts" / "p" / "cyc_1" / "run_1" / art
        d.mkdir(parents=True)
        (d / "metadata.json").write_text(json.dumps({"artifact_id": art, "created_at": created_at}))
        (d / "typed_check_evaluation_task_4.json").write_text(
            json.dumps(
                {
                    "task_index": 4,
                    "workspace_revision_id": "3da2d267",
                    "evaluations": [
                        {"check": f"c{i}", "status": status} for i, status in enumerate(statuses)
                    ],
                }
            )
        )

    @pytest.mark.parametrize(
        ("stored", "expected_artifact", "reason"),
        [
            (
                [
                    ("art_first", "2026-09-28 12:29:13.721481+00:00", ["passed", "failed"]),
                    ("art_retake", "2026-09-28 12:38:24.224435+00:00", ["passed", "passed"]),
                ],
                "art_retake",
                None,
            ),
            (
                [("art_first", "2026-09-28 12:29:13.721481+00:00", ["passed", "failed"])],
                None,
                "no evaluation of task 4 was stored after the re-take",
            ),
        ],
        ids=["the evaluation after the re-take", "only the failed attempt's"],
    )
    def test_the_retake_is_joined_to_the_evaluation_its_task_stored_after_it(
        self, driver, monkeypatch, tmp_path, stored, expected_artifact, reason
    ):
        """Bug this catches: the failed first attempt's evaluation — same task, same workspace
        revision — credited as the re-take's verification, which is the one reading the join
        exists to rule out."""
        import types

        for art, created_at, statuses in stored:
            self._store(tmp_path, art, created_at, statuses)
        monkeypatch.setattr(driver, "main_checkout", lambda: tmp_path)
        episodes = [{"at": "2026-09-28T12:36:47.305+00:00", "task_index": 4}]

        (joined,) = driver.join_retake_evaluations(
            episodes,
            driver.stored_task_evaluations(types.SimpleNamespace(project="p"), "cyc_1", "run_1"),
        )

        final = joined["final_evaluation"]
        assert (final or {}).get("artifact_id") == expected_artifact
        assert joined.get("final_evaluation_reason") == reason
        if final:
            assert final["statuses"] == {"passed": 2}
            assert final["workspace_revision_id"] == "3da2d267"


class TestASeamIsReadOnlyWhenItsFaultApplied:
    """#1588: the 1.8.0 own-frame diagnostic's run 1 (cyc_eee9b62e6a4f) credited L4 on a
    refund the dev's prose answer had earned — in a cycle where the qa repair the fault
    targets never ran and the fault was never applied. A seam reading is a claim about what
    the fault's application caused, so it reads the fault hook's own APPLIED lines first."""

    _APPLIED_OWN_FRAME = (
        "2026-09-16 06:52:12,001 - squadops.capabilities.handlers.fault_injection - WARNING - "
        "fault_injection: APPLIED qa_suite_own_frame_failure to task=task-run_b8cc47c5-m005-qa.test "
        "handler=qa_test_handler chars 8360 -> 8482 scope=first_attempt (found_in=#1270 — React "
        "roll 4 (cyc_de4b2dea73a0), R2 falsified exercises=L7 (#1270): an own-frame failure in a "
        "qa-owned file routes to `qa.test_repair`) — this cycle is a DIAGNOSTIC and must not be counted"
    )
    _APPLIED_PROSE_ONLY = (
        "2026-09-16 06:53:08,410 - squadops.capabilities.handlers.fault_injection - WARNING - "
        "fault_injection: APPLIED repair_prose_only to task=repair-run_b8cc47c5-00-qa.test_repair "
        "handler=qa_test_repair_handler chars 199 -> 48 scope=first_attempt (found_in=#1273 — "
        "Next.js roll 1 (cyc_9be98128f0e9) exercises=L4 (#1273): a prose-only repair is refunded "
        "rather than verified) — this cycle is a DIAGNOSTIC and must not be counted"
    )
    _OUT_OF_SCOPE = (
        "2026-09-16 06:56:31,377 - squadops.capabilities.handlers.fault_injection - INFO - "
        "fault_injection: qa_suite_own_frame_failure declared for task-run_57e2c248-m005-qa.test "
        "but this attempt is outside its scope (first_attempt) — not applied (the recovery path "
        "under test runs clean)"
    )
    _REFUND_0 = (
        "correction attempt 0 refunded: the repair emitted no content (signature unreported), "
        "so the round is re-taken rather than spent (refund 1 of 3, #1053/#998)"
    )

    def test_the_hooks_lines_are_read_into_applied_and_out_of_scope_attempts(self, driver):
        """The parser, on the lines the agents wrote on 2026-09-16."""
        out = driver.faults_applied([self._APPLIED_OWN_FRAME, self._OUT_OF_SCOPE, "noise"])
        assert out == {
            "qa_suite_own_frame_failure": {
                "applied": [
                    {
                        "task": "task-run_b8cc47c5-m005-qa.test",
                        "handler": "qa_test_handler",
                        "chars_before": 8360,
                        "chars_after": 8482,
                        "scope": "first_attempt",
                    }
                ],
                "out_of_scope": [
                    {"task": "task-run_57e2c248-m005-qa.test", "scope": "first_attempt"}
                ],
                "did_not_bite": [],
            }
        }
        assert driver.faults_applied([]) == {}

    def test_the_agent_window_keeps_the_hooks_lines(self, driver, monkeypatch):
        """Wiring: the filter that feeds ``loop_texture`` must keep the fault hook's lines, or
        every reading below is blind with every unit test green."""
        monkeypatch.setattr(
            driver,
            "docker_logs",
            lambda container, since, until=None: ["noise", self._APPLIED_PROSE_ONLY],
        )
        lines = driver.agent_log_window("2026-09-16T06:00:00Z")
        assert len(driver.faults_applied(lines)["repair_prose_only"]["applied"]) == len(
            driver.AGENT_SERVICES
        )

    # Real: A′'s `dev-lane-fastapi-react` run 1, cyc_25a7a6ad8ebd (neo), 2026-09-28 (#1718).
    _DID_NOT_BITE = (
        "2026-09-28 15:12:03,429 - squadops.capabilities.handlers.fault_injection - WARNING - "
        "fault_injection: DID NOT BITE dev_join_response_omits_declared_fields on "
        "task=task-run_d2b1a457-{}-development.develop handler=development_develop_handler — "
        "the emission was returned unchanged (3688 chars), so the downstream path runs as if no "
        "fault were declared. THIS DIAGNOSTIC PROVES NOTHING about the dev lane: a probe failure "
        "on a developer-owned route is repaired by a development repair aimed at the probe-owned "
        "slot, verified and applied."
    )
    # The planted-row form, as ``fault_injection.inject`` writes it (no real one yet).
    _NO_SHAPE = (
        "2026-09-25 14:14:19,403 - squadops.capabilities.handlers.fault_injection - WARNING - "
        "fault_injection: DID NOT BITE false_criterion_alias_import on "
        "task=task-run_27462d5a-m000-development.develop handler=development_develop_handler — "
        "no artifact carries the shape its row is about. THIS DIAGNOSTIC PROVES NOTHING about L3."
    )

    @pytest.mark.parametrize(
        ("neo_lines", "fault", "reason"),
        [
            (
                list(map(_DID_NOT_BITE.format, ("m000", "m001", "m002", "m003"))),
                "dev_join_response_omits_declared_fields",
                "the fault never applied — declared for "
                "task-run_d2b1a457-m000-development.develop, "
                "task-run_d2b1a457-m001-development.develop, "
                "task-run_d2b1a457-m002-development.develop, "
                "task-run_d2b1a457-m003-development.develop, each attempt ran, and the fault "
                "found nothing to change (DID NOT BITE: emission_unchanged); the seam was not "
                "exercised, so this is neither YES nor NO (#1588)",
            ),
            (
                [_NO_SHAPE],
                "false_criterion_alias_import",
                "the fault never applied — declared for "
                "task-run_27462d5a-m000-development.develop, each attempt ran, and the fault "
                "found nothing to change (DID NOT BITE: no_shape_to_plant); the seam was not "
                "exercised, so this is neither YES nor NO (#1588)",
            ),
            (
                [],
                "dev_join_response_omits_declared_fields",
                "the fault never applied — no attempt of its target task ran; the seam was not "
                "exercised, so this is neither YES nor NO (#1588)",
            ),
        ],
        ids=["ran and unchanged (A′ d7 run 1)", "ran with no shape to plant", "never ran"],
    )
    def test_an_unbitten_fault_is_named_as_ran_not_as_never_ran(
        self, driver, monkeypatch, neo_lines, fault, reason
    ):
        """#1718. Bug this catches: the hook's DID NOT BITE lines kept by the agent filter and
        dropped by the parser, so four develop attempts that ran read as "no attempt of its
        target task ran" — and A′'s dev-lane spent its second run on the wrong question.
        Wiring: raw container lines through the agent window, the texture the record is built
        from, and the seam reading; a prepared ``faults_applied`` would pass without the fix."""
        monkeypatch.setattr(
            driver,
            "docker_logs",
            lambda container, since, until=None: (
                ["noise", *neo_lines] if container == "squadops-neo" else ["noise"]
            ),
        )
        texture = driver.texture_from_agent_lines(driver.agent_log_window("2026-09-28T15:00:00Z"))
        rec = {"correction_rounds": 0, "loop_texture": texture}

        reading = driver.seam_readouts((fault,), rec)[fault]

        assert reading["reached"] is None
        assert reading["unaskable"]["loop_texture.faults_applied"] == reason

    @staticmethod
    def _rec(faults_applied=None, **texture):
        rec = {"correction_rounds": 1, "loop_texture": dict(texture)}
        if faults_applied is not None:
            rec["loop_texture"]["faults_applied"] = faults_applied
        return rec

    def test_a_refund_with_the_fault_never_applied_is_neither_yes_nor_no(self, driver):
        """The run-1 shape: the dev's refund present, no qa repair ever dispatched."""
        rec = self._rec(faults_applied={}, refunded_rounds=[self._REFUND_0])
        out = driver.seam_readouts(("repair_prose_only",), rec)["repair_prose_only"]
        assert out["reached"] is None
        assert out["applied"] == []
        assert "never applied" in out["unaskable"]["loop_texture.faults_applied"]
        assert (
            "no attempt of its target task ran" in out["unaskable"]["loop_texture.faults_applied"]
        )

    def test_a_fault_declared_but_out_of_scope_on_every_attempt_names_the_attempts(self, driver):
        applied = driver.faults_applied([self._OUT_OF_SCOPE])
        rec = self._rec(faults_applied=applied, qa_owned_routed=["qa_owned_routed …"])
        out = driver.seam_readouts(("qa_suite_own_frame_failure",), rec)
        reading = out["qa_suite_own_frame_failure"]
        assert reading["reached"] is None
        assert (
            "task-run_57e2c248-m005-qa.test" in reading["unaskable"]["loop_texture.faults_applied"]
        )
        assert "outside its scope" in reading["unaskable"]["loop_texture.faults_applied"]

    def test_l4_is_the_refund_of_the_round_the_fault_stripped(self, driver):
        """Run 2 of the same diagnostic: the fault applied to round 0's qa repair and round 0
        was refunded — reached. A refund of a different round is not this seam."""
        applied = driver.faults_applied([self._APPLIED_PROSE_ONLY])
        reached = driver.seam_readouts(
            ("repair_prose_only",),
            self._rec(faults_applied=applied, refunded_rounds=[self._REFUND_0]),
        )["repair_prose_only"]
        assert reached["reached"] is True
        assert reached["evidence"] == [self._REFUND_0]
        assert reached["applied"][0]["task"] == "repair-run_b8cc47c5-00-qa.test_repair"

        other_round = self._REFUND_0.replace("attempt 0", "attempt 1")
        not_this = driver.seam_readouts(
            ("repair_prose_only",), self._rec(faults_applied=applied, refunded_rounds=[other_round])
        )["repair_prose_only"]
        assert not_this["reached"] is False
        assert not_this["evidence"] == []

    def test_l2_is_the_retest_of_the_faulted_qa_task(self, driver):
        applied = {
            "qa_suite_absent": {
                "applied": [
                    {
                        "task": "task-run_x-m006-qa.test",
                        "handler": "qa_test_handler",
                        "chars_before": 11884,
                        "chars_after": 48,
                        "scope": "all_emission_attempts",
                    }
                ],
                "out_of_scope": [],
            }
        }
        own = "patch_retest task=task-run_x-m006-qa.test status=SUCCEEDED passed=True"
        other = "patch_retest task=task-run_x-m005-qa.test status=SUCCEEDED passed=True"
        yes = driver.seam_readouts(
            ("qa_suite_absent",), self._rec(faults_applied=applied, retests=[other, own])
        )["qa_suite_absent"]
        assert yes["reached"] is True
        assert yes["evidence"]["retests_of_the_faulted_task"] == [own]
        no = driver.seam_readouts(
            ("qa_suite_absent",), self._rec(faults_applied=applied, retests=[other])
        )["qa_suite_absent"]
        assert no["reached"] is False

    def test_a_record_that_predates_the_field_keeps_its_reading_and_says_so(self, driver):
        """Older records are re-rendered, not re-read: their readings stand on the seam's
        evidence, and the absence of the applied fact is named rather than inferred."""
        out = driver.seam_readouts(
            ("repair_prose_only",), self._rec(refunded_rounds=[self._REFUND_0])
        )
        reading = out["repair_prose_only"]
        assert reading["reached"] is True
        assert reading["applied"] == []
        assert "predates" in reading["unaskable"]["loop_texture.faults_applied"]

    def test_the_headline_renders_the_three_states_and_the_applied_facts(self, driver):
        assert driver._seam_state({"seam": "L4", "reached": None}) == "UNASKABLE"
        assert driver._seam_state({"seam": "L4", "reached": True}) == "YES"
        assert driver._seam_state({"seam": "L4", "reached": False}) == "NO"
        assert driver._seam_state({"seam": None, "reached": None}) == "NO READOUT"
        words = driver._applied_words(
            {
                "applied": [
                    {
                        "task": "repair-run_b8cc47c5-00-qa.test_repair",
                        "chars_before": 199,
                        "chars_after": 48,
                    }
                ]
            }
        )
        assert words == " — fault applied to `repair-run_b8cc47c5-00-qa.test_repair` (199→48 chars)"
        assert driver._applied_words({"applied": []}) == ""


class TestL7ReadsTheRoutingMechanismNotAMarker:
    """#1130's `qa_owned_routed` is one of five branches that route an own-frame failure to
    the qa repair. Deploy A's cyc_464625db7c2b routed through #1581's unanimity branch and L7
    read NO on an invariant that HELD — and `qa_owned_routed: []` is also the signature of the
    real #1130/#1270 defect, so the two were indistinguishable. Same family as #1616."""

    # deploy A's line, verbatim from squadops-runtime-api
    UNANIMITY = (
        "correction_repair_locus: own_artifact — analyzer_and_decision_unanimous: the analyzer "
        "implicated only __tests__/api.test.ts and the decision named only qa.test; qa.test "
        "re-authors __tests__/api.test.ts (#1581)"
    )
    QA_OWNED = (
        "correction_repair_locus: own_artifact — qa_owned_routed: qa.test raised a defect in its "
        "own frame"
    )
    # the branch that took the unanimity branch's place (#3488)
    ANSWERED = (
        "correction_repair_locus: own_artifact — analysis_says_tests: the analysis answered that "
        "the tests are wrong, in __tests__/api.test.ts; qa.test re-authors __tests__/api.test.ts "
        "(#3488)"
    )
    APPLIED = [{"task": "task-run_e1546b2f-m006-qa.test", "handler": "qa_test_handler"}]

    def _rec(self, driver, loci, applied=None):
        return {
            "loop_texture": {
                "own_artifact_locus": loci,
                "faults_applied": {
                    "qa_suite_own_frame_failure": {
                        "applied": self.APPLIED if applied is None else applied
                    }
                },
            }
        }

    @pytest.mark.parametrize("branch", ["UNANIMITY", "QA_OWNED", "ANSWERED"])
    def test_a_branch_that_routes_to_the_qa_repair_reads_as_reached(self, driver, branch):
        """The bug: deploy A's run 1 read NO while the failure did route to the qa repair, by a
        branch the predicate didn't name."""
        line = getattr(self, branch)
        reached, evidence = driver._qa_own_frame_routed_reading(self._rec(driver, [line]))
        assert reached is True
        assert evidence == [line]

    def test_no_own_artifact_locus_still_reads_NOT_reached(self, driver):
        """The defect this seam exists to catch (#1130/#1270): the own-frame finding is
        discarded and the failure routes to the dev chain, which leaves NO own_artifact
        locus. Widening the reader must not swallow this."""
        reached, evidence = driver._qa_own_frame_routed_reading(self._rec(driver, []))
        assert reached is False
        assert evidence == []

    @pytest.mark.parametrize(
        "why",
        [
            "the decision names development.develop and mentions the suite nowhere",
            "the analysis answered that the application is wrong",
        ],
        ids=["before #3488", "since"],
    )
    def test_a_disputed_own_artifact_line_reads_NOT_reached(self, driver, why):
        """#1054's branch logs `own_artifact DISPUTED`, sets the locus to UNKNOWN and falls
        through to the DEV CHAIN — the opposite of this seam's question. A prefix match on
        `correction_repair_locus: own_artifact` swallows it and reads YES on a routing that
        was explicitly refused, which is the #1130/#1270 defect reading as a pass."""
        disputed = (
            f"correction_repair_locus: own_artifact DISPUTED \u2014 {why}, so qa.test does not "
            "re-author its own __tests__/api.test.ts; the read falls back to the dev chain "
            "(#1054)"
        )
        reached, evidence = driver._qa_own_frame_routed_reading(self._rec(driver, [disputed]))
        assert reached is False
        assert evidence == []

    def test_the_repair_tasks_own_locus_does_not_answer_for_the_failed_task(self, driver):
        """A substring join makes `qa.test` match `qa.test_repair`, so the repair task's own
        affirmative locus would answer for the task that failed."""
        repair_locus = (
            "correction_repair_locus: own_artifact \u2014 qa.test_repair re-produces "
            "__tests__/api.test.ts"
        )
        reached, evidence = driver._qa_own_frame_routed_reading(self._rec(driver, [repair_locus]))
        assert reached is False
        assert evidence == []

    def test_a_locus_for_another_task_type_does_not_excuse_this_one(self, driver):
        """#1616's lesson: a flattened join lets one round's evidence answer another's."""
        other = (
            "correction_repair_locus: own_artifact — development.develop re-fills slot(s) x "
            "in backend/routes.py (#970)"
        )
        reached, evidence = driver._qa_own_frame_routed_reading(self._rec(driver, [other]))
        assert reached is False
        assert evidence == []


class TestTheRefutationMarkerSurvivesTheRuntimeFilter:
    """#1631, ONE marker — not the general property. A class-closing test was attempted and
    dropped as unsound (#1632); naming this class for the general property would let an
    auditor grep it and believe #1632 was already closed.

    `_runtime_lines_of_interest` gates which runtime lines any collector sees. #968's
    prose refutation is logged on its OWN line carrying no other key, and the marker was never
    added — so `analyzer_claims_refuted` read empty, `_a1_reading` requires >=1 refutation, and
    A1 read NO on a mechanism that fired. Two shakeout runs were spent on it.

    #1616 added that reader and verified it by feeding `docker logs` output straight in,
    BYPASSING this filter. That proved the function and said nothing about the wiring — the
    #1250/#1256/#1261 shape. These tests enter at the filter."""

    REFUTATION = (
        "2026-09-21 10:43:35,824 WARNING squadops.execution.correction_runner: "
        "analyzer_claim_refuted task=task-run_01bb55b8-m005-qa.test "
        "decision_task=corr-run_01bb55b8-00-governance.correction_decision "
        "paths=backend/__squadops_injected_fault__.py"
    )

    def test_the_refutation_line_reaches_A1_from_the_raw_log(self, driver):
        """Entered at the filter, not at the reader: the raw line must survive, parse, and
        make A1 readable. This is the assertion whose absence cost two runs."""
        kept = driver._runtime_lines_of_interest([self.REFUTATION])
        assert kept, "the refutation line must survive the runtime filter"

        refutations = driver.analyzer_claims_refuted(kept)
        assert len(refutations) == 1
        assert refutations[0]["decision_task"] == (
            "corr-run_01bb55b8-00-governance.correction_decision"
        )

        rec = {
            "loop_texture": {
                "analyzer_claims_refuted": refutations,
                "unjoinable_refutations": driver.unjoinable_refutations(refutations),
                "decision_inherited_claims": [
                    {
                        "artifact": "art_1",
                        "decision_task": "corr-run_01bb55b8-00-governance.correction_decision",
                        "inherited": False,
                        "refuted_verbatim": ["backend/__squadops_injected_fault__.py"],
                    }
                ],
                "analyzer_claims_dropped": [],
            }
        }
        reached, _ = driver._a1_reading(rec)
        assert reached is True, "A1 must read YES once the line actually reaches the reader"

        # The assertion that matters for #1631 is the one above the fixture: without the
        # allow-list key, `kept` is empty and this test fails at `assert kept`.


class TestTheWindowRunsAsPairs:
    """The comparison window as the pairs it is analysed as (plan §4.3, §8 decisions 5–7).

    Each test names the launch-time bug it would catch. The runner is the driver's own
    execution logic for the window, so a defect here is a void window, not a wrong reading.
    The review of the window's registration (#1645) added the rule the first four pin: no arm
    is observed until the exact registered pair and its frozen parameters have passed the gate.
    """

    @pytest.fixture(autouse=True)
    def _records_under_tmp(self, driver, tmp_path, monkeypatch):
        # Records resolve under the main checkout (1.8.2 item 8); this class's go under tmp_path.
        monkeypatch.setattr(driver, "main_checkout", lambda: tmp_path)

    def _cfg(self, driver, tmp_path, name, arm, *, pairs=2, attempts=3, **overrides):
        import yaml

        base = {
            "name": name,
            "project": "group_run",
            "squad_profile": "full-38",
            "request_profile": "validated-fullstack",
            "gate_name": "g",
            "gate_notes": "g",
            "launch_notes": "pair {roll} of {n}",
            "shakeout_notes": "s",
            "n_rolls": attempts,
            "arm": arm,
            "window_pairs": pairs,
            "window_max_attempts": attempts,
            "records_dir": f"var/verification_sets/records-{name}",
        }
        base.update(overrides)
        p = tmp_path / f"{name}.yaml"
        p.write_text(yaml.safe_dump(base))
        return driver.load_set_config(p)

    def _pair(self, driver, tmp_path, monkeypatch, **kw):
        """A registered pair whose gate passes — the squad names the solo's own file, both
        live in the set-config directory (the canonical location), and the pair gate is
        stubbed open."""
        monkeypatch.setattr(driver, "SET_CONFIG_DIR", tmp_path)
        squad = self._cfg(
            driver, tmp_path, "squad-arm", "squad", compare_with="solo-arm.yaml", **kw
        )
        solo = self._cfg(driver, tmp_path, "solo-arm", "solo", **kw)
        monkeypatch.setattr(driver, "pair_comparison_problems", lambda a, b: [])
        return squad, solo

    @staticmethod
    def _rec(verdict="accepted", passed=True, **extra):
        rec = {"verdict": verdict, "boot_audit": {"ran": True, "passed": passed}}
        rec.update(extra)
        return rec

    @staticmethod
    def _landed(arm, k, functional=True):
        return {
            "arm": arm,
            "launched": True,
            "exit": 0,
            "cycle_id": f"cyc_{k}{arm}",
            "verdict": "accepted" if functional else "rejected",
            "functional": functional,
            "wall_clock_seconds": 60,
            "completion_tokens": 10,
            "void": None,
        }

    def test_the_order_alternates_by_pair(self, driver):
        """Bug this catches: six of one arm and then six of the other — a serial order that
        carries model warming and thermal state into the comparison as an arm effect."""
        assert [driver.pair_order(k) for k in (1, 2, 3, 4)] == [
            ("squad", "solo"),
            ("solo", "squad"),
            ("squad", "solo"),
            ("solo", "squad"),
        ]

    @pytest.mark.parametrize(
        ("squad", "solo", "outcome"),
        [
            (("accepted", True), ("accepted", False), "squad"),
            (("rejected", True), ("accepted", True), "solo"),
            (("accepted", True), ("accepted", True), "tie"),
            (("rejected", False), ("accepted", False), "tie"),
        ],
    )
    def test_the_outcome_is_binary_on_accepted_functional(self, driver, squad, solo, outcome):
        """Bug this catches: a verdict read without its boot audit (an accepted roll whose
        app does not boot counts as a win), or a tie read only when both are functional."""
        s = driver.roll_functional(self._rec(verdict=squad[0], passed=squad[1]))
        h = driver.roll_functional(self._rec(verdict=solo[0], passed=solo[1]))
        assert driver.pair_outcome(s, h) == outcome

    def test_the_tally_reads_the_criterion_over_valid_pairs_only(self, driver):
        """Bug this catches: a void pair counted as a tie, or the criterion read over a short
        window — plan §4.3 closes an incomplete window rather than reading five of six."""
        pairs = [
            {"k": 1, "outcome": "squad", "void": None},
            {"k": 2, "outcome": None, "void": "solo: preflight refused the launch"},
            {"k": 3, "outcome": "squad", "void": None},
            {"k": 4, "outcome": "tie", "void": None},
            {"k": 5, "outcome": "squad", "void": None},
            {"k": 6, "outcome": "solo", "void": None},
            {"k": 7, "outcome": "squad", "void": None},
        ]
        tally = driver.window_tally(pairs, required=6, max_attempts=8)
        assert (tally["squad_wins"], tally["solo_wins"], tally["ties"]) == (4, 1, 1)
        assert tally["void_pairs"] == 1 and tally["valid_pairs"] == 6
        assert tally["complete"] is True and tally["criterion"] == "squad"

        short = driver.window_tally(pairs[:6], required=6, max_attempts=8)
        assert short["complete"] is False
        assert short["criterion"].startswith("not read")

    def test_the_gate_runs_on_the_exact_pair_before_the_first_roll(
        self, driver, tmp_path, monkeypatch
    ):
        """Review objection 1 on #1645. Bug this catches: pair 1's squad roll observed before
        the arms were compared — the per-launch preflight reaches the gate only through the
        config that names the other, which is the SECOND arm to launch when the squad names
        the solo. A drifted substrate must refuse the window with nothing observed."""
        squad = self._cfg(driver, tmp_path, "squad-arm", "squad", compare_with="solo-arm.yaml")
        solo = self._cfg(driver, tmp_path, "solo-arm", "solo")
        monkeypatch.setattr(driver, "SET_CONFIG_DIR", tmp_path)
        gated: list[tuple[str, str]] = []
        monkeypatch.setattr(
            driver,
            "pair_comparison_problems",
            lambda a, b: gated.append((a.name, b.name)) or ["§4.4: drift"],
        )
        monkeypatch.setattr(
            driver, "_window_roll", lambda *a, **k: pytest.fail("a roll launched before the gate")
        )
        assert driver.cmd_window(squad, solo, dry_run=False, resume=False) == 2
        assert gated == [("squad-arm", "solo-arm")], "the gate runs on the two supplied objects"

    def test_a_void_removes_the_pair_and_the_mate_is_not_launched(
        self, driver, tmp_path, monkeypatch
    ):
        """Wiring, entered at ``cmd_window`` — the call the operator makes. Bug this catches:
        a void pair's mate launched anyway (an hour spent on a roll that cannot count), a void
        counted as an outcome, or the replacement pair not taken from the next sequential
        number."""
        squad, solo = self._pair(driver, tmp_path, monkeypatch)
        calls: list[tuple[int, str]] = []
        script = {
            (1, "squad"): True,
            (1, "solo"): False,
            (2, "solo"): None,  # voids before launch
            (3, "squad"): False,
            (3, "solo"): True,
        }

        def fake_roll(cfg, arm, k, required):
            calls.append((k, arm))
            functional = script[(k, arm)]
            if functional is None:
                return {"arm": arm, "launched": False, "void": "preflight refused the launch"}
            return self._landed(arm, k, functional)

        monkeypatch.setattr(driver, "_window_roll", fake_roll)
        rc = driver.cmd_window(squad, solo, dry_run=False, resume=False)

        assert calls == [(1, "squad"), (1, "solo"), (2, "solo"), (3, "squad"), (3, "solo")]
        assert rc == 0
        state = json.loads((squad.records_path / driver.WINDOW_STATE).read_text())
        assert [p["outcome"] for p in state["pairs"]] == ["squad", None, "solo"]
        assert state["pairs"][1]["void"].startswith("solo: preflight refused")
        assert "squad" not in state["pairs"][1]["rolls"], "the void pair's mate was launched"
        assert state["tally"]["squad_wins"] == 1 and state["tally"]["solo_wins"] == 1
        md = next(squad.records_path.glob("window-*.md")).read_text()
        assert "Squad wins / Solo wins / ties: 1 / 1 / 0" in md
        assert "not launched" in md

    def test_a_window_short_of_its_pairs_closes_incomplete(self, driver, tmp_path, monkeypatch):
        """Bug this catches: the attempt budget ignored (a ninth pair launched), or a short
        window reported as a result. Exit 6 is the operator's signal, not 0."""
        squad, solo = self._pair(driver, tmp_path, monkeypatch)
        calls: list[tuple[int, str]] = []

        def always_void(cfg, arm, k, required):
            calls.append((k, arm))
            return {"arm": arm, "launched": False, "void": "the seeded tree did not match"}

        monkeypatch.setattr(driver, "_window_roll", always_void)
        rc = driver.cmd_window(squad, solo, dry_run=False, resume=False)
        assert rc == 6
        assert calls == [(1, "squad"), (2, "solo"), (3, "squad")]
        md = next(squad.records_path.glob("window-*.md")).read_text()
        assert "INCOMPLETE" in md

    def test_the_pair_is_the_two_supplied_configs_and_nothing_else(
        self, driver, tmp_path, monkeypatch
    ):
        """Review objection 2 on #1645. Bug this catches: ``compare_with`` naming a file that
        exists but is not the supplied counterpart — the per-launch gate comparing Solo
        against config C while the runner pairs it with config A."""
        monkeypatch.setattr(driver, "SET_CONFIG_DIR", tmp_path)
        squad = self._cfg(driver, tmp_path, "squad-arm", "squad")
        solo = self._cfg(driver, tmp_path, "solo-arm", "solo")
        assert any(
            "neither config names the other" in p for p in driver.window_problems(squad, solo)
        )

        self._cfg(driver, tmp_path, "other-squad", "squad")  # exists on disk
        wrong = self._cfg(driver, tmp_path, "solo-arm", "solo", compare_with="other-squad.yaml")
        problems = driver.window_problems(squad, wrong)
        assert any("not the supplied counterpart" in p for p in problems)

        right = self._cfg(driver, tmp_path, "solo-arm", "solo", compare_with="squad-arm.yaml")
        assert driver.window_problems(squad, right) == []
        reciprocal = self._cfg(driver, tmp_path, "squad-arm", "squad", compare_with="solo-arm.yaml")
        assert driver.window_problems(reciprocal, right) == []

        wrong_arm = self._cfg(driver, tmp_path, "other", "", compare_with="solo-arm.yaml")
        assert any("expected 'squad'" in p for p in driver.window_problems(wrong_arm, solo))

    def test_a_same_name_file_elsewhere_is_not_the_registered_arm(
        self, driver, tmp_path, monkeypatch
    ):
        """The remaining half of objection 2, reproduced by the reviewer at 69877044: a
        supplied config from another directory with the canonical basename was admitted by
        the basename check while the gate reloaded the canonical file — the arm that would
        run was not the arm the gate admitted. Two rules close it: the supplied path must be
        the registered one, and the pre-loop gate consumes the supplied OBJECTS, so changing
        any evaluated field of either changes what it sees."""
        monkeypatch.setattr(driver, "SET_CONFIG_DIR", tmp_path)
        squad = self._cfg(driver, tmp_path, "squad-arm", "squad", compare_with="solo-arm.yaml")
        solo = self._cfg(driver, tmp_path, "solo-arm", "solo")
        elsewhere = tmp_path / "elsewhere"
        elsewhere.mkdir()
        impostor = self._cfg(
            driver,
            elsewhere,
            "squad-arm",
            "squad",
            compare_with="solo-arm.yaml",
            request_profile="DIFFERENT-SUPPLIED-CONFIG",
        )
        assert impostor.source == squad.source and impostor.source_path != squad.source_path
        problems = driver.window_problems(impostor, solo)
        assert any("not the registered set config" in p for p in problems)

        # And the gate itself sees the supplied objects: an evaluated field changed on the
        # supplied config reaches the substrate comparison, not a canonical reload.
        seen: list[tuple[str, str]] = []
        monkeypatch.setattr(
            driver,
            "arm_substrate_problems",
            lambda a, b: seen.append((a.request_profile, b.request_profile)) or [],
        )
        monkeypatch.setattr(driver, "run_state_isolation_problems", lambda cfg: [])
        monkeypatch.setattr(driver, "image_id", lambda service: "up")
        assert driver.pair_comparison_problems(impostor, solo) == []
        assert seen == [("DIFFERENT-SUPPLIED-CONFIG", "validated-fullstack")]

    def test_the_sample_and_budget_are_registered_data_that_the_arms_share(
        self, driver, tmp_path, monkeypatch
    ):
        """Review objection 3 on #1645. Bug this catches: N, the threshold or the attempt
        budget changed at launch or on resume — a flag, or a resume against a state recorded
        under a different registration."""
        squad = self._cfg(driver, tmp_path, "squad-arm", "squad", compare_with="solo-arm.yaml")
        unequal = self._cfg(driver, tmp_path, "solo-arm", "solo", pairs=6, attempts=8)
        assert any(
            "register different windows" in p for p in driver.window_problems(squad, unequal)
        )
        short = self._cfg(driver, tmp_path, "solo-arm", "solo", pairs=4, attempts=3)
        squad4 = self._cfg(
            driver,
            tmp_path,
            "squad-arm",
            "squad",
            compare_with="solo-arm.yaml",
            pairs=4,
            attempts=3,
        )
        assert any(
            "the budget at least the sample" in p for p in driver.window_problems(squad4, short)
        )

        # A resume must match the recorded registration exactly.
        squad, solo = self._pair(driver, tmp_path, monkeypatch, pairs=2, attempts=3)
        driver._save_window_state(
            squad,
            {
                "name": "w",
                "squad_set": "squad-arm",
                "solo_set": "solo-arm",
                "started_at": "2026-09-22T00:00:00Z",
                "required_pairs": 6,
                "max_attempts": 8,
                "pairs": [],
            },
        )
        monkeypatch.setattr(driver, "_window_roll", lambda *a, **k: pytest.fail("launched"))
        with pytest.raises(SystemExit, match="resume refused"):
            driver.cmd_window(squad, solo, dry_run=False, resume=True)

        # And the CLI offers no way to change them.
        with pytest.raises(SystemExit):
            driver.main(["window", "--squad-set", "a.yaml", "--solo-set", "b.yaml", "--pairs", "3"])

    def test_resume_finishes_the_pair_whose_mate_is_owed(self, driver, tmp_path, monkeypatch):
        """Bug this catches: a window resumed after a crash re-running a landed roll (a second
        squad cycle in pair 1, so the pair is no longer one matched trial)."""
        squad, solo = self._pair(driver, tmp_path, monkeypatch, pairs=1, attempts=1)
        driver._save_window_state(
            squad,
            {
                "name": "w",
                "squad_set": "squad-arm",
                "solo_set": "solo-arm",
                "started_at": "2026-09-22T00:00:00Z",
                "required_pairs": 1,
                "max_attempts": 1,
                "pairs": [
                    {
                        "k": 1,
                        "order": ["squad", "solo"],
                        "rolls": {"squad": self._landed("squad", 1)},
                        "outcome": None,
                        "void": None,
                    }
                ],
            },
        )
        calls: list[tuple[int, str]] = []

        def fake_roll(cfg, arm, k, required):
            calls.append((k, arm))
            return self._landed(arm, k, functional=False)

        monkeypatch.setattr(driver, "_window_roll", fake_roll)
        rc = driver.cmd_window(squad, solo, dry_run=False, resume=True)
        assert calls == [(1, "solo")]
        assert rc == 0
        state = json.loads((squad.records_path / driver.WINDOW_STATE).read_text())
        assert state["pairs"][0]["outcome"] == "squad"

    def test_a_pin_mismatch_voids_and_a_red_framing_does_not(self, driver, tmp_path, monkeypatch):
        """Wiring from the roll to the void rule, entered at ``_window_roll``. Bug this
        catches: an outcome (a roll that never built anything) treated as a void, which would
        let an arm's failures be replaced instead of counted; or a pinned mismatch counted."""
        solo = self._cfg(driver, tmp_path, "solo-arm", "solo")
        monkeypatch.setattr(driver, "deploy_identity", lambda cfg: {})
        monkeypatch.setattr(driver, "run_state_isolation_problems", lambda cfg: [])
        monkeypatch.setattr(driver, "cmd_preflight", lambda cfg, counting, identity: 0)
        monkeypatch.setattr(driver, "stack_for", lambda cfg: "fullstack_fastapi_react")
        monkeypatch.setattr(driver, "sh", lambda *a, **k: "abcd1234")

        def run_cycle(cfg, stack, notes, *, title, stem, assert_hash, identity):
            rec = self._rec(verdict="rejected", passed=False, cycle_id="cyc_x", loop_texture={})
            driver._write_record(cfg, stem, rec, "md")
            return run_cycle.rc

        monkeypatch.setattr(driver, "_run_cycle", run_cycle)

        run_cycle.rc = 5
        roll = driver._window_roll(solo, "solo", 1, 6)
        assert roll["launched"] is True and roll["void"] is None
        assert roll["functional"] is False and roll["cycle_id"] == "cyc_x"

        run_cycle.rc = 3
        roll = driver._window_roll(solo, "solo", 2, 6)
        assert roll["void"] and "config hash or squad snapshot" in roll["void"]

        monkeypatch.setattr(driver, "cmd_preflight", lambda cfg, counting, identity: 2)
        roll = driver._window_roll(solo, "solo", 3, 6)
        assert roll["launched"] is False and "preflight refused" in roll["void"]

    def test_the_cli_dispatches_window(self, driver, tmp_path, monkeypatch):
        """Bug this catches: the subcommand registered but never dispatched — ``main`` falling
        through to ``cmd_roll`` with no ``--roll``."""
        squad = self._cfg(driver, tmp_path, "squad-arm", "squad", compare_with="solo-arm.yaml")
        self._cfg(driver, tmp_path, "solo-arm", "solo")
        seen = {}

        def fake_window(s, h, *, dry_run, resume):
            seen.update(
                dry_run=dry_run,
                arms=(s.arm, h.arm),
                registered=(s.window_pairs, s.window_max_attempts),
            )
            return 0

        monkeypatch.setattr(driver, "cmd_window", fake_window)
        rc = driver.main(
            [
                "window",
                "--squad-set",
                str(tmp_path / "squad-arm.yaml"),
                "--solo-set",
                str(tmp_path / "solo-arm.yaml"),
                "--dry-run",
            ]
        )
        assert rc == 0
        assert seen == {"dry_run": True, "arms": ("squad", "solo"), "registered": (2, 3)}
        assert squad.arm == "squad"

    def test_the_squad_window_config_probes_the_identity_on_every_squad_container(self, driver):
        """Review objection 4 on #1645. Bug this catches: I1 claiming six live hash checks
        while the config probes two — four process identities asserted by nothing."""
        cfg = driver.load_set_config(_SETS / "1-8-1-window-squad.yaml")
        probed = {c.service for c in cfg.loaded_checks if "10m" in c.source}
        assert set(driver.AGENT_SERVICES) <= probed, sorted(set(driver.AGENT_SERVICES) - probed)
        assert cfg.window_pairs == 6 and cfg.window_max_attempts == 8
        solo = driver.load_set_config(_SETS / "1-8-1-window-solo.yaml")
        assert driver.window_problems(cfg, solo) == []


class TestASetThatNamesTheSoloServiceIsReadAndRequiredUp:
    """The 1.8.1 window's solo arm runs on one container the squad deploy does not have (SIP-0108
    §10i). A set is asked about `han` only when it names it — by pinning its image or probing
    it — and then its identity is read and its container required up for the comparison.
    """

    def _cfg(self, driver, tmp_path, name, **extra):
        import yaml

        base = {
            "name": name,
            "project": "group_run",
            "squad_profile": "full-38",
            "request_profile": "validated-fullstack",
            "gate_name": "g",
            "gate_notes": "g",
            "launch_notes": "r {roll}/{n}",
            "shakeout_notes": "s",
            "n_rolls": 8,
        }
        base.update(extra)
        p = tmp_path / f"{name}.yaml"
        p.write_text(yaml.safe_dump(base))
        return driver.load_set_config(p)

    def test_the_identity_reads_han_only_for_a_set_that_names_it(
        self, driver, tmp_path, monkeypatch
    ):
        """Wiring at ``deploy_identity``. Bug this catches: every set on every deploy asking
        about a container that does not exist (an empty id recorded as the deploy's), or the
        solo arm's record carrying no id for the one container it runs on."""
        monkeypatch.setattr(driver, "image_id", lambda service: f"id-{service}")
        monkeypatch.setattr(driver, "sh", lambda *a, **k: "abcd1234")
        squad = self._cfg(driver, tmp_path, "squad-arm", arm="squad")
        solo = self._cfg(
            driver,
            tmp_path,
            "solo-arm",
            arm="solo",
            loaded_checks={"han": "print('x')"},
        )
        monkeypatch.setattr(
            driver.subprocess,
            "run",
            lambda *a, **k: type("P", (), {"returncode": 0, "stdout": "x", "stderr": ""})(),
        )
        assert "han" not in driver.deploy_identity(squad)
        assert driver.deploy_identity(solo)["han"] == "id-han"
        assert driver.named_services(solo) == (*driver.DEPLOY_SERVICES, "han")

    def test_the_comparison_requires_han_up_when_the_solo_arm_names_it(
        self, driver, tmp_path, monkeypatch
    ):
        """Bug this catches: the topology check counting seven containers on a window that
        runs eight — Han down would read as "all up" and the pair would launch against a
        different memory envelope than the one registered (plan §4.3)."""
        self._cfg(driver, tmp_path, "squad-arm", arm="squad")  # the counterpart on disk
        monkeypatch.setattr(driver, "SET_CONFIG_DIR", tmp_path)
        solo = self._cfg(
            driver,
            tmp_path,
            "solo-arm",
            arm="solo",
            compare_with="squad-arm.yaml",
            loaded_checks={"han": "print('x')"},
        )
        monkeypatch.setattr(driver, "arm_substrate_problems", lambda a, b: [])
        monkeypatch.setattr(driver, "psql", lambda *a, **k: "0")
        monkeypatch.setattr(driver, "runtime_api_started_at", lambda: None)
        monkeypatch.setattr(driver, "image_id", lambda service: "" if service == "han" else "up")
        problems = driver.comparison_problems(solo)
        assert any("runtime topology" in p and "han" in p for p in problems)
        monkeypatch.setattr(driver, "image_id", lambda service: "up")
        assert not [p for p in driver.comparison_problems(solo) if "runtime topology" in p]


class TestRecordsHaveOneHome:
    """1.8.2 plan §3.2 item 8. A driver launched from a worktree wrote its records into that
    worktree's gitignored ``var/`` and read the deploy's artifacts from a ``data/`` that was not
    there; the 2026-09-24 cleanup found the only copies of the 1.7.4 and 1.7.5 records inside two
    driver worktrees. The main checkout is the one home, whichever checkout runs the driver."""

    @staticmethod
    def _git(*args, cwd):
        import subprocess

        subprocess.run(
            ["git", "-c", "user.email=t@t", "-c", "user.name=t", *args],
            cwd=cwd,
            check=True,
            capture_output=True,
        )

    def _worktree(self, tmp_path):
        """A real repository and a worktree of it — the shape the driver ran from."""
        main = tmp_path / "main"
        main.mkdir()
        self._git("init", "-q", cwd=main)
        self._git("commit", "-q", "--allow-empty", "-m", "init", cwd=main)
        self._git("worktree", "add", "-q", str(tmp_path / "wt"), cwd=main)
        return main.resolve(), (tmp_path / "wt").resolve()

    @staticmethod
    def _config(driver, tmp_path, **extra):
        base = {
            "name": "set-x",
            "project": "p",
            "squad_profile": "full-38",
            "request_profile": "validated-fullstack",
            "gate_name": "g",
            "gate_notes": "g",
            "launch_notes": "r {roll}/{n}",
            "shakeout_notes": "s",
            "n_rolls": 1,
            **extra,
        }
        p = tmp_path / "set-x.yaml"
        p.write_text(yaml.safe_dump(base))
        return driver.load_set_config(p)

    @pytest.mark.parametrize(
        ("records_dir", "lands_in"),
        [
            (None, "var/verification_sets/set-x"),
            (
                "var/verification_sets/1-8-2-diagnostics/x",
                "var/verification_sets/1-8-2-diagnostics/x",
            ),
        ],
    )
    def test_a_worktree_launch_writes_its_record_into_the_main_checkout(
        self, driver, tmp_path, monkeypatch, records_dir, lands_in
    ):
        """Wiring, entered at ``_run_cycle``, the call that drives a cycle and writes its record,
        with the real ``_write_record`` and the real git lookup. Bug this catches: records
        resolved against the checkout the script sits in (the 1.7.4/1.7.5 strand) or, for a
        config's relative ``records_dir``, against the process's working directory."""
        main, wt = self._worktree(tmp_path)
        cfg = self._config(
            driver, tmp_path, **({"records_dir": records_dir} if records_dir else {})
        )
        monkeypatch.setattr(driver, "REPO", wt)
        monkeypatch.chdir(wt)
        monkeypatch.setattr(driver, "log_since", lambda *_a, **_k: "t0")
        monkeypatch.setattr(driver, "launch", lambda *a, **k: ("cyc_1", "run_1", "hash"))
        monkeypatch.setattr(driver, "drive", lambda *a, **k: None)
        monkeypatch.setattr(
            driver,
            "collect",
            lambda *a, **k: {"impl_run_id": "run_1", "squad_profile_snapshot_ref": "s"},
        )
        monkeypatch.setattr(driver, "completed_framing_run", lambda *a, **k: None)
        for name in ("static_checks", "ledger_checks", "loop_texture", "typed_checks_by_check"):
            monkeypatch.setattr(driver, name, lambda *a, **k: {})
        monkeypatch.setattr(driver, "loaded_check_evidence", lambda *a, **k: {})
        monkeypatch.setattr(driver, "boot_audit", lambda *a, **k: {"ran": False})
        monkeypatch.setattr(driver, "pinned_instruction_set", lambda *a, **k: [])
        monkeypatch.setattr(driver, "snapshot_rebindings", lambda *a, **k: [])
        monkeypatch.setattr(driver, "operator_leases", lambda *a, **k: [])
        monkeypatch.setattr(driver, "instruction_interventions", lambda *a, **k: [])
        monkeypatch.setattr(driver, "cycle_log_until", lambda *a, **k: "t1")
        monkeypatch.setattr(driver, "render", lambda *a, **k: "md")

        driver._run_cycle(
            cfg, "nextjs_ts", "notes", title="t", stem="shakeout", assert_hash=False, identity={}
        )

        written = sorted((main / lands_in).glob("shakeout-*.json"))
        assert len(written) == 1
        assert json.loads(written[0].read_text())["launched_from"] == str(wt)
        assert not (wt / "var").exists()

    def test_a_worktree_reads_the_deploys_artifacts_from_the_main_checkout(
        self, driver, tmp_path, monkeypatch
    ):
        """Bug this catches: artifact reads resolved in the worktree, which has no ``data/``, so
        every read came back None and the record's texture read as absent rather than failing."""
        main, wt = self._worktree(tmp_path)
        art = main / "data" / "artifacts" / "p" / "cyc_1" / "run_1" / "art_1"
        art.mkdir(parents=True)
        (art / "body").write_text("the report")
        (art / "metadata.json").write_text(
            json.dumps(
                {"filename": "test_report.md", "vault_uri": str((art / "body").relative_to(main))}
            )
        )
        monkeypatch.setattr(driver, "REPO", wt)
        cfg = self._config(driver, tmp_path)

        assert driver.artifact_text(cfg, "cyc_1", "run_1", "test_report.md") == "the report"

    @pytest.mark.parametrize(
        "records_dir",
        [
            "/tmp/records",
            "var/verification_sets/../../elsewhere",
            "data/verification_sets/x",
            "var/verification_sets",
        ],
    )
    def test_a_records_dir_outside_the_home_is_refused_at_load(self, driver, tmp_path, records_dir):
        """Bug this catches: a config that writes records somewhere the hygiene sweep and the
        Release attachment never look. Refused at load, before any cycle launches."""
        with pytest.raises(SystemExit, match="not under var/verification_sets/"):
            self._config(driver, tmp_path, records_dir=records_dir)

    def test_outside_a_git_checkout_nothing_is_written(self, driver, tmp_path):
        """Bug this catches: a failed lookup falling back to the running checkout, which is
        the strand this item removes."""
        with pytest.raises(SystemExit, match="cannot find the main checkout"):
            driver._main_checkout_of(tmp_path)

    def test_the_rendered_deploy_names_the_checkout(self, driver):
        """Bug this catches: the checkout stored but never shown, so a worktree launch reads
        exactly like a main-checkout one on the page a reviewer reads."""
        cfg = driver.SetConfig(
            name="s",
            project="p",
            squad_profile="x",
            request_profile="y",
            gate_name="g",
            gate_notes="g",
            launch_notes="l",
            shakeout_notes="s",
            n_rolls=1,
        )
        rec = {"deploy": {"head": "abc123", "max": "img"}, "launched_from": "/wt/driver"}
        old = {"deploy": {"head": "abc123", "max": "img"}}

        assert "- driver HEAD `abc123`, checkout `/wt/driver`" in driver._render_deploy(cfg, rec)
        assert "- driver HEAD `abc123`, checkout not recorded" in driver._render_deploy(cfg, old)


class TestTheChainRunsUnattended:
    """1.8.2 plan §3.2 item 14: K cycles back to back with no person between them, each
    registered fault placed on its own cycle, and a quiet box, proven by more than run state,
    before every launch. The ``unattended-chain`` diagnostic reads the line's claim off this
    runner, so a defect here is a claim read from a chain that never ran as registered."""

    _CHAIN = {
        "cycles": 4,
        "quiet_timeout_seconds": 2400,
        "faults": [
            {"cycle": 2, "kind": "cancel", "task_type": "development.develop"},
            {"cycle": 3, "kind": "crash", "task_type": "development.develop", "service": "neo"},
            {"cycle": 4, "kind": "hang", "fault": "handler_hang"},
        ],
    }

    @pytest.fixture(autouse=True)
    def _isolated(self, driver, tmp_path, monkeypatch):
        monkeypatch.setattr(driver, "main_checkout", lambda: tmp_path)

    def _cfg(self, driver, tmp_path, chain=None, **extra):
        base = {
            "name": "1-8-2-unattended-chain",
            "project": "group_run",
            "squad_profile": "full-38",
            "request_profile": "validated-fullstack",
            "gate_name": "g",
            "gate_notes": "g",
            "launch_notes": "chain {roll} of {n}",
            "shakeout_notes": "s",
            "n_rolls": 1,
            "chain": self._CHAIN if chain is None else chain,
            **extra,
        }
        p = tmp_path / "chain.yaml"
        p.write_text(yaml.safe_dump(base))
        return driver.load_set_config(p)

    def _roll_path(self, driver, monkeypatch, *, running=True):
        """Every call below the roll path that reaches the box, stubbed; `sh` records the
        commands the chain issued, `launched` the overrides each cycle was created with."""
        calls: dict = {"sh": [], "launched": [], "polls": {}}

        def launch(cfg, notes):
            calls["launched"].append(dict(cfg.overrides))
            k = len(calls["launched"])
            return f"cyc_{k}", f"run_{k}", "hash"

        def terminal_impl(cycle_id):
            calls["polls"][cycle_id] = calls["polls"].get(cycle_id, 0) + 1
            return "completed" if calls["polls"][cycle_id] > 1 else None

        def psql(query):
            if "status='running' order by run_number" in query:
                return "run_" + query.split("cycle_id='cyc_")[1].split("'")[0]
            return ""

        monkeypatch.setattr(driver, "launch", launch)
        monkeypatch.setattr(driver, "terminal_impl", terminal_impl)
        monkeypatch.setattr(driver, "psql", psql)
        monkeypatch.setattr(driver, "sh", lambda cmd, check=True: calls["sh"].append(cmd) or "")
        monkeypatch.setattr(driver, "login", lambda: None)
        monkeypatch.setattr(driver, "gate_pending", lambda cycle_id: None)
        monkeypatch.setattr(driver, "ended_without_implementation", lambda cycle_id: None)
        monkeypatch.setattr(
            driver,
            "active_activities",
            lambda cycle_id=None: [("neo", "development.develop")] if running and cycle_id else [],
        )
        monkeypatch.setattr(driver, "quiet_box_problems", lambda cfg: [])
        monkeypatch.setattr(driver, "queue_depths", lambda: {})
        monkeypatch.setattr(
            driver,
            "agent_log_window",
            lambda since, until=None, services=(): [
                "neo - emission shape: chars=5045 completion_tokens=4249",
                "neo - LLM throughput: 32.8 t/s",
            ],
        )
        # The reply router's own drop line (src/squadops/execution/reply_router.py), for the cancelled
        # run's task and for another run's, which must not count.
        monkeypatch.setattr(
            driver,
            "docker_logs",
            lambda container, since, until=None: [
                "WARNING squadops.execution.reply_router: reply-router: reply for unknown/late task "
                "task-run_2-m000-development.develop — dropping",
                "WARNING squadops.execution.reply_router: reply-router: reply for unknown/late task "
                "task-run_9-m000-development.develop — dropping",
            ],
        )
        monkeypatch.setattr(driver.time, "sleep", lambda s: None)
        monkeypatch.setattr(driver, "stack_for", lambda cfg: "fullstack_fastapi_react")
        monkeypatch.setattr(driver, "deploy_identity", lambda cfg: {})
        monkeypatch.setattr(driver, "cmd_preflight", lambda cfg, counting, identity: 0)
        monkeypatch.setattr(
            driver,
            "collect",
            lambda cfg, cyc: {
                "cycle_id": cyc,
                "impl_run_id": "run_x",
                "squad_profile_snapshot_ref": "s",
                "verdict": "accepted",
                "cycle_assessment": {"state": "observed"},
            },
        )
        monkeypatch.setattr(driver, "completed_framing_run", lambda *a, **k: None)
        for name in ("static_checks", "ledger_checks", "loop_texture", "typed_checks_by_check"):
            monkeypatch.setattr(driver, name, lambda *a, **k: {})
        monkeypatch.setattr(driver, "loaded_check_evidence", lambda *a, **k: {})
        monkeypatch.setattr(driver, "seam_readouts", lambda *a, **k: {})
        monkeypatch.setattr(driver, "boot_audit", lambda *a, **k: {"ran": False})
        monkeypatch.setattr(driver, "pinned_instruction_set", lambda *a, **k: [])
        monkeypatch.setattr(driver, "snapshot_rebindings", lambda *a, **k: [])
        monkeypatch.setattr(driver, "operator_leases", lambda *a, **k: [])
        monkeypatch.setattr(driver, "instruction_interventions", lambda *a, **k: [])
        monkeypatch.setattr(driver, "cycle_log_until", lambda *a, **k: "t1")
        monkeypatch.setattr(driver, "cycle_run_states", lambda cycle_id: [])
        monkeypatch.setattr(driver, "render", lambda *a, **k: "")
        return calls

    def test_each_fault_lands_on_its_own_cycle(self, driver, tmp_path, monkeypatch):
        """Wiring, entered at ``cmd_chain``, the call the operator makes, down through
        ``_run_cycle`` and ``drive`` to the fault hook. Bug this catches: a hook not wired into
        the poll loop (every fault silently never fires), a fault placed on the wrong cycle or
        on every cycle, the hang's override leaking to cycles that should run clean, or the
        cancel's ghosts never read."""
        cfg = self._cfg(driver, tmp_path)
        calls = self._roll_path(driver, monkeypatch)

        assert driver.cmd_chain(cfg, dry_run=False, resume=False) == 0

        assert calls["sh"] == [
            "SQUADOPS runs cancel group_run cyc_2 run_2".replace("SQUADOPS", driver.SQUADOPS),
            "docker restart -t 0 squadops-neo",
        ]
        assert [o.get("fault_injection") for o in calls["launched"]] == [
            None,
            None,
            None,
            "handler_hang",
        ]
        state = json.loads((cfg.records_path / driver.CHAIN_STATE).read_text())
        by_k = {c["k"]: c for c in state["cycles"]}
        assert sorted(by_k) == [1, 2, 3, 4]
        assert by_k[1]["fault_fired_at"] is None and "ghosts" not in by_k[1]
        assert by_k[2]["fault_detail"] == "run_2"
        assert by_k[2]["ghosts"]["emissions_after_cancel"] == 1
        assert by_k[2]["ghosts"]["late_replies"] == 1
        assert "squadops-neo killed" in by_k[3]["fault_detail"]
        assert all(c["quiet_after"]["quiet"] for c in state["cycles"])
        assert state["resumes"] == 0 and state["stopped"] is None
        md = next(cfg.records_path.glob("chain-*.md")).read_text()
        assert "| 2 | cancel | `cyc_2` | accepted |" in md
        assert "1 emissions, 1 late replies" in md

    def test_a_fault_whose_task_never_runs_is_recorded_as_not_fired(
        self, driver, tmp_path, monkeypatch
    ):
        """Bug this catches: a cancel that never fired read as a chain that survived one."""
        cfg = self._cfg(
            driver,
            tmp_path,
            chain={
                "cycles": 1,
                "quiet_timeout_seconds": 60,
                "faults": [{"cycle": 1, "kind": "cancel", "task_type": "development.develop"}],
            },
        )
        calls = self._roll_path(driver, monkeypatch, running=False)

        driver.cmd_chain(cfg, dry_run=False, resume=False)

        state = json.loads((cfg.records_path / driver.CHAIN_STATE).read_text())
        assert state["cycles"][0]["fault_fired_at"] is None
        assert "ghosts" not in state["cycles"][0]
        assert not any("runs cancel" in c for c in calls["sh"])

    def test_a_busy_box_stops_the_chain_before_any_launch(self, driver, tmp_path, monkeypatch):
        """Bug this catches: launching the next cycle while an agent is still working a
        cancelled cycle's task, which is how #1648's ghost would contaminate the next record."""
        import types

        cfg = self._cfg(driver, tmp_path)
        self._roll_path(driver, monkeypatch)
        monkeypatch.setattr(
            driver,
            "quiet_box_problems",
            lambda cfg: ["neo is mid-task: 1 unacknowledged on neo_comms"],
        )
        monkeypatch.setattr(driver, "launch", lambda *a: pytest.fail("launched into a busy box"))
        clock = iter(range(0, 10_000, 600))
        monkeypatch.setattr(
            driver, "time", types.SimpleNamespace(time=lambda: next(clock), sleep=lambda s: None)
        )

        assert driver.cmd_chain(cfg, dry_run=False, resume=False) == 7

        state = json.loads((cfg.records_path / driver.CHAIN_STATE).read_text())
        assert state["cycles"] == []
        assert "neo is mid-task" in state["stopped"]
        assert state["quiet_at_start"]["waited_seconds"] >= 2400

    @pytest.mark.parametrize(
        ("unfinished", "expected"),
        [
            ("0", []),
            (
                "1",
                [
                    "§4.3 run-state isolation: 1 run(s) ended in the registry whose executor has "
                    "not finished (no loop summary) — a live wait may still act on them (#1699); "
                    "started under the runtime-api's current process (2026-09-28T16:28:01Z)"
                ],
            ),
        ],
        ids=["every ended run finalized", "a cancelled run's executor still waiting"],
    )
    def test_an_ended_run_whose_executor_is_alive_is_not_quiet(
        self, driver, monkeypatch, unfinished, expected
    ):
        """#1699 (deploy A's chain, cycle 2). Bug this catches: the box called quiet 23 s after
        a cancel while the runtime still waited on the cancelled run's reply, and 30 minutes
        later retried and finalized it during the next cycle. Run state said cancelled; the
        missing loop summary is the executor's own "not done yet"."""

        def psql(query: str) -> str:
            return f"{unfinished}|0" if "run_loop_summaries" in query else "0"

        monkeypatch.setattr(driver, "psql", psql)
        monkeypatch.setattr(driver, "runtime_api_started_at", lambda: "2026-09-28T16:28:01Z")

        assert driver.run_state_isolation_problems(None) == expected

    @pytest.mark.parametrize(
        ("boot", "runs", "expected"),
        [
            ("2026-09-28T16:28:01.348280198Z", ["2026-09-28T16:05:52+00:00"], []),
            (
                "2026-09-28T16:28:01.348280198Z",
                ["2026-09-28T16:05:52+00:00", "2026-09-28T16:40:00+00:00"],
                [
                    "§4.3 run-state isolation: 1 run(s) ended in the registry whose executor has "
                    "not finished (no loop summary) — a live wait may still act on them (#1699); "
                    "started under the runtime-api's current process "
                    "(2026-09-28T16:28:01.348280198Z); 1 earlier one(s) excused (#1714)"
                ],
            ),
            (
                None,
                ["2026-09-28T16:05:52+00:00"],
                [
                    "§4.3 run-state isolation: 1 run(s) ended in the registry whose executor has "
                    "not finished (no loop summary) — a live wait may still act on them (#1699); "
                    "the runtime-api's start could not be read, so none is excused (#1714)"
                ],
            ),
        ],
        ids=[
            "halted before the restart: excused",
            "one each side: only the later refuses",
            "start unreadable: fails closed",
        ],
    )
    def test_quiet_excuses_a_run_that_started_before_the_runtime_api_process(
        self, driver, monkeypatch, capsys, boot, runs, expected
    ):
        """#1714 (1.8.2 A′ `dev-lane-fastapi-react` run 2: `run_358dfb8cf945` started 16:05:52Z,
        the Spark halted, the runtime-api restarted 16:28:01Z). Bug this catches: the chain's
        quiet check refusing for a day over a run whose executor died with the process — or,
        the other way, excusing #1699's live wait because it too has no summary. Enters where
        the chain does; the stub registry evaluates the bound the query actually carries."""
        cfg = driver.SetConfig(
            name="s",
            project="p",
            squad_profile="x",
            request_profile="y",
            gate_name="g",
            gate_notes="g",
            launch_notes="l",
            shakeout_notes="s",
            n_rolls=1,
        )

        def psql(query: str) -> str:
            if "run_loop_summaries" not in query:
                return "0"
            bound = re.search(r"r\.started_at >= '([^']+)'::timestamptz", query)
            if bound is None:
                assert "filter (where true)" in query
                return f"{len(runs)}|0"
            # Python's parser takes microseconds, as Postgres does; the query keeps the nanos.
            at = datetime.fromisoformat(re.sub(r"(\.\d{6})\d+", r"\1", bound[1]))
            live = sum(datetime.fromisoformat(s) >= at for s in runs)
            return f"{live}|{len(runs) - live}"

        monkeypatch.setattr(driver, "psql", psql)
        monkeypatch.setattr(driver, "runtime_api_started_at", lambda: boot)
        monkeypatch.setattr(driver, "active_activities", lambda cycle_id=None: [])
        monkeypatch.setattr(
            driver, "queue_depths", lambda: {f"{a}_comms": (0, 0) for a in driver.AGENT_SERVICES}
        )

        assert driver.quiet_box_problems(cfg) == expected
        excused_logged = (
            "#1714: 1 ended run(s) without a loop summary excused" in capsys.readouterr().out
        )
        assert excused_logged is (boot is not None)

    @pytest.mark.parametrize(
        ("inspected", "expected"),
        [
            ("2026-09-29T17:36:46.348280198Z", "2026-09-29T17:36:46.348280198Z"),
            ("0001-01-01T00:00:00Z", None),
            ("", None),
            ("2026-09-29T17:36:46Z' or true --", None),
        ],
        ids=["a real start", "never started", "no such container", "malformed"],
    )
    def test_the_runtime_api_start_is_read_or_refused(
        self, driver, monkeypatch, inspected, expected
    ):
        """#1714. Bug this catches: a zero time (a container that never started) or a malformed
        reading reaching the guard's query as the bound — the first would silently excuse
        nothing, the second would put docker's output into SQL."""
        monkeypatch.setattr(driver, "sh", lambda cmd, check=True: inspected)

        assert driver.runtime_api_started_at() == expected

    def test_the_runtime_api_start_is_none_where_docker_is_not_installed(self, driver, monkeypatch):
        """#3903 (the #3898 review). Bug this catches: ``sh`` runs ``subprocess.run`` on the
        words, so a box without ``docker`` on the path raised ``FileNotFoundError`` out of
        the docstring's ``None when docker cannot say`` — the topology test's proof read it
        as the launch's refusal."""

        def sh_missing(cmd, check=True):
            raise FileNotFoundError("docker")

        monkeypatch.setattr(driver, "sh", sh_missing)

        assert driver.runtime_api_started_at() is None

    def test_quiet_is_read_from_the_agents_queues_not_only_run_state(self, driver, monkeypatch):
        """Bug this catches: a box called quiet from run state and leases alone. A cancel
        closes the run and the activity rows while the agent keeps generating (#1648), and
        only its unacknowledged delivery shows it."""
        cfg = driver.SetConfig(
            name="s",
            project="p",
            squad_profile="x",
            request_profile="y",
            gate_name="g",
            gate_notes="g",
            launch_notes="l",
            shakeout_notes="s",
            n_rolls=1,
        )
        monkeypatch.setattr(driver, "run_state_isolation_problems", lambda cfg: [])
        monkeypatch.setattr(driver, "active_activities", lambda cycle_id=None: [])
        depths = {f"{a}_comms": (0, 0) for a in driver.AGENT_SERVICES}
        depths |= {"neo_comms": (0, 1), "max_comms": (2, 0)}
        del depths["eve_comms"]
        monkeypatch.setattr(driver, "queue_depths", lambda: depths)

        problems = driver.quiet_box_problems(cfg)

        assert problems == [
            "2 task(s) dispatched to max and not yet taken",
            "neo is mid-task: 1 unacknowledged on neo_comms",
            "no queue eve_comms on the broker, so eve's state is unasked",
        ]
        monkeypatch.setattr(driver, "queue_depths", lambda: None)
        assert driver.quiet_box_problems(cfg) == [
            "the broker's queues could not be read, so quiet is not provable"
        ]

    @pytest.mark.parametrize(
        ("chain", "expected"),
        [
            (
                {
                    "cycles": 2,
                    "quiet_timeout_seconds": 60,
                    "faults": [{"cycle": 1, "kind": "pause"}],
                },
                "unknown kind",
            ),
            (
                {
                    "cycles": 2,
                    "quiet_timeout_seconds": 60,
                    "faults": [{"cycle": 3, "kind": "cancel", "task_type": "development.develop"}],
                },
                "the chain runs cycles 1..2",
            ),
            (
                {
                    "cycles": 2,
                    "quiet_timeout_seconds": 60,
                    "faults": [
                        {"cycle": 1, "kind": "cancel", "task_type": "development.develop"},
                        {"cycle": 1, "kind": "hang", "fault": "handler_hang"},
                    ],
                },
                "carries 2 faults",
            ),
            (
                {
                    "cycles": 2,
                    "quiet_timeout_seconds": 60,
                    "faults": [{"cycle": 1, "kind": "cancel", "task_type": "develop"}],
                },
                "could never fire",
            ),
            (
                {
                    "cycles": 2,
                    "quiet_timeout_seconds": 60,
                    "faults": [
                        {
                            "cycle": 1,
                            "kind": "crash",
                            "task_type": "development.develop",
                            "service": "han",
                        }
                    ],
                },
                "is not one of this set's agent containers",
            ),
            (
                {
                    "cycles": 2,
                    "quiet_timeout_seconds": 60,
                    "faults": [{"cycle": 1, "kind": "hang", "fault": "no_such_fault"}],
                },
                "is not in FAULTS",
            ),
            ({"cycles": 2, "quiet_timeout_seconds": 0}, "must be set"),
        ],
    )
    def test_a_chain_that_cannot_run_as_registered_is_refused(
        self, driver, tmp_path, chain, expected
    ):
        """Bug this catches: a registration whose fault can never fire (a typo'd task type, a
        container the set does not run) producing a clean chain that exercised nothing."""
        problems = driver.chain_problems(self._cfg(driver, tmp_path, chain=chain))
        assert any(expected in p for p in problems), problems

    def test_a_hang_on_a_set_that_already_injects_is_refused(self, driver, tmp_path):
        cfg = self._cfg(driver, tmp_path, overrides={"fault_injection": ["qa_suite_absent"]})
        assert any("would not be this cycle's alone" in p for p in driver.chain_problems(cfg))

    def test_a_resume_continues_and_is_counted(self, driver, tmp_path, monkeypatch):
        """Bug this catches: a resumed chain re-running recorded cycles, or reading as having
        needed no person. A resume under a changed registration is refused."""
        cfg = self._cfg(driver, tmp_path)
        calls = self._roll_path(driver, monkeypatch)
        state = driver._chain_state(cfg, resume=False)
        state["cycles"] = [{"k": 1}, {"k": 2}, {"k": 3}]
        driver._save_chain_state(cfg, state)

        assert driver.cmd_chain(cfg, dry_run=False, resume=True) == 0

        saved = json.loads((cfg.records_path / driver.CHAIN_STATE).read_text())
        assert [c["k"] for c in saved["cycles"]] == [1, 2, 3, 4]
        assert len(calls["launched"]) == 1 and saved["resumes"] == 1
        changed = self._cfg(driver, tmp_path, chain={**self._CHAIN, "cycles": 5})
        with pytest.raises(SystemExit, match="resume refused"):
            driver._chain_state(changed, resume=True)


class TestEveryCollectorMarkerSurvivesItsFilter:
    """#1632. #1631 was one marker missing from the runtime filter's allow-list: the reader
    returned empty, the seam read NO on a mechanism that fired, and two budget runs paid for
    it. A static scan of the collectors could not be made sound (the issue records why), so
    the check is behavioural. The emitter's real line goes through the real filter and the
    real collector, and preflight refuses the launch when a marker is dropped."""

    def test_the_live_registry_is_clean(self, driver):
        assert driver.marker_self_check_problems() == []

    def test_a_dropped_marker_refuses_the_launch_by_name(self, driver, monkeypatch, tmp_path):
        """Wiring, entered at ``preflight``, the call every launch makes, with #1631 recreated:
        the refutation marker left out of the runtime filter. Bug this catches: the self-check
        written and never run, or run and not refusing."""
        monkeypatch.setattr(
            driver,
            "_RUNTIME_LINE_KEYS",
            tuple(k for k in driver._RUNTIME_LINE_KEYS if k != "analyzer_claim_refuted"),
        )
        monkeypatch.setattr(driver, "psql", lambda *a, **k: "0")
        monkeypatch.setattr(driver, "sh", lambda *a, **k: "")
        cfg = driver.SetConfig(
            name="s",
            project="p",
            squad_profile="x",
            request_profile="y",
            gate_name="g",
            gate_notes="g",
            launch_notes="l",
            shakeout_notes="s",
            n_rolls=1,
        )

        problems = driver.preflight(cfg, counting=False, identity={})

        assert any(
            "runtime-api filter drops analyzer_claims_refuted's marker line" in p for p in problems
        ), problems

    def test_a_collector_that_stops_reading_its_line_is_named(self, driver, monkeypatch):
        """Bug this catches: the filter keeps the line and the collector no longer matches it
        (an emitter reworded, a collector's literal edited), which reads exactly like a roll
        where the mechanism never fired."""
        real = driver.texture_from_logs

        def reworded(logs):
            out = real(logs)
            out["refunded_rounds"] = []
            return out

        monkeypatch.setattr(driver, "texture_from_logs", reworded)

        assert any(
            "refunded_rounds's runtime-api sample survives the filter and feeds nothing" in p
            for p in driver.marker_self_check_problems()
        )

    def test_one_unread_form_is_named_though_another_form_feeds_the_field(
        self, driver, monkeypatch
    ):
        """#1696, recreating #1695: ``faults_applied`` parsing only the ``chars`` form. Bug this
        catches: the check reading a field's samples together, so the ``chars`` line kept the
        field fed and the unparsed ``rows`` form (a planted row) passed the self-check."""
        real = driver.faults_applied
        monkeypatch.setattr(
            driver, "faults_applied", lambda lines: real([ln for ln in lines if " rows " not in ln])
        )

        problems = driver.marker_self_check_problems()

        assert problems == [
            "#1696: faults_applied's agent sample line adds nothing to the reading — an unread "
            "form or a dead sample: " + repr(driver.AGENT_MARKER_SAMPLES["faults_applied"][1][:140])
        ]

    def test_a_join_needs_every_line_and_a_dead_line_is_named(self, driver, monkeypatch):
        """#1696. Bug this catches, both ways: a per-line check that refuses a join field (one
        dispatch of an id is never a repeat, so each line alone reads nothing), and a sample
        that survives the filter and changes nothing, kept as if it proved a form."""
        dead = (
            "2026-09-23 12:47:34,637 INFO squadops.execution.task_dispatcher: Dispatched task "
            "task-run_3aff38c4-m004-development.develop (development.develop) to neo_comms"
        )
        samples = dict(driver.RUNTIME_MARKER_SAMPLES)
        samples["repeated_round_ids"] = (*samples["repeated_round_ids"], dead)
        monkeypatch.setattr(driver, "RUNTIME_MARKER_SAMPLES", samples)

        assert driver.marker_self_check_problems() == [
            "#1696: repeated_round_ids's runtime-api sample line adds nothing to the reading — "
            f"an unread form or a dead sample: {dead[:140]!r}"
        ]

    @pytest.mark.parametrize(
        ("read", "samples", "aliases", "declared"),
        [
            (
                "texture_from_logs",
                "RUNTIME_MARKER_SAMPLES",
                "RUNTIME_SAMPLE_ALIASES",
                "RUNTIME_FIELDS_NOT_LOGGED_HERE",
            ),
            ("texture_from_agent_lines", "AGENT_MARKER_SAMPLES", "AGENT_SAMPLE_ALIASES", None),
        ],
    )
    def test_every_log_derived_field_has_a_sample(self, driver, read, samples, aliases, declared):
        """Bug this catches: a collector added without a sample, which the self-check then
        cannot see — the gap moved rather than closed. Every field the window yields is
        sampled, fed by another field's sample, or declared as never logged there, with why."""
        fields = set(getattr(driver, read)([]))
        covered = (
            set(getattr(driver, samples))
            | set(getattr(driver, aliases))
            | set(getattr(driver, declared) if declared else ())
        )
        assert fields - covered == set()
        assert covered - fields == set()

    @pytest.mark.parametrize(
        ("keys", "samples"),
        [
            ("_RUNTIME_LINE_KEYS", "RUNTIME_MARKER_SAMPLES"),
            ("_AGENT_LINE_KEYS", "AGENT_MARKER_SAMPLES"),
        ],
    )
    def test_every_filter_key_is_exercised_by_a_sample(self, driver, keys, samples):
        """Bug this catches: a filter key no collector reads (a dead key keeps log noise and
        hides that its reader went away), or a key whose reader has no sample."""
        lines = [line for group in getattr(driver, samples).values() for line in group]
        assert [k for k in getattr(driver, keys) if not any(k in line for line in lines)] == []


#: From this line on, a counting set whose pin equals an earlier line's must say why (1.8.2 plan
#: §3.2 item 5). Earlier lines carried pins without one, and are history.
_PIN_STALENESS_SINCE = (1, 8, 2)


def _line_version(line: str) -> tuple[int, int, int]:
    major, minor, patch = line.split("-")[:3]
    return int(major), int(minor), int(patch)


def carried_pin_problems(configs: dict[str, object]) -> list[str]:
    """``configs``: set-config file name → its loaded SetConfig, every counting set of every
    line. A pin a line from ``_PIN_STALENESS_SINCE`` on shares with an EARLIER line, carried
    with no ``pins_unmoved_because``, is named with the line it matches."""
    problems: list[str] = []
    for name, cfg in sorted(configs.items()):
        version = _line_version(name)
        if version < _PIN_STALENESS_SINCE or cfg.pins_unmoved_because:
            continue
        for pin in ("expected_config_hash_prefix", "expected_squad_snapshot_prefix"):
            mine = getattr(cfg, pin)
            earlier = sorted(
                other
                for other, ocfg in configs.items()
                if _line_version(other) < version
                and mine
                and getattr(ocfg, pin)
                and (getattr(ocfg, pin).startswith(mine) or mine.startswith(getattr(ocfg, pin)))
            )
            if earlier:
                problems.append(
                    f"{name}: {pin} {mine} is {earlier[-1]}'s — re-read it from this line's "
                    "deploy, and if it truly did not move say why in pins_unmoved_because "
                    "(1.8.1 rev 5: a carried hash refused the first counted roll)"
                )
    return problems


class TestAPinCarriedFromAnEarlierLineSaysWhy:
    """1.8.2 plan §3.2 item 5. 1.8.1's counted configs were built from 1.8.0's: the deploy
    commit, the image ids and the snapshot were updated and the config hash was not. #1614 had
    moved the resolved config, so the first counted roll launched and was refused (rev 5). A
    pin that legitimately did not move is fine; one nobody re-read is not, and the two look
    identical in the file unless the registration says which it is."""

    def test_the_committed_counting_sets(self, driver):
        configs = {name: driver.load_set_config(_SETS / name) for name, _, _ in _COUNTING_SET_FILES}
        assert carried_pin_problems(configs) == []

    def _cfg(self, driver, tmp_path, name, hash_prefix, snapshot, **extra):
        base = {
            "name": name,
            "project": "group_run",
            "squad_profile": "full-38",
            "request_profile": "validated-fullstack",
            "gate_name": "g",
            "gate_notes": "g",
            "launch_notes": "l",
            "shakeout_notes": "s",
            "n_rolls": 4,
            "expected_config_hash_prefix": hash_prefix,
            "expected_squad_snapshot_prefix": snapshot,
            **extra,
        }
        p = tmp_path / f"{name}.yaml"
        p.write_text(yaml.safe_dump(base))
        return driver.load_set_config(p)

    def test_the_rev_5_shape_is_named_and_an_explained_pin_passes(self, driver, tmp_path):
        """Bug this catches: 1.8.1 rev 5 one line later, the hash copied from the previous
        line. The snapshot that truly did not move passes once the config says why."""
        prior = self._cfg(
            driver, tmp_path, "1-8-1-fastapi-react", "58eed2c52e1f", "2d8d4feb3519a7ec"
        )
        carried = self._cfg(driver, tmp_path, "1-8-2-fastapi-react", "58eed2c52e1f", "9999aaaa")
        explained = self._cfg(
            driver,
            tmp_path,
            "1-8-2-nextjs",
            "0123456789ab",
            "2d8d4feb3519a7ec",
            pins_unmoved_because="full-38 unchanged since 1.8.1; read from deploy A's CLI",
        )
        configs = {
            "1-8-1-fastapi-react.yaml": prior,
            "1-8-2-fastapi-react.yaml": carried,
            "1-8-2-nextjs.yaml": explained,
        }

        problems = carried_pin_problems(configs)

        assert problems == [
            "1-8-2-fastapi-react.yaml: expected_config_hash_prefix 58eed2c52e1f is "
            "1-8-1-fastapi-react.yaml's — re-read it from this line's deploy, and if it truly "
            "did not move say why in pins_unmoved_because (1.8.1 rev 5: a carried hash refused "
            "the first counted roll)"
        ]

    def test_a_line_before_the_rule_and_its_own_arms_are_not_compared(self, driver, tmp_path):
        """A line's arms share pins by design (the window's squad arm is the React set's
        config), and lines before 1.8.2 are history."""
        configs = {
            "1-8-0-fastapi-react.yaml": self._cfg(driver, tmp_path, "a", "3921c5a62106", "5757"),
            "1-8-1-fastapi-react.yaml": self._cfg(driver, tmp_path, "b", "3921c5a62106", "5757"),
            "1-8-2-fastapi-react.yaml": self._cfg(driver, tmp_path, "c", "aaaa11112222", "bbbb"),
            "1-8-2-window-squad.yaml": self._cfg(driver, tmp_path, "d", "aaaa11112222", "bbbb"),
        }
        assert carried_pin_problems(configs) == []


class TestTheRetestReadout:
    """1.8.2 plan §3.2 item 1: for every patch retest, which tests failed after the patch,
    whether each failure's frame lies inside the region the repair edited, and whether a test
    that passed before the patch fails after it. Item 6 (the qa-lane fix) is scoped from this
    reading, so a readout that misplaces a failure scopes the fix at the wrong seam."""

    _ROUTE_V1 = "\n".join(
        [f"// line {n}" for n in range(1, 22)]
        + ["  const { title, datetime } = body;"]
        + [f"// line {n}" for n in range(23, 34)]
        + ["    title,"]
        + [f"// line {n}" for n in range(35, 41)]
    )
    _ROUTE_V2 = _ROUTE_V1.replace(
        "  const { title, datetime } = body;", "  const { datetime } = body;"
    )
    _BEFORE = """## stdout
```
 RUN  v1.6.0 /tmp/qa_node_ab12
 ✓ __tests__/api.test.ts > POST /api/runs > creates a run 12ms
 × __tests__/api.test.ts > POST /api/runs > rejects blank fields 3ms
 Tests  1 failed | 1 passed (2)
```
## stderr
```
 FAIL  __tests__/api.test.ts > POST /api/runs > rejects blank fields
AssertionError: expected 201 to be 400
 ❯ __tests__/api.test.ts:30:17
```
"""
    _AFTER = """## stdout
```
 RUN  v1.6.0 /tmp/qa_node_cd34
 × __tests__/api.test.ts > POST /api/runs > creates a run 9ms
 ✓ __tests__/api.test.ts > POST /api/runs > rejects blank fields 2ms
 Tests  1 failed | 1 passed (2)
```
## stderr
```
 FAIL  __tests__/api.test.ts > POST /api/runs > creates a run
ReferenceError: title is not defined
 ❯ Module.POST app/api/runs/route.ts:34:5
 ❯ failureErrorWithLog node_modules/esbuild/lib/main.js:1472:15
 ❯ __tests__/api.test.ts:12:17
```
"""

    @staticmethod
    def _store(tree, n, filename, task_id, created_at, text):
        art = tree / f"art_{n:03d}"
        art.mkdir(parents=True)
        (art / "body").write_text(text)
        (art / "metadata.json").write_text(
            json.dumps(
                {
                    "filename": filename,
                    "created_at": created_at,
                    "metadata": {"task_id": task_id},
                    "vault_uri": str((art / "body").relative_to(tree)),
                }
            )
        )

    def _loop_texture(self, driver, monkeypatch, tree, runtime_lines=()):
        monkeypatch.setattr(driver, "artifact_dirs", lambda *a, **k: sorted(tree.glob("art_*")))
        monkeypatch.setattr(driver, "main_checkout", lambda: tree)
        monkeypatch.setattr(driver, "docker_logs", lambda c, s, u=None: list(runtime_lines))
        monkeypatch.setattr(driver, "_fill_rejections", lambda *a: [])
        monkeypatch.setattr(driver, "fill_merge_evidence", lambda *a: [])
        monkeypatch.setattr(driver, "_decision_inherited_claims", lambda *a: [])
        cfg = driver.load_set_config(_SETS / "1-8-1-nextjs.yaml")
        return driver.loop_texture(cfg, "cyc", "run", "2026-09-22T16:00:00Z")

    def test_the_nextjs_roll_2_shape_reads_as_a_regression_below_the_edit(
        self, driver, monkeypatch, tmp_path
    ):
        """Wiring, entered at ``loop_texture``, the record's live caller, over a vault shaped
        like 1.8.1 Next.js roll 2: a dev repair edited a destructure, and a test that passed
        before the patch failed after it a dozen lines below, on the name the edit removed.
        Bug this catches: that failure read as "outside the repair" (it is in the edited
        file), or the regression missed because the report's own frames were never joined to
        the edit."""
        tree = tmp_path / "vault"
        route = "app/api/runs/route.ts"
        self._store(
            tree, 1, route, "task-run_ab12cd34-m000-development.develop", "t1", self._ROUTE_V1
        )
        self._store(tree, 2, "test_report.md", "task-run_ab12cd34-m004-qa.test", "t2", self._BEFORE)
        repair = "repair-run_ab12cd34-00-development.correction_repair"
        self._store(tree, 3, route, repair, "t3", self._ROUTE_V2)
        self._store(tree, 4, "test_report.md", "retest-run_ab12cd34-00-qa.test", "t4", self._AFTER)

        out = self._loop_texture(driver, monkeypatch, tree)

        assert out["retest_failures_in_edited_region"] == {"state": "asked_none", "value": 0}
        assert out["retest_failures_outside"]["value"] == {"in_edited_file": 1}
        assert out["retest_regressions"]["value"] == 1
        (rnd,) = out["retest_rounds"]["value"]
        assert rnd["edited"] == {route: [[22, 22]]}
        assert rnd["failures"] == [
            {
                "test": "__tests__/api.test.ts > POST /api/runs > creates a run",
                "where": "in_edited_file",
                "frames": [f"{route}:34", "__tests__/api.test.ts:12"],
            }
        ]
        assert rnd["regressions"] == ["__tests__/api.test.ts > POST /api/runs > creates a run"]

    #: Deploy A's `redelivery` (cyc_8176207ea2f3): one repair id, dispatched twice (#1697).
    _TWICE = [
        f"2026-09-25 16:{mm},000 INFO squadops.execution.task_dispatcher: Dispatched task "
        "repair-run_ab12cd34-00-development.correction_repair "
        "(development.correction_repair) to neo_comms, awaiting reply on neo_replies"
        for mm in ("46:44", "53:53")
    ]

    def test_two_repairs_sharing_a_round_index_are_set_aside_not_merged(
        self, driver, monkeypatch, tmp_path
    ):
        """Wiring, entered at ``loop_texture`` (#1697). Two repairs dispatched under one id —
        the round counter did not advance past a refunded round — each patched and retested.
        Bug this catches: the readout keyed the round by its index, merged both repairs'
        edits and kept the last retest, and reported a locus that belongs to neither, with
        nothing on the record to say so."""
        tree = tmp_path / "vault"
        route, other = "app/api/runs/route.ts", "app/api/runs/[run_id]/route.ts"
        dev = "task-run_ab12cd34-m000-development.develop"
        self._store(tree, 1, route, dev, "t1", self._ROUTE_V1)
        self._store(tree, 2, other, dev, "t1", self._ROUTE_V1)
        self._store(tree, 3, "test_report.md", "task-run_ab12cd34-m004-qa.test", "t2", self._BEFORE)
        repair = "repair-run_ab12cd34-00-development.correction_repair"
        retest = "retest-run_ab12cd34-00-qa.test"
        self._store(tree, 4, route, repair, "t3", self._ROUTE_V2)
        self._store(tree, 5, "test_report.md", retest, "t4", self._AFTER)
        self._store(tree, 6, other, repair, "t5", self._ROUTE_V2)
        self._store(tree, 7, "test_report.md", retest, "t6", self._BEFORE)

        out = self._loop_texture(driver, monkeypatch, tree, self._TWICE)

        assert out["repeated_round_ids"]["value"] == [repair]
        assert out["unjoinable_retest_rounds"]["value"] == [
            {"round": 0, "ids": [repair], "reason": "round index repeated (#1697)"}
        ]
        for field in (
            "retest_failures_in_edited_region",
            "retest_failures_outside",
            "retest_regressions",
            "retest_rounds",
        ):
            assert out[field]["state"] == "unaskable", field
            assert "#1697" in out[field]["reason"], field

    def test_one_dispatch_per_id_joins_as_before(self, driver, monkeypatch, tmp_path):
        """The control: a single dispatch of the id is not a repeat. Bug this catches: every
        round set aside once the dispatcher's lines reach the window."""
        tree = tmp_path / "vault"
        route = "app/api/runs/route.ts"
        self._store(
            tree, 1, route, "task-run_ab12cd34-m000-development.develop", "t1", self._ROUTE_V1
        )
        self._store(tree, 2, "test_report.md", "task-run_ab12cd34-m004-qa.test", "t2", self._BEFORE)
        repair = "repair-run_ab12cd34-00-development.correction_repair"
        self._store(tree, 3, route, repair, "t3", self._ROUTE_V2)
        self._store(tree, 4, "test_report.md", "retest-run_ab12cd34-00-qa.test", "t4", self._AFTER)

        out = self._loop_texture(driver, monkeypatch, tree, self._TWICE[:1])

        assert out["repeated_round_ids"] == {"state": "asked_none", "value": []}
        assert out["retest_regressions"]["value"] == 1
        assert out["unjoinable_retest_rounds"]["value"] == []

    @pytest.mark.parametrize(
        ("repeated", "reached"),
        [([], True), (["repair-run_ab12cd34-00-qa.test_repair"], None)],
        ids=["distinct rounds", "the round index repeated"],
    )
    def test_l4_does_not_credit_a_refund_its_round_cannot_name(self, driver, repeated, reached):
        """#1697 at L4's join: the refund line carries the attempt, the faulted repair's id the
        round. Bug this catches: two repairs at round 00, and L4 credited on the refund of the
        one the fault never touched."""
        _, _, read = driver.SEAM_READOUTS["repair_prose_only"]
        rec = {
            "loop_texture": {
                "refunded_rounds": ["correction attempt 0 refunded: the repair emitted prose"],
                "faults_applied": {
                    "repair_prose_only": {
                        "applied": [{"task": "repair-run_ab12cd34-00-qa.test_repair"}],
                        "out_of_scope": [],
                    }
                },
                "repeated_round_ids": repeated,
            }
        }

        assert read(rec)[0] is reached

    def test_a_roll_that_never_retested_a_patch_is_unasked_not_zero(
        self, driver, monkeypatch, tmp_path
    ):
        """Bug this catches: the #1445 shape — a clean roll reading "0 failures in the edited
        region", which is an answer, where the question was never asked."""
        tree = tmp_path / "vault"
        self._store(tree, 1, "test_report.md", "task-run_ab12cd34-m004-qa.test", "t1", self._BEFORE)

        out = self._loop_texture(driver, monkeypatch, tree)

        for field in ("retest_failures_in_edited_region", "retest_regressions", "retest_rounds"):
            assert out[field]["state"] == "unaskable"
            assert "no retest report joined to a repair" in out[field]["reason"]

    def test_pytest_failures_keep_repo_frames_and_key_by_node_id(self, driver):
        """Real pytest --tb=short output (React roll 1's retest). Bug this catches: a
        site-packages frame read as the failure's locus, or the block and the summary line
        counted as two failures."""
        report = """```
=== Backend (pytest) ===
F.
________________________ test_post_dev_seed_returns_200 ________________________
backend/tests/test_runs.py:35: in test_post_dev_seed_returns_200
    resp = client.post("/dev/seed")
/usr/local/lib/python3.12/site-packages/starlette/testclient.py:556: in post
backend/routes.py:97: in post_dev_seed
E   pydantic_core._pydantic_core.ValidationError: 1 validation error for RunCreate
=========================== short test summary info ============================
FAILED backend/tests/test_runs.py::test_post_dev_seed_returns_200 - pydantic_...
1 failed, 1 passed, 2 warnings in 0.21s
```"""
        parsed = driver.parse_test_report(report)

        assert parsed == {
            "failures": {
                "backend/tests/test_runs.py::test_post_dev_seed_returns_200": [
                    ("backend/tests/test_runs.py", 35),
                    ("backend/routes.py", 97),
                ]
            },
            "passed": None,
            "executed": True,
        }

    def test_a_frontend_vitest_frame_is_placed_under_its_root(self, driver):
        """The React stack's vitest runs in ``frontend/``: its relative frames and its
        absolute ``/tmp/qa_*`` frames name the same repo file. Bug this catches: the edited
        ``frontend/src/…`` file never matching a frame reported as ``src/…``."""
        report = """ RUN  v2.1.9 /tmp/qa_node_8_qhu4y2/frontend
 FAIL  src/__tests__/create_run.test.jsx [ src/__tests__/create_run.test.jsx ]
  File: /tmp/qa_node_8_qhu4y2/frontend/src/__tests__/create_run.test.jsx:234:70
 ❯ src/views/CreateRunView.jsx:59:3
"""
        parsed = driver.parse_test_report(report)

        assert parsed["failures"] == {
            "src/__tests__/create_run.test.jsx": [
                ("frontend/src/__tests__/create_run.test.jsx", 234),
                ("frontend/src/views/CreateRunView.jsx", 59),
            ]
        }

    @pytest.mark.parametrize(
        ("before", "after", "ranges"),
        [
            (None, "a\nb\nc", [(1, 3)]),
            ("a\nb\nc", "a\nB\nc", [(2, 2)]),
            ("a\nb\nc", "a\nb\nx\ny\nc", [(3, 4)]),
            ("a\nb\nc\nd", "a\nd", [(2, 2)]),
            ("a\nb", "a\nb", []),
        ],
    )
    def test_edited_ranges(self, driver, before, after, ranges):
        assert driver.edited_ranges(before, after) == ranges

    def test_a_pytest_regression_is_a_test_the_pre_repair_file_defined(
        self, driver, monkeypatch, tmp_path
    ):
        """pytest -q prints a dot for a pass, so "passed before" is read from the pre-repair
        file. Bug this catches: a test the repair ADDED counted as a regression, or no pytest
        regression ever read because the passes were never named."""
        tree = tmp_path / "vault"
        suite = "backend/tests/test_runs.py"
        v1 = "def test_old():\n    assert True\n"
        v2 = v1 + "def test_new():\n    assert False\n"
        report_before = (
            "```\n1 failed, 1 passed in 0.1s\nFAILED backend/tests/test_runs.py::test_other\n```"
        )
        report_after = (
            "```\nFAILED backend/tests/test_runs.py::test_old - boom\n"
            "FAILED backend/tests/test_runs.py::test_new - boom\n2 failed in 0.1s\n```"
        )
        self._store(tree, 1, suite, "task-run_ab12cd34-m005-qa.test", "t1", v1)
        self._store(
            tree, 2, "test_report.md", "task-run_ab12cd34-m005-qa.test", "t2", report_before
        )
        self._store(tree, 3, suite, "repair-run_ab12cd34-00-qa.test_repair", "t3", v2)
        self._store(tree, 4, "test_report.md", "retest-run_ab12cd34-00-qa.test", "t4", report_after)
        monkeypatch.setattr(driver, "artifact_dirs", lambda *a, **k: sorted(tree.glob("art_*")))
        monkeypatch.setattr(driver, "main_checkout", lambda: tree)

        (rnd,) = driver.retest_readout(
            driver.SetConfig(
                name="s",
                project="p",
                squad_profile="x",
                request_profile="y",
                gate_name="g",
                gate_notes="g",
                launch_notes="l",
                shakeout_notes="s",
                n_rolls=1,
            ),
            "cyc",
            "run",
        )

        assert rnd["regressions"] == [f"{suite}::test_old"]
        assert {f["test"]: f["where"] for f in rnd["failures"]} == {
            f"{suite}::test_old": "no_repo_frame",
            f"{suite}::test_new": "no_repo_frame",
        }

    def test_a_refunded_round_and_its_re_take_are_two_rounds_not_one(
        self, driver, monkeypatch, tmp_path
    ):
        """#1697, the join's side: since ids carry the run's round sequence, a refunded round
        (``-00-s00-``) and the round that re-takes the index (``-00-s01-``) no longer repeat an
        id, so #1698's guard no longer sets them aside. Bug this catches: the join still keyed by
        index alone — both repairs merged into one round, and the refunded repair's earlier time
        choosing the report from before the first failure as "before", instead of the re-take's."""
        tree = tmp_path / "vault"
        suite = "backend/tests/test_runs.py"
        first_failure = "```\nFAILED backend/tests/test_runs.py::test_a - boom\n1 failed\n```"
        re_take = (
            "```\nFAILED backend/tests/test_runs.py::test_b - boom\n1 failed, 1 passed in 0.1s\n```"
        )
        after = "```\nFAILED backend/tests/test_runs.py::test_a - boom\n1 failed\n```"
        self._store(tree, 1, suite, "task-run_ab12cd34-m005-qa.test", "t1", "def test_a(): ...\n")
        self._store(
            tree, 2, "test_report.md", "task-run_ab12cd34-m005-qa.test", "t2", first_failure
        )
        # The refunded repair stored only its prose; the re-take then reported again.
        self._store(
            tree,
            3,
            "build_warnings.md",
            "repair-run_ab12cd34-00-s00-qa.test_repair",
            "t3",
            "I'll look.",
        )
        self._store(tree, 4, "test_report.md", "task-run_ab12cd34-m005-qa.test", "t4", re_take)
        self._store(
            tree, 5, suite, "repair-run_ab12cd34-00-s01-qa.test_repair", "t5", "def test_a(): 1\n"
        )
        self._store(tree, 6, "test_report.md", "retest-run_ab12cd34-00-s01-qa.test", "t6", after)
        monkeypatch.setattr(driver, "artifact_dirs", lambda *a, **k: sorted(tree.glob("art_*")))
        monkeypatch.setattr(driver, "main_checkout", lambda: tree)

        (rnd,) = driver.retest_readout(
            driver.SetConfig(
                name="s",
                project="p",
                squad_profile="x",
                request_profile="y",
                gate_name="g",
                gate_notes="g",
                launch_notes="l",
                shakeout_notes="s",
                n_rolls=1,
            ),
            "cyc",
            "run",
        )

        assert (rnd["round"], rnd["seq"]) == (0, 1)
        assert rnd["repair"] == ["qa.test_repair"]
        # "before" is the re-take's report: test_a passed there, so failing now is a regression.
        assert rnd["before_failures"] == 1
        assert rnd["regressions"] == [f"{suite}::test_a"]

    def test_a_round_whose_pre_patch_report_ran_nothing_cannot_read_regressions(
        self, driver, monkeypatch, tmp_path
    ):
        """Bug this catches: every failure after a patch read as a regression when the suite
        never ran before it (a collection error, an absent suite)."""
        tree = tmp_path / "vault"
        nothing_ran = "## Error\nbackend: no pytest-discoverable test files\n"
        self._store(tree, 1, "test_report.md", "task-run_ab12cd34-m005-qa.test", "t1", nothing_ran)
        self._store(
            tree,
            2,
            "backend/tests/test_runs.py",
            "repair-run_ab12cd34-00-qa.test_repair",
            "t2",
            "x\n",
        )
        self._store(
            tree,
            3,
            "test_report.md",
            "retest-run_ab12cd34-00-qa.test",
            "t3",
            "FAILED backend/tests/test_runs.py::test_a - boom\n1 failed\n",
        )
        monkeypatch.setattr(driver, "artifact_dirs", lambda *a, **k: sorted(tree.glob("art_*")))
        monkeypatch.setattr(driver, "main_checkout", lambda: tree)

        rounds = driver.retest_readout(
            driver.SetConfig(
                name="s",
                project="p",
                squad_profile="x",
                request_profile="y",
                gate_name="g",
                gate_notes="g",
                launch_notes="l",
                shakeout_notes="s",
                n_rolls=1,
            ),
            "cyc",
            "run",
        )

        assert rounds[0]["regressions"] is None and rounds[0]["before_executed"] is False
        texture = driver.retest_texture(rounds)
        assert texture["retest_regressions"] == 0


class TestALostWindowIsReadFromPrefectsStoredLog:
    """1.9.0 plan §3.3: a rebuild recreates a container and ``docker logs`` loses the window, and
    with it every texture field a record had not already taken. The driver now reads such a
    window from Prefect's stored log, and names the two kinds of line that never reach it."""

    reads_container_creation = True
    #: Prefect's ``log`` rows, as the driver's query returns them (real messages, the #1697
    #: verification's redelivery re-run, cyc_cfc00ce6ebd8).
    _ROWS = [
        {
            "t": "2026-09-29 18:24:28,785",
            "n": "squadops.execution.dispatched_flow_executor",
            "l": 30,
            "m": "correction attempt 0 refunded (round s00): the repair emitted no content "
            "(signature unreported), so the round is re-taken rather than spent (refund 1 of 3, "
            "#1053/#998)",
        },
        {
            "t": "2026-09-29 18:28:39,991",
            "n": "squadops.capabilities.handlers.emission_log",
            "l": 20,
            "m": "qa_test_handler emission shape: chars=2056 completion_tokens=3412 "
            "reasoning_chars=8979 fences={'fill': 0, 'path': 1, 'plain': 0} head=\"```python:"
            'backend/tests/test_runs.py"',
        },
        {
            "t": "2026-09-29 18:28:40,002",
            "n": "squadops.capabilities.handlers.cycle.qa_test",
            "l": 20,
            "m": 'qa_retake_revision_form {"accepted": true, "edited": ["backend/tests/'
            'test_runs.py"], "form": "edits", "handler": "qa_test_handler", "new_files": [], '
            '"offered": {"backend/tests/test_runs.py": 5}, "task_type": "qa.test"}',
        },
    ]

    @staticmethod
    def _cfg(driver, faults):
        return dataclasses.replace(
            driver.load_set_config(_SETS / "1-8-1-nextjs.yaml"),
            overrides={"fault_injection": list(faults)} if faults else {},
        )

    def _loop_texture(self, driver, monkeypatch, recreated, faults=()):
        monkeypatch.setattr(driver, "artifact_dirs", lambda *a, **k: [])
        monkeypatch.setattr(driver, "_fill_rejections", lambda *a: [])
        monkeypatch.setattr(driver, "fill_merge_evidence", lambda *a: [])
        monkeypatch.setattr(driver, "_decision_inherited_claims", lambda *a: [])
        monkeypatch.setattr(driver, "docker_logs", lambda c, s, u=None: [])
        monkeypatch.setattr(
            driver,
            "container_recreated_since",
            lambda container, since: container in recreated,
        )
        monkeypatch.setattr(
            driver, "psql", lambda q: json.dumps(self._ROWS) if "from log l" in q else ""
        )
        return driver.loop_texture(
            self._cfg(driver, faults), "cyc_cfc00ce6ebd8", "run", "2026-09-29T17:37:20Z"
        )

    def test_a_rebuilt_runtime_reads_its_window_from_prefect_and_says_so(self, driver, monkeypatch):
        """Wiring, entered at ``loop_texture``, the record's live caller. Bug this catches: a
        rebuilt runtime-api's refunds read as none (docker's window is empty after it), or the
        record not saying which source a window came from."""
        out = self._loop_texture(driver, monkeypatch, recreated={"squadops-runtime-api"})

        assert out["log_sources"] == {"runtime-api": "prefect", "agents": "docker"}
        (refund,) = out["refunded_rounds"]["value"]
        assert refund.startswith("correction attempt 0 refunded (round s00)")
        # The agents' containers held their window: docker's (here empty) is what was read.
        assert out["qa_retake_revision_forms"]["state"] == "unaskable"

    @pytest.mark.parametrize(
        ("faults", "fault_state"),
        [((), "observed"), (("qa_repair_process_killed",), "unaskable")],
        ids=["no process-death fault", "a process-death fault declared"],
    )
    def test_agents_read_from_prefect_name_what_prefect_never_carries(
        self, driver, monkeypatch, faults, fault_state
    ):
        """Bug this catches: the redelivery refusals Prefect never holds read as "none refused",
        and a fault that killed its process read as never applied — both answers the log cannot
        give, measured on the redelivery re-run (44 of 46 fields equal, these two not)."""
        out = self._loop_texture(driver, monkeypatch, recreated={"squadops-eve"}, faults=faults)

        assert out["log_sources"]["agents"] == "prefect"
        (form,) = out["qa_retake_revision_forms"]["value"]
        assert form["edited"] == ["backend/tests/test_runs.py"]
        assert out["redelivered_refusals"]["state"] == "unaskable"
        assert "outside any task" in out["redelivered_refusals"]["reason"]
        assert out["faults_applied"]["state"] == (
            "asked_none" if fault_state == "observed" else "unaskable"
        )

    @pytest.mark.parametrize(
        ("created", "recreated"),
        [
            ("2026-09-29T17:36:46.348280198Z", False),
            ("2026-09-29T18:40:00.123456789Z", True),
            ("", False),
        ],
        ids=["created before the cycle", "created after: a rebuild", "unreadable"],
    )
    def test_a_container_created_after_the_window_opened_lost_it(
        self, driver, monkeypatch, created, recreated
    ):
        monkeypatch.setattr(driver, "sh", lambda cmd, check=True: created)

        assert (
            driver.container_recreated_since("squadops-runtime-api", "2026-09-29T17:37:20Z")
            is recreated
        )

    def test_the_process_death_faults_are_the_registrys_crash_faults(self, driver):
        """The driver names the faults whose APPLIED line dies with the process; the registry
        is where a fault is declared a crash. Bug this catches: a new crash fault read from
        Prefect as never applied because this list was not told."""
        from squadops.capabilities.handlers.fault_injection import FAULTS

        assert set(driver.FAULTS_LOGGED_AT_PROCESS_DEATH) == {
            name for name, f in FAULTS.items() if f.crash
        }


class TestTheHangBoundIsReadFromTheLineTheDispatcherWrites:
    """1.8.2 item 15: the unattended-chain diagnostic's hang cycle reached its seam when the
    orchestrator failed the task at its declared wait. The line is produced by the dispatcher
    and the hold's APPLIED line by the fault hook themselves, not typed here."""

    async def test_the_driver_reads_the_bound_firing_and_the_hold_that_caused_it(
        self, driver, caplog, monkeypatch
    ):
        import asyncio

        from squadops.capabilities.handlers import fault_injection
        from squadops.execution.task_dispatcher import TaskDispatcher
        from squadops.tasks.models import TaskEnvelope

        class _NeverReplies:
            async def ensure_subscribed(self, agent_id):
                return None

            def register(self, task_id, dispatch_id):
                return asyncio.get_running_loop().create_future()

            def cancel(self, task_id):
                return None

        queue = type("Q", (), {"publish": staticmethod(lambda *a, **k: asyncio.sleep(0))})()
        dispatcher = TaskDispatcher(queue=queue, reply_router=_NeverReplies(), task_timeout=0.05)
        envelope = TaskEnvelope(
            task_id="task-run_ab12cd34-m000-development.develop",
            agent_id="neo",
            cycle_id="cyc",
            pulse_id="p",
            project_id="group_run",
            task_type="development.develop",
            correlation_id="c",
            causation_id="c",
            trace_id="t",
            span_id="s",
        )

        # Never patch asyncio.sleep: the dispatcher's heartbeat loop would spin and starve
        # the timer this test needs to fire (the note on test_timeout_returns_failed).
        monkeypatch.setattr(fault_injection, "HANG_SECONDS", 0)
        with caplog.at_level("INFO"):
            await dispatcher.dispatch_task(envelope, "run_ab12cd34")
            await fault_injection.hold(
                "x",
                handler_name="development_develop_handler",
                task_id=envelope.task_id,
                resolved_config={fault_injection.DECLARATION_KEY: ["handler_hang"]},
            )
        lines = [
            f"2026-09-25 00:00:00,000 WARNING squadops.execution.task_dispatcher: {r.getMessage()}"
            for r in caplog.records
            if "task_timeout task=" in r.getMessage()
            or "fault_injection: APPLIED" in r.getMessage()
        ]
        runtime = driver._runtime_lines_of_interest(lines)
        texture = driver.texture_from_logs(runtime)
        applied = driver.faults_applied(driver._agent_lines_of_interest(lines))

        assert len(texture["task_timeouts"]) == 1
        assert texture["task_timeouts"][0].startswith(
            "task_timeout task=task-run_ab12cd34-m000-development.develop"
        )
        assert "handler_hang" in str(applied)
        _, _, read = driver.SEAM_READOUTS["handler_hang"]
        reached, value = read({"loop_texture": {"task_timeouts": texture["task_timeouts"]}})
        assert reached is True and value == texture["task_timeouts"]


class TestTheDeployADiagnosticsAreReadWhereTheirSeamsWrite:
    """1.8.2 plan §4.1: `compile-loop` and `redelivery` read lines the framework writes — the
    emission log's pass line and the entrypoint's refusal line — produced here by the real
    functions, not typed. Bug caught: a readout keyed on a shape the producer does not write,
    so the diagnostic reads NO on a seam that fired (#1631's shape)."""

    async def test_compile_loop_reads_the_pass_the_emission_log_writes(self, driver, caplog):
        from squadops.capabilities.handlers.emission_log import log_emission_shape

        with caplog.at_level("INFO"):
            log_emission_shape("development_develop_handler:self_eval", "```ts:lib/a.ts\nx\n```", 7)
        lines = [
            f"2026-09-25 00:00:00,000 - squadops.capabilities.handlers.emission_log - INFO - "
            f"{r.getMessage()}"
            for r in caplog.records
        ]
        texture = driver.texture_from_agent_lines(driver._agent_lines_of_interest(lines))
        _, _, read = driver.SEAM_READOUTS["compile_loop_two_type_errors"]

        assert texture["self_eval_passes"] == ["development_develop_handler"]
        assert read({"correction_rounds": 0, "loop_texture": texture})[0] is True
        assert read({"correction_rounds": 1, "loop_texture": texture})[0] is False, (
            "a correction round means the passes did not compile it clean"
        )

    async def test_redelivery_reads_the_refusal_the_entrypoint_writes(self, driver, caplog):
        from unittest.mock import AsyncMock, patch

        from squadops.agents.entrypoint import AgentRunner

        with patch.object(AgentRunner, "__init__", lambda self, *a, **kw: None):
            runner = AgentRunner.__new__(AgentRunner)
        runner.agent_id = "eve"
        runner._queue = AsyncMock()
        with caplog.at_level("INFO"):
            await runner._fail_task_unrun(
                {
                    "payload": {
                        "task_id": "repair-run_ab12cd34-00-qa.test_repair",
                        "task_type": "qa.test_repair",
                    }
                },
                {"reply_queue": "eve_replies"},
                "3 deliveries of this task ran and none completed",
            )
        lines = [
            f"2026-09-25 00:00:00,000 - squadops.agents.entrypoint - ERROR - {r.getMessage()}"
            for r in caplog.records
        ]
        texture = driver.texture_from_agent_lines(driver._agent_lines_of_interest(lines))
        _, _, read = driver.SEAM_READOUTS["qa_repair_process_killed"]

        assert texture["redelivered_refusals"] == ["repair-run_ab12cd34-00-qa.test_repair"]
        assert read({"loop_texture": texture}) == (True, texture["redelivered_refusals"])

    @pytest.mark.parametrize(
        ("counts", "reached"),
        [({"confirmed": 1, "rejected": 0}, True), ({"confirmed": 0, "rejected": 1}, False)],
        ids=["confirmed", "ruled against"],
    )
    def test_false_criterion_is_reached_by_a_confirmation_not_by_any_dispute(
        self, driver, counts, reached
    ):
        """Bug caught: a rejected dispute read as §17a holding — the diagnostic's prediction is
        that the analyzer confirms the planted row, and a rejection falsifies it."""
        _, _, read = driver.SEAM_READOUTS["false_criterion_alias_import"]
        entry = {"task": "t", "round": 0, "unruled": 0, "unmatched": 0, "by": ["dev"], **counts}
        assert read({"loop_texture": {"contested_rows": [entry]}})[0] is reached

    def test_false_criterion_reads_the_row_the_plant_writes_as_applied(self, driver, caplog):
        """Entered at ``planted_rows``, the producer, and read through ``seam_readouts`` — the
        wrapper that asks whether the fault applied. Bug caught (deploy A d2, cyc_1727c96394da):
        the plant logs ``rows 0 -> 1`` where a transform logs ``chars N -> M``, the driver's
        parse took only the latter, and a seam that fired four times read UNASKABLE."""
        from squadops.capabilities.handlers import fault_injection

        task = "task-run_27462d5a-m000-development.develop"
        with caplog.at_level("WARNING"):
            rows = fault_injection.planted_rows(
                [
                    {
                        "name": "app/api/runs/route.ts",
                        "content": "import { all } from '@/lib/store'\n",
                    }
                ],
                handler_name="development_develop_handler",
                task_id=task,
                resolved_config={fault_injection.DECLARATION_KEY: ["false_criterion_alias_import"]},
            )
        lines = [
            f"2026-09-25 14:14:19,403 - squadops.capabilities.handlers.fault_injection - "
            f"WARNING - {r.getMessage()}"
            for r in caplog.records
        ]
        applied = driver.faults_applied(driver._agent_lines_of_interest(lines))
        confirmed = {"task": task, "round": 0, "confirmed": 1, "rejected": 0, "by": ["dev"]}
        rec = {
            "loop_texture": driver.with_states(
                "loop_texture", {"faults_applied": applied, "contested_rows": [confirmed]}, {}
            )
        }

        assert len(rows) == 1
        reading = driver.seam_readouts(["false_criterion_alias_import"], rec)[
            "false_criterion_alias_import"
        ]
        assert reading["reached"] is True
        assert driver._applied_words(reading) == f" — fault applied to `{task}` (0→1 rows)"


class TestACountedRollDeclaresMemoryDisabled:
    """SIP-0110 D12, entered at the driver's ``launch`` and ``preflight``: every cycle the driver
    launches declares memory, and a counted roll refuses any declaration but ``disabled``."""

    def _cfg(self, driver, tmp_path, overrides):
        p = tmp_path / "set.yaml"
        p.write_text(
            yaml.safe_dump(
                {
                    "name": "d",
                    "project": "group_run",
                    "squad_profile": "full-38",
                    "request_profile": "validated-fullstack",
                    "gate_name": "g",
                    "gate_notes": "g",
                    "launch_notes": "r {roll}/{n}",
                    "shakeout_notes": "s",
                    "n_rolls": 1,
                    "overrides": overrides,
                }
            )
        )
        return driver.load_set_config(p)

    @pytest.mark.parametrize(
        "overrides, sets",
        [
            ({}, ["memory=disabled"]),
            ({"build_profile": "nextjs_ts"}, ["memory=disabled", "build_profile=nextjs_ts"]),
            ({"memory": "enabled"}, ["memory=enabled"]),  # a shakeout's memory arm
        ],
    )
    def test_every_launch_declares_memory(self, driver, tmp_path, monkeypatch, overrides, sets):
        """Bug caught: a roll launched with no declaration, so a lesson approved between two rolls
        reaches the yardstick unannounced; or the declaration written twice on one command."""
        commands: list[str] = []
        monkeypatch.setattr(driver, "login", lambda *a, **k: None)
        monkeypatch.setattr(
            driver, "sh", lambda cmd, *a, **k: commands.append(cmd) or "cyc_0a run_0b hash: 0c"
        )

        driver.launch(self._cfg(driver, tmp_path, overrides), "notes")

        [command] = commands
        assert re.findall(r"--set (\S+)", command) == sets

    @pytest.mark.parametrize(
        "overrides, refused",
        [
            ({}, False),
            ({"memory": "disabled"}, False),
            ({"memory": "enabled"}, True),
            ({"memory_context": "none"}, True),
            ({"memory": "disabled", "memory_context": "none"}, True),
        ],
    )
    def test_a_counted_roll_refuses_any_memory_but_disabled(
        self, driver, tmp_path, monkeypatch, overrides, refused
    ):
        """Bug caught: a counted roll run with memory on, its result read as the squad's own; or
        one declaring ``memory_context: none``, which withholds the project's instructions and so
        moves the yardstick's requirements (SIP-0110 §A.3.7). A shakeout may run either way; only
        counting refuses it."""
        cfg = self._cfg(driver, tmp_path, overrides)
        monkeypatch.setattr(driver, "psql", lambda *a, **k: "0")
        monkeypatch.setattr(driver, "sh", lambda *a, **k: "")

        counted = driver.preflight(cfg, counting=True, identity={})
        shakeout = driver.preflight(cfg, counting=False, identity={})

        assert any(p.startswith("D12:") for p in counted) is refused
        assert not any(p.startswith("D12:") for p in shakeout)


class TestTheDriverSignsInWithTheDeploysOwnPassword:
    """#2079: the driver's login reads the realm admin's password from the environment or the
    deploy's .env, never from a literal the repository commits."""

    @pytest.mark.parametrize(
        ("env_var", "env_file", "expected"),
        [
            ("from-env", "SQUADOPS_ADMIN_PASSWORD=from-file\n", "from-env"),
            (None, "OTHER=1\nSQUADOPS_ADMIN_PASSWORD=from-file\n", "from-file"),
        ],
    )
    def test_the_password_is_the_environments_else_the_deploys(
        self, driver, tmp_path, monkeypatch, env_var, env_file, expected
    ):
        (tmp_path / ".env").write_text(env_file)
        if env_var is None:
            monkeypatch.delenv("SQUADOPS_DRIVER_PASSWORD", raising=False)
        else:
            monkeypatch.setenv("SQUADOPS_DRIVER_PASSWORD", env_var)

        assert driver.admin_password(tmp_path) == expected

    def test_a_deploy_with_no_admin_password_is_refused_by_name(
        self, driver, tmp_path, monkeypatch
    ):
        """Bug caught: a fallback to the committed literal, so the driver signs in to any deploy
        that still holds it and fails without saying why on one that does not."""
        monkeypatch.delenv("SQUADOPS_DRIVER_PASSWORD", raising=False)

        with pytest.raises(SystemExit, match="SQUADOPS_ADMIN_PASSWORD"):
            driver.admin_password(tmp_path)


class TestTheLoginKeepsThePasswordOutOfTheCommand:
    """#2291: the driver's failed login printed the admin password into a set's records."""

    runs_the_login = True

    @staticmethod
    def _cli(driver, monkeypatch, code: int) -> list:
        monkeypatch.setenv("SQUADOPS_DRIVER_PASSWORD", "s3cret-pw")
        ran = []

        def fake_run(argv, **kw):
            ran.append((argv, kw["env"].get("SQUADOPS_PASSWORD")))
            return subprocess.CompletedProcess(argv, code, "", "Error: invalid credentials")

        monkeypatch.setattr(driver.subprocess, "run", fake_run)
        return ran

    def test_the_password_is_in_the_environment_never_an_argument(self, driver, monkeypatch):
        """Bug caught: the password in the argument list, which `ps` shows every user."""
        ran = self._cli(driver, monkeypatch, 0)

        driver.login("/repo/.venv/bin/squadops")

        assert ran == [(["/repo/.venv/bin/squadops", "login", "-u", "squadops-admin"], "s3cret-pw")]

    def test_a_refused_login_names_the_command_without_the_password(self, driver, monkeypatch):
        """Bug caught: the refusal's message quoting the password, which the driver writes into
        the set's records and the operator's session."""
        self._cli(driver, monkeypatch, 1)

        with pytest.raises(SystemExit) as refused:
            driver.login("/repo/.venv/bin/squadops")

        assert "s3cret-pw" not in str(refused.value)
        assert "login -u squadops-admin" in str(refused.value)
        assert "invalid credentials" in str(refused.value)


def _psql_answering(snapshot: dict, *, revisions: str = "", withdrawn: str = ""):
    """A ``psql`` stub that answers the snapshot query with ``snapshot``, the task-instruction
    revisions query with ``revisions`` (one ``record@revision`` per line) and the withdrawals query
    with ``withdrawn`` (one record id per line)."""
    import json

    def answer(q: str) -> str:
        if "memory_record_status_changes" in q:
            return withdrawn
        if "memory_record_revisions" in q:
            return revisions
        return json.dumps(snapshot)

    return answer


class TestACountedRollRecordsTheInstructionsItPinned:
    """SIP-0110 Appendix A §3.7 (#2179 stage 2): the project instructions each roll pinned are in
    its record, and a counted roll whose set differs from the previous counted roll's is flagged
    as a change to a listed input (§0.12)."""

    @pytest.mark.parametrize(
        ("body", "pinned"),
        [
            (
                {"instructions": [{"record_id": "mrec_b", "revision": 2}, {"record_id": "mrec_a", "revision": 1}]},
                [{"record_id": "mrec_a", "revision": 1}, {"record_id": "mrec_b", "revision": 2}],
            ),
            ({"disabled": True}, []),
            ({"instructions_unread": "the records could not be read"}, None),
            (None, None),
            (
                {"instructions": [{"record_id": "mrec_a", "revision": 1, "references": [
                    {"ref": "repo:file:CONTRIBUTING.md@" + "c" * 40, "required": True,
                     "digest": "sha256:x"},
                    {"ref": "manifest:decision:join@3", "required": False},
                ]}]},
                [{"record_id": "mrec_a", "revision": 1,
                  "references": ["repo:file:CONTRIBUTING.md@" + "c" * 40]}],
            ),
        ],
        ids=["two-pinned-sorted", "none-pinned", "unread", "no-snapshot", "a-bound-reference"],
    )  # fmt: skip
    def test_the_pinned_set_is_read_from_the_cycles_snapshot(
        self, driver, monkeypatch, body, pinned
    ):
        """Bug caught: a pin that couldn't read the records, or a cycle with no snapshot, recorded
        as having pinned none, so a moved set reads as unchanged; or a set's order following the
        records' and flagging a reordering as a change."""
        import json

        monkeypatch.setattr(driver, "psql", lambda q: "" if body is None else json.dumps(body))

        assert driver.pinned_instruction_set("cyc_1") == pinned

    def _cfg(self, driver, tmp_path, monkeypatch):
        import yaml

        monkeypatch.setattr(driver, "main_checkout", lambda: tmp_path)
        p = tmp_path / "set.yaml"
        p.write_text(
            yaml.safe_dump(
                {
                    "name": "d",
                    "project": "group_run",
                    "squad_profile": "full-38",
                    "request_profile": "validated-fullstack",
                    "gate_name": "g",
                    "gate_notes": "g",
                    "launch_notes": "r {roll}/{n}",
                    "shakeout_notes": "s",
                    "n_rolls": 1,
                    "overrides": {},
                }
            )
        )
        cfg = driver.load_set_config(p)
        cfg.records_path.mkdir(parents=True, exist_ok=True)
        return cfg

    def test_a_counted_roll_whose_set_moved_is_flagged_against_the_latest_counted_roll(
        self, driver, tmp_path, monkeypatch
    ):
        """Wiring, entered at ``_run_cycle``, the call that drives a roll and writes its record.
        Bug caught: the set read and never compared, so an instruction approved between two
        counted rolls moves the yardstick unannounced; or compared with a shakeout's record, or
        an older roll's, rather than the previous counted roll's."""
        import json

        cfg = self._cfg(driver, tmp_path, monkeypatch)
        old = [{"record_id": "mrec_a", "revision": 1}]
        for name, launched, pinned in (
            ("roll-01-20261018T0000Z.json", "2026-10-18T00:00", []),
            ("roll-02-20261019T0000Z.json", "2026-10-19T00:00", old),
            ("shakeout-20261019T0100Z.json", "2026-10-19T01:00", []),
        ):
            (cfg.records_path / name).write_text(
                json.dumps({"launched_at": launched, "pinned_instructions": pinned})
            )
        now = {"instructions": [{"record_id": "mrec_a", "revision": 2}]}
        captured: dict = {}
        monkeypatch.setattr(driver, "log_since", lambda *_a, **_k: "2026-10-20T00:00")
        monkeypatch.setattr(driver, "launch", lambda *a, **k: ("cyc_1", "run_1", "hash"))
        monkeypatch.setattr(driver, "drive", lambda *a, **k: None)
        monkeypatch.setattr(
            driver,
            "collect",
            lambda *a, **k: {"impl_run_id": "run_1", "squad_profile_snapshot_ref": "s"},
        )
        monkeypatch.setattr(driver, "psql", _psql_answering(now))
        monkeypatch.setattr(driver, "completed_framing_run", lambda *a, **k: None)
        for name in ("static_checks", "ledger_checks", "loop_texture", "typed_checks_by_check"):
            monkeypatch.setattr(driver, name, lambda *a, **k: {})
        monkeypatch.setattr(driver, "loaded_check_evidence", lambda *a, **k: {})
        monkeypatch.setattr(driver, "boot_audit", lambda *a, **k: {"ran": False})
        monkeypatch.setattr(driver, "cycle_log_until", lambda *a, **k: "t1")
        monkeypatch.setattr(driver, "render", lambda *a, **k: "")
        monkeypatch.setattr(driver, "_write_record", lambda _c, _s, rec, _md: captured.update(rec))

        driver._run_cycle(
            cfg, "nextjs_ts", "notes", title="t", stem="roll-03", assert_hash=False, identity={}
        )

        assert captured["pinned_instructions"] == [{"record_id": "mrec_a", "revision": 2}]
        assert captured["instruction_set_change"] == {
            "previous_record": "roll-02-20261019T0000Z.json",
            "previous": old,
            "now": [{"record_id": "mrec_a", "revision": 2}],
        }

    @pytest.mark.parametrize(
        ("revisions", "interventions"),
        [("", None), ("mrec_t@2\nmrec_u@1", [
            {"record_id": "mrec_t", "revision": 2}, {"record_id": "mrec_u", "revision": 1},
            {"record_id": "mrec_w", "withdrawn": True},
        ])],
        ids=["re-bound", "re-bound-and-instructed-after-admission"],
    )  # fmt: skip
    def test_a_roll_rebound_while_it_ran_is_recorded_and_its_headline_says_it_isnt_counted(
        self, driver, tmp_path, monkeypatch, revisions, interventions
    ):
        """§3.7: a counted roll refuses a re-binding. Wiring, entered at ``_run_cycle``. Bug caught:
        a cycle re-bound through the API mid-roll recorded as an ordinary roll, so an intervention
        moves the yardstick and nothing says so."""

        cfg = self._cfg(driver, tmp_path, monkeypatch)
        body = {
            "instructions": [{"record_id": "mrec_a", "revision": 2}],
            "rebindings": [{
                "record_id": "mrec_a", "replaced": {"revision": 1}, "replacement": {"revision": 2},
                "by": "ada", "at": "2026-10-20T12:00:00+00:00", "why": "clarified",
            }],
        }  # fmt: skip
        captured: dict = {}
        monkeypatch.setattr(driver, "log_since", lambda *_a, **_k: "2026-10-20T00:00")
        monkeypatch.setattr(driver, "launch", lambda *a, **k: ("cyc_1", "run_1", "hash"))
        monkeypatch.setattr(driver, "drive", lambda *a, **k: None)
        monkeypatch.setattr(
            driver,
            "collect",
            lambda *a, **k: {"impl_run_id": "run_1", "squad_profile_snapshot_ref": "s"},
        )
        monkeypatch.setattr(
            driver,
            "psql",
            _psql_answering(body, revisions=revisions, withdrawn="mrec_w" if revisions else ""),
        )
        monkeypatch.setattr(driver, "completed_framing_run", lambda *a, **k: None)
        for name in ("static_checks", "ledger_checks", "loop_texture", "typed_checks_by_check"):
            monkeypatch.setattr(driver, name, lambda *a, **k: {})
        monkeypatch.setattr(driver, "loaded_check_evidence", lambda *a, **k: {})
        monkeypatch.setattr(driver, "boot_audit", lambda *a, **k: {"ran": False})
        monkeypatch.setattr(driver, "cycle_log_until", lambda *a, **k: "t1")
        monkeypatch.setattr(driver, "render", lambda *a, **k: "")
        monkeypatch.setattr(driver, "_write_record", lambda _c, _s, rec, _md: captured.update(rec))

        driver._run_cycle(
            cfg, "nextjs_ts", "notes", title="t", stem="roll-03", assert_hash=False, identity={}
        )

        assert captured["rebindings"] == [
            {"record_id": "mrec_a", "replaced": 1, "replacement": 2, "by": "ada",
             "at": "2026-10-20T12:00:00+00:00"},
        ]  # fmt: skip
        assert captured["pinned_instructions"] == [{"record_id": "mrec_a", "revision": 2}]
        assert captured.get("instruction_interventions") == interventions

    def test_a_rebound_roll_is_never_the_baseline_a_later_roll_is_compared_with(
        self, driver, tmp_path, monkeypatch
    ):
        """The second reader's finding: roll 2 pinned r1 and was re-bound to r2, so its record's
        set reads r2; roll 3 pins r2 and, compared with roll 2, reads as unchanged, though the
        counted yardstick moved from r1. Bug caught: the re-bound roll taken as the baseline."""
        import json

        cfg = self._cfg(driver, tmp_path, monkeypatch)
        r1, r2 = [{"record_id": "mrec_a", "revision": 1}], [{"record_id": "mrec_a", "revision": 2}]
        (cfg.records_path / "roll-01-a.json").write_text(
            json.dumps({"launched_at": "2026-10-18", "pinned_instructions": r1})
        )
        (cfg.records_path / "roll-02-b.json").write_text(
            json.dumps(
                {"launched_at": "2026-10-19", "pinned_instructions": r2, "rebindings": [{"x": 1}]}
            )
        )

        change = driver.instruction_set_change(cfg, r2)

        assert change == {"previous_record": "roll-01-a.json", "previous": r1, "now": r2}

    def test_the_headline_names_each_rebinding_and_an_unbound_roll_says_nothing(
        self, driver, tmp_path
    ):
        """Bug caught: the re-binding recorded but invisible where a reader looks, or a roll never
        re-bound headlined as one."""
        helper = TestTheRecordNamesTheDeployItObserved()
        cfg = helper._cfg(driver, tmp_path)
        rebound = [{"record_id": "mrec_a", "replaced": 1, "replacement": None, "by": "ada"}]

        out = driver.render(cfg, "roll 1 of 2", helper._rec(rebindings=rebound))
        plain = driver.render(cfg, "roll 1 of 2", helper._rec())

        assert "**Re-bound while it ran**: `mrec_a` revision 1 to none (withdrawn) by ada" in out
        assert "this roll is not counted" in out
        assert "Re-bound" not in plain

    def test_the_headline_names_each_instruction_given_after_admission(self, driver, tmp_path):
        """§3.5. Bug caught: a task instruction added mid-roll recorded but invisible where a
        reader looks, so the roll reads as counted."""
        helper = TestTheRecordNamesTheDeployItObserved()
        cfg = helper._cfg(driver, tmp_path)
        given = [{"record_id": "mrec_t", "revision": 2}, {"record_id": "mrec_w", "withdrawn": True}]

        out = driver.render(cfg, "roll 1 of 2", helper._rec(instruction_interventions=given))

        assert "**Instructed after admission**: `mrec_t` revision 2, `mrec_w` withdrawn" in out
        assert "this roll is not counted" in out

    @pytest.mark.parametrize(
        ("earlier", "pinned"),
        [
            ([], [{"record_id": "mrec_a", "revision": 1}]),
            ([{"record_id": "mrec_a", "revision": 1}], [{"record_id": "mrec_a", "revision": 1}]),
        ],
        ids=["no-earlier-roll", "the-same-set"],
    )
    def test_no_change_is_flagged_without_an_earlier_roll_or_with_the_same_set(
        self, driver, tmp_path, monkeypatch, earlier, pinned
    ):
        """Bug caught: a set's first counted roll flagged against nothing, or an unchanged set
        flagged, so the flag stops meaning a moved input."""
        import json

        cfg = self._cfg(driver, tmp_path, monkeypatch)
        if earlier:
            (cfg.records_path / "roll-01-x.json").write_text(
                json.dumps({"launched_at": "a", "pinned_instructions": earlier})
            )

        assert driver.instruction_set_change(cfg, pinned) is None


class TestAnOperatorLeaseWhileARollRanIsAnIntervention:
    """SIP-0109 §24dw (#2287, part 2); the 2.8 plan: "Taking the lease during the counted run is
    an intervention, recorded under the pre-registration"."""

    @pytest.mark.parametrize(
        ("has_log", "rows", "read"),
        [
            (
                "t",
                "7|ada|2026-11-15T09:10:00Z|1800\n9|ada|2026-11-15T09:50:00Z|600",
                [
                    {"seq": 7, "by": "ada", "at": "2026-11-15T09:10:00Z", "expires_in_s": 1800},
                    {"seq": 9, "by": "ada", "at": "2026-11-15T09:50:00Z", "expires_in_s": 600},
                ],
            ),
            ("t", "", []),
            ("f", "unread", []),
        ],
        ids=["two leases in the window", "none", "a deploy from before migration 2005"],
    )
    def test_the_leases_taken_in_the_cycles_window_are_read(
        self, driver, monkeypatch, has_log, rows, read
    ):
        """Bugs caught: a lease outside the window, a refused acquire or a release read as one;
        a deploy with no lease log failing the record, or reading as leased."""
        asked: list[str] = []

        def psql(query: str) -> str:
            asked.append(query)
            return has_log if "to_regclass" in query else rows

        monkeypatch.setattr(driver, "psql", psql)

        assert driver.operator_leases("2026-11-15T09:00:00Z", "2026-11-15T10:00:00Z") == read
        if has_log == "t":
            window = asked[-1]
            assert "operation = 'acquire' and outcome = 'applied'" in window
            assert ">= '2026-11-15T09:00:00Z'" in window and "<= '2026-11-15T10:00:00Z'" in window
        else:
            assert len(asked) == 1

    def test_the_record_says_the_roll_isnt_counted_and_names_each_lease(self, driver, tmp_path):
        """Bug caught: a roll an operator took the box beside rendering as any other, so a
        counted result carries an intervention no reader sees."""
        base = TestTheRecordNamesTheDeployItObserved()
        cfg = base._cfg(driver, tmp_path)
        leased = base._rec(
            operator_leases=[
                {"seq": 7, "by": "ada", "at": "2026-11-15T09:10:00Z", "expires_in_s": 1800}
            ]
        )

        out = driver.render(cfg, "roll 1", leased)
        clean = driver.render(cfg, "roll 1", base._rec())

        assert (
            "- **The operator took the box while it ran**: lease row 7 by ada at "
            "2026-11-15T09:10:00Z for 1800s. An operator's lease beside a counted roll is an "
            "intervention, recorded under the pre-registration (SIP-0109 §24dw): this roll is "
            "not counted."
        ) in out
        assert "The operator took the box" not in clean


def test_a_roll_the_operator_took_the_box_beside_is_recorded_as_not_counted(
    driver, tmp_path, monkeypatch
):
    """§24dw (#2287, part 2). Wiring, entered at ``_run_cycle``, the call that drives a roll and
    writes its record. Bug caught: an operator's lease taken while a roll sat at a gate (a paused
    run doesn't refuse the acquire) recorded as an ordinary roll; or read over a window other
    than the cycle's own, from its launch to its record."""
    cfg = TestACountedRollRecordsTheInstructionsItPinned()._cfg(driver, tmp_path, monkeypatch)
    snapshot = _psql_answering({"instructions": []})
    asked: list[str] = []

    def psql(q: str) -> str:
        if "to_regclass('public.box_lease_log')" in q:
            return "t"
        if "from box_lease_log" in q:
            asked.append(q)
            return "4|ada|2026-11-15T09:10:00Z|1800"
        return snapshot(q)

    times = iter(["2026-11-15T09:00:00Z", "2026-11-15T11:00:00Z"])
    captured: dict = {}
    monkeypatch.setattr(driver, "log_since", lambda *_a, **_k: next(times))
    monkeypatch.setattr(driver, "launch", lambda *a, **k: ("cyc_1", "run_1", "hash"))
    monkeypatch.setattr(driver, "drive", lambda *a, **k: None)
    monkeypatch.setattr(
        driver,
        "collect",
        lambda *a, **k: {"impl_run_id": "run_1", "squad_profile_snapshot_ref": "s"},
    )
    monkeypatch.setattr(driver, "psql", psql)
    monkeypatch.setattr(driver, "completed_framing_run", lambda *a, **k: None)
    for name in ("static_checks", "ledger_checks", "loop_texture", "typed_checks_by_check"):
        monkeypatch.setattr(driver, name, lambda *a, **k: {})
    monkeypatch.setattr(driver, "loaded_check_evidence", lambda *a, **k: {})
    monkeypatch.setattr(driver, "boot_audit", lambda *a, **k: {"ran": False})
    monkeypatch.setattr(driver, "cycle_log_until", lambda *a, **k: "t1")
    monkeypatch.setattr(driver, "render", lambda *a, **k: "")
    monkeypatch.setattr(driver, "_write_record", lambda _c, _s, rec, _md: captured.update(rec))

    driver._run_cycle(
        cfg, "nextjs_ts", "notes", title="t", stem="roll-03", assert_hash=False, identity={}
    )

    assert captured["operator_leases"] == [
        {"seq": 4, "by": "ada", "at": "2026-11-15T09:10:00Z", "expires_in_s": 1800}
    ]
    [window] = asked
    assert ">= '2026-11-15T09:00:00Z' and committed_at <= '2026-11-15T11:00:00Z'" in window


@pytest.mark.parametrize(
    ("rec", "reached"),
    [
        ({"verdict": "blocked_unverified", "correction_rounds": 0}, True),
        ({"verdict": "rejected", "correction_rounds": 0}, False),
        ({"verdict": "blocked_unverified", "correction_rounds": 1}, False),
        ({}, None),
    ],
    ids=["row 8's input", "a spec met the throw (row 12)", "a correction stood in", "no verdict"],
)
def test_the_client_stops_readout_is_row_8s_input_and_nothing_else(driver, rec, reached):
    """#3222. Bug caught: a cycle a spec failed (routed row 12) or one an in-run correction
    repaired reading as the row-8 diagnostic's seam reached."""
    _, _, read = driver.SEAM_READOUTS["luau_client_throws_at_start"]

    assert read(rec)[0] is reached


@pytest.mark.parametrize(
    ("rec", "reached"),
    [
        ({"verdict": "blocked_unverified", "correction_rounds": 0}, True),
        ({"verdict": "blocked_unverified", "correction_rounds": 1}, False),
        ({"verdict": "accepted", "correction_rounds": 1}, False),
        ({}, None),
    ],
    ids=[
        "unread, nothing spent",
        "a correction was spent on it",
        "repaired and accepted",
        "no verdict",
    ],
)
def test_the_client_stalls_readout_is_an_unread_candidate_with_no_correction(driver, rec, reached):
    """#3284. Bug caught: a stalled candidate the run repaired anyway (a correction spent on a
    failure nothing attributed) reading as case 10's seam reached."""
    _, _, read = driver.SEAM_READOUTS["luau_client_stalls_at_start"]

    assert read(rec)[0] is reached


@pytest.mark.parametrize(
    ("frozen", "running", "says"),
    [
        ("", "none", None),
        (
            "candidates/qwen27b-nvfp4-parallel2.yaml",
            "candidates/qwen27b-nvfp4-parallel2.yaml",
            None,
        ),
        ("", "candidates/qwen27b-nvfp4-parallel2.yaml", "no frozen_engine in the set config"),
        ("qwen27b-nvfp4.yaml", "candidates/qwen27b-nvfp4-parallel2.yaml", "ENGINE CHANGED"),
    ],
    ids=[
        "no-engine-none-named",
        "the-frozen-recipe-serves",
        "an-engine-the-set-doesnt-name",
        "another-recipe-serves",
    ],
)
def test_a_counting_set_is_frozen_on_the_recipe_the_engine_serves(driver, frozen, running, says):
    """#3340. Bug caught: a counting roll launched while TensorFold served another recipe than
    the set's, which the image ids can't show (production's two recipes share one image)."""
    from types import SimpleNamespace

    cfg = SimpleNamespace(frozen_engine=frozen)

    problems = driver.engine_problems(cfg, running)

    assert (problems == []) == (says is None)
    if says is not None:
        assert says in problems[0]
