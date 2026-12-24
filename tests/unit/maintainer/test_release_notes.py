"""Tests for the release-notes extractor (#1061).

What bug would these catch? A release published with the wrong body, an empty
body, or the wrong version's content — none of which is visible until after the
Release is public, because the workflow runs on a tag push with no review step.
The extractor is the only thing standing between a heading-format change and a
silently wrong public artifact.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location(
    "release_notes", REPO_ROOT / "scripts" / "maintainer" / "release_notes.py"
)
release_notes = importlib.util.module_from_spec(_spec)
sys.modules["release_notes"] = release_notes
_spec.loader.exec_module(release_notes)

_pkg_spec = importlib.util.spec_from_file_location(
    "build_release_package", REPO_ROOT / "scripts" / "maintainer" / "build_release_package.py"
)
build_release_package = importlib.util.module_from_spec(_pkg_spec)
sys.modules["build_release_package"] = build_release_package
_pkg_spec.loader.exec_module(build_release_package)

CHANGELOG = """# Changelog

## [Unreleased]

Work in flight.

## [1.6.1] — 2026-08-22

Patch line body.

- item one
- item two

## [1.6.0] - 2026-08-21

Authorship body, hyphen-dashed heading.

## [1.5.0] — 2026-08-07

Older body.
"""

ROADMAP = """# Roadmap

### v1.6.1 (2026-08-22) — Current — the correction-loop patch line
### v1.6.0 (2026-08-21) — the Authorship release
### v1.4.9 (2026-01-01) —
"""


class TestChangelogBody:
    def test_extracts_only_the_requested_version(self):
        body = release_notes.changelog_body("1.6.1", CHANGELOG)
        assert body.startswith("Patch line body.")
        assert "item two" in body
        # the next section must not bleed in — the failure that would ship one
        # release carrying the previous release's notes
        assert "Authorship body" not in body
        assert "## [1.6.0]" not in body

    def test_handles_both_dash_styles(self):
        """The file's history contains em-dash and hyphen headings; both must parse."""
        assert release_notes.changelog_body("1.6.0", CHANGELOG).startswith("Authorship body")

    def test_last_section_runs_to_end_of_file(self):
        assert release_notes.changelog_body("1.5.0", CHANGELOG) == "Older body."

    def test_unreleased_is_not_matched_as_a_version(self):
        with pytest.raises(release_notes.NotFound):
            release_notes.changelog_body("Unreleased", CHANGELOG)

    def test_missing_version_raises_rather_than_returning_empty(self):
        with pytest.raises(release_notes.NotFound, match="no section for 9.9.9"):
            release_notes.changelog_body("9.9.9", CHANGELOG)

    def test_empty_section_raises(self):
        text = "## [2.0.0] — 2026-09-01\n\n## [1.9.9] — 2026-08-01\n\nbody\n"
        with pytest.raises(release_notes.NotFound, match="is empty"):
            release_notes.changelog_body("2.0.0", text)


class TestReleaseTitle:
    def test_uses_the_roadmap_name(self):
        assert release_notes.release_title("1.6.0", ROADMAP) == "v1.6.0 — the Authorship release"

    def test_strips_the_transient_current_marker(self):
        """'Current' moves every release; it is not part of the release's name."""
        assert release_notes.release_title("1.6.1", ROADMAP) == (
            "v1.6.1 — the correction-loop patch line"
        )

    def test_falls_back_to_bare_version_when_roadmap_is_silent(self):
        assert release_notes.release_title("1.2.3", ROADMAP) == "v1.2.3"

    def test_empty_roadmap_name_falls_back(self):
        assert release_notes.release_title("1.4.9", ROADMAP) == "v1.4.9"


class TestAgainstTheRealFiles:
    """The extractor must work on this repo's actual CHANGELOG and ROADMAP —
    a fixture that drifts from the real file shape proves nothing."""

    def test_current_version_resolves(self):
        import re

        pyproject = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
        version = re.search(r'^version = "([^"]+)"', pyproject, re.MULTILINE).group(1)
        body = release_notes.changelog_body(
            version, (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        )
        title = release_notes.release_title(
            version, (REPO_ROOT / "docs" / "ROADMAP.md").read_text(encoding="utf-8")
        )
        assert body.strip()
        assert title.startswith(f"v{version}")


class TestCycleEvidenceCapture:
    """#1076: the capture must not report success while capturing nothing.

    `cycle_evidence`'s docstring promised that "an unreachable API and a cycle that
    genuinely produced nothing must not look the same later". It did not keep that
    promise, and the failure was invisible in exactly the way the promise warns about:
    the guard caught only `JSONDecodeError`, so `{"detail": "Not Found"}` — perfectly
    valid JSON — was recorded as `captured: True` with every field null.

    That is what hid three other defects (wrong route, no auth header, wrong roll-up
    field name) for as long as the script existed. These tests are on the disclosure,
    because the disclosure is what makes the rest findable.
    """

    @staticmethod
    def _capture(monkeypatch, payload: str):
        brp = build_release_package

        monkeypatch.setattr(brp, "run", lambda *a, **k: payload)
        monkeypatch.setattr(brp, "_bearer_token", lambda: "tok")
        return brp.cycle_evidence(["cyc_1"], "http://api", "proj")[0]

    def test_a_json_error_body_is_recorded_as_absent_not_captured(self, monkeypatch):
        """The bug, exactly. A 404's JSON body must never read as a captured cycle."""
        got = self._capture(monkeypatch, '{"detail": "Not Found"}')
        assert got["captured"] is False
        assert "Not Found" in got["reason"]

    def test_unparseable_output_is_absent_with_its_reason(self, monkeypatch):
        got = self._capture(monkeypatch, "curl: (7) connection refused")
        assert got["captured"] is False
        assert "did not answer" in got["reason"]

    def test_a_cycle_with_no_rollup_is_absent_not_a_null_verdict(self, monkeypatch):
        """A real cycle that never produced a roll-up is genuinely absent evidence —
        recording it as captured-with-nulls is the same lie in a different shape."""
        got = self._capture(monkeypatch, '{"status": "completed", "cycle_outcome": null}')
        assert got["captured"] is False
        assert "no verification roll-up" in got["reason"]

    def test_a_real_rollup_is_captured_from_cycle_outcome(self, monkeypatch):
        """Reads `cycle_outcome`, the field the API actually returns — the script read
        `outcome`, which is always absent, so every capture was empty."""
        payload = (
            '{"status": "completed", "runs": [1, 2],'
            ' "cycle_outcome": {"verdict": "accepted", "run_count": 4,'
            ' "verified": ["b", "a", "a"], "failed": [], "required_unmet": [],'
            ' "unverified": [{"check_id": "x"}]}}'
        )
        got = self._capture(monkeypatch, payload)
        assert got["captured"] is True
        assert got["verdict"] == "accepted"
        assert got["run_count"] == 4
        assert got["verified"] == ["a", "b"]
        assert got["unverified"] == ["x"]

    def test_the_request_is_project_scoped_and_authorized(self, tmp_path, monkeypatch):
        """The route is `/api/v1/projects/{project}/cycles/{id}` and the API rejects an
        unauthenticated call — the script used the unscoped path and sent no header, so
        every capture 404'd before any field mapping mattered. Read at curl itself: the header
        goes in on its input, never as an argument `ps` shows (#3770)."""
        brp = build_release_package
        curl = tmp_path / "curl"
        curl.write_text(
            f"""#!/bin/sh
printf '%s\\n' "$@" > "{tmp_path}/arguments"
cat > "{tmp_path}/input"
echo '{{"cycle_outcome": {{"verdict": "accepted", "run_count": 1}}}}'
"""
        )
        curl.chmod(0o755)
        monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
        monkeypatch.setattr(brp, "_bearer_token", lambda: "tok-123")

        got = brp.cycle_evidence(["cyc_1"], "http://api", "proj")[0]

        assert (got["captured"], got["verdict"]) == (True, "accepted")
        arguments = (tmp_path / "arguments").read_text().splitlines()
        assert "http://api/api/v1/projects/proj/cycles/cyc_1" in arguments
        assert arguments[arguments.index("-H") + 1] == "@-"
        assert (tmp_path / "input").read_text() == "Authorization: Bearer tok-123\n"
        assert "tok-123" not in "".join(arguments)

    def test_a_missing_token_says_so_in_the_reason(self, monkeypatch):
        """The maintainer needs to know WHICH failure this was — a token that could not be
        obtained and a genuinely absent cycle want different responses."""
        brp = build_release_package

        monkeypatch.setattr(brp, "run", lambda *a, **k: '{"detail": "Missing header"}')
        monkeypatch.setattr(brp, "_bearer_token", lambda: "")
        got = brp.cycle_evidence(["cyc_1"], "http://api", "proj")[0]
        assert got["captured"] is False
        assert "no token" in got["reason"]


class TestTokenResolution:
    """The capture obtains a current token itself, through the CLI's own resolution.

    At the 1.7.5 cut a login taken at the start and a capture an hour later wrote all 16
    rows "Not captured — Invalid or expired token": `_bearer_token` read the CLI's cached
    token raw, while the CLI's `resolve_token` would have refreshed it. These tests enter at
    `cycle_evidence`, the capture's caller, with the real token store (under a temporary
    XDG_CONFIG_HOME) and the real resolution; only the network refresh and the CLI login
    subprocess are stubbed.
    """

    ROLLUP = '{"cycle_outcome": {"verdict": "accepted", "run_count": 1}}'

    @staticmethod
    def _token(access: str, *, expires_in: float):
        import time

        from squadops.cli.auth import CachedToken

        return CachedToken(
            access_token=access,
            refresh_token="refresh-1",
            expires_at=time.time() + expires_in,
            token_endpoint="http://keycloak/token",
            client_id="squadops-cli",
            grant_type="password",
        )

    @pytest.fixture
    def env(self, monkeypatch, tmp_path):
        """An isolated CLI config and token store, a fake console script beside a fake
        interpreter, and a `run` that records every command and answers the API call."""
        import squadops.cli.auth as auth

        brp = build_release_package
        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
        monkeypatch.delenv("SQUADOPS_TOKEN", raising=False)
        # #2079: the login reads the deploy's own admin password, and skips without one.
        monkeypatch.setenv("SQUADOPS_DRIVER_PASSWORD", "test-password")
        (tmp_path / "bin").mkdir()
        (tmp_path / "bin" / "squadops").write_text("")
        monkeypatch.setattr(brp.sys, "executable", str(tmp_path / "bin" / "python"))

        calls: dict = {"logins": [], "api": [], "on_login": None}

        def _fake_run(*args, **kwargs):
            if args[1:2] == ("login",):
                calls["logins"].append((args, kwargs.get("env")))
                if calls["on_login"]:
                    auth.save_token(calls["on_login"])
                return ""
            calls["api"].append(kwargs["stdin"])
            return self.ROLLUP

        monkeypatch.setattr(brp, "run", _fake_run)
        return calls, auth

    def test_an_expired_cached_token_is_refreshed_before_the_request(self, env, monkeypatch):
        """The 1.7.5 bug: the stale token went out and every row read "Not captured"."""
        calls, auth = env
        auth.save_token(self._token("stale", expires_in=-3600))
        monkeypatch.setattr(
            "squadops.cli.config.refresh_access_token",
            lambda t: self._token("fresh", expires_in=300),
        )

        got = build_release_package.cycle_evidence(["cyc_1"], "http://api", "proj")[0]

        assert got["captured"] is True
        assert calls["api"] == ["Authorization: Bearer fresh\n"]
        assert calls["logins"] == []
        assert auth.load_cached_token().access_token == "fresh"

    def test_when_the_refresh_fails_it_logs_in_once_without_a_prompt(self, env, monkeypatch):
        """A refresh token that has expired too must not end the capture: one
        non-interactive login with the driver's credentials, never `--keycloak-url`."""
        calls, auth = env
        auth.save_token(self._token("stale", expires_in=-3600))
        monkeypatch.setattr("squadops.cli.config.refresh_access_token", lambda t: None)
        monkeypatch.setenv("SQUADOPS_DRIVER_USER", "maint")
        monkeypatch.setenv("SQUADOPS_DRIVER_PASSWORD", "pw-1")
        calls["on_login"] = self._token("logged-in", expires_in=300)

        got = build_release_package.cycle_evidence(["cyc_1"], "http://api", "proj")[0]

        assert got["captured"] is True
        assert len(calls["logins"]) == 1
        # #2291: the password through the environment, never an argument `ps` shows.
        assert calls["logins"][0] == (
            (calls["logins"][0][0][0], "login", "-u", "maint"),
            {"SQUADOPS_PASSWORD": "pw-1"},
        )
        assert calls["api"] == ["Authorization: Bearer logged-in\n"]

    def test_a_valid_token_is_used_as_is(self, env, monkeypatch):
        """No refresh and no login when the cached token is current: a capture must not
        replace a maintainer's session it did not need to touch."""
        calls, auth = env
        auth.save_token(self._token("current", expires_in=3600))

        def _no_refresh(token):
            raise AssertionError("refreshed a current token")

        monkeypatch.setattr("squadops.cli.config.refresh_access_token", _no_refresh)

        build_release_package.cycle_evidence(["cyc_1"], "http://api", "proj")

        assert calls["api"] == ["Authorization: Bearer current\n"]
        assert calls["logins"] == []

    def test_when_no_token_can_be_obtained_the_request_goes_without_one(self, env):
        """No cache and a login that stores nothing: the request carries no header, and
        the capture degrades to the disclosed absence rather than failing the package."""
        calls, _ = env

        assert build_release_package._bearer_token() == ""
        assert len(calls["logins"]) == 1

        build_release_package.cycle_evidence(["cyc_1"], "http://api", "proj")
        assert calls["api"] == [""]

    def test_a_deploy_with_no_admin_password_is_not_logged_in_with_a_committed_one(
        self, env, monkeypatch
    ):
        """#2079. Bug caught: the capture falling back to the password every realm file used to
        commit, so it signs in to any deploy that still holds it."""
        calls, _ = env
        monkeypatch.delenv("SQUADOPS_DRIVER_PASSWORD")
        monkeypatch.setattr(build_release_package, "REPO_ROOT", Path("/nonexistent"))

        build_release_package._login()

        assert calls["logins"] == []


class TestCycleRoles:
    """A captured cycle says what it WAS to the release. The v1.7.3 package first shipped one
    counted roll and would have listed a fault-injected diagnostic's ``rejected`` beside the
    counted rolls with nothing to tell them apart; a reader of the site would have read a
    diagnostic that did its job as a failed roll."""

    def test_a_role_is_parsed_from_the_cycle_argument_and_a_bare_id_carries_none(self):
        brp = build_release_package
        assert brp.parse_cycle_arg("cyc_1:diagnostic") == ("cyc_1", "diagnostic")
        assert brp.parse_cycle_arg("cyc_1") == ("cyc_1", None)

    def test_an_unknown_role_is_refused_naming_the_vocabulary(self):
        with pytest.raises(SystemExit, match="unknown role 'bogus'; one of counted, shakeout"):
            build_release_package.parse_cycle_arg("cyc_1:bogus")

    def test_the_role_rides_the_evidence_and_the_page_says_what_a_diagnostic_is(self, monkeypatch):
        brp = build_release_package
        body = (
            '{"status": "completed", "runs": [1, 2], "cycle_outcome": {"verdict": "rejected", '
            '"verified": [], "failed": ["tests_pass"], "required_unmet": [], "unverified": []}}'
        )
        monkeypatch.setattr(brp, "run", lambda *a, **k: body)
        monkeypatch.setattr(brp, "_bearer_token", lambda: "tok")
        cycles = brp.cycle_evidence(
            ["cyc_d", "cyc_c"], "http://api", "proj", {"cyc_d": "diagnostic"}
        )
        assert cycles[0]["role"] == "diagnostic"
        assert "role" not in cycles[1]
        page = brp.render(
            "1.7.3",
            "v1.7.3",
            {
                "date": "2026-09-07",
                "narrative": "",
                "pull_requests": [],
                "sip_moves": [],
                "cycles": cycles,
                "screenshots": [],
            },
        )
        assert "**Role:** diagnostic — fault-injected, non-counting" in page
        assert brp.cycle_count_line(cycles) == "2 cycles (1 diagnostic)"

    @pytest.mark.parametrize(
        "status, verdict, shown, warned",
        [
            ("failed", "accepted", " · **Cycle status:** `failed`", True),
            ("failed", "blocked_unverified", " · **Cycle status:** `failed`", False),
            ("completed", "accepted", "", False),
        ],
        ids=["failed-but-rolled-up-accepted", "failed-and-blocked", "completed"],
    )
    def test_a_cycle_that_did_not_complete_says_so_beside_its_verdict(
        self, monkeypatch, status, verdict, shown, warned
    ):
        """Bug caught (#2384): the v2.3.0 cut's failed counted roll, `cyc_ce31b502b82c`, whose
        implementation run failed, rolled up `accepted`, and the page would have printed that
        word alone for a counted roll the release's own record says failed."""
        brp = build_release_package
        body = (
            f'{{"status": "{status}", "runs": [1, 2], "cycle_outcome": {{"verdict": "{verdict}", '
            '"verified": ["tests_pass"], "failed": [], "required_unmet": [], "unverified": []}}'
        )
        monkeypatch.setattr(brp, "run", lambda *a, **k: body)
        monkeypatch.setattr(brp, "_bearer_token", lambda: "tok")
        cycles = brp.cycle_evidence(["cyc_x"], "http://api", "proj", {"cyc_x": "counted"})
        page = brp.render(
            "2.3.0",
            "v2.3.0",
            {
                "date": "2026-10-16",
                "narrative": "",
                "pull_requests": [],
                "sip_moves": [],
                "cycles": cycles,
                "screenshots": [],
            },
        )
        assert f"**Verdict:** `{verdict}`{shown} · **Runs:** 2 · **Role:** counted" in page
        assert ("The roll-up and the cycle disagree" in page) is warned

    def test_an_absent_cycle_keeps_its_role(self, monkeypatch):
        brp = build_release_package
        monkeypatch.setattr(brp, "run", lambda *a, **k: '{"detail": "Not Found"}')
        monkeypatch.setattr(brp, "_bearer_token", lambda: "tok")
        got = brp.cycle_evidence(["cyc_v"], "http://api", "proj", {"cyc_v": "void"})[0]
        assert got["captured"] is False and got["role"] == "void"


class TestSipTransitionsAreTheFrontmattersNotThePaths:
    """#1369: the v1.7.3 package reported three `new → implemented` moves for SIPs that were
    amended in place under `sips/implemented/`, and listed PR #1328 twice because a
    "merge main" commit's subject mentioned it."""

    _FM = "---\nsip_uid: {uid}\nsip_number: 58\ntitle: T\nstatus: {status}\n---\n\n# body\n"

    def _fake_run(self, diff_lines, shows):
        def run(*args, check=True):
            if args[:3] == ("git", "diff", "--name-status"):
                return "\n".join(diff_lines)
            if args[:2] == ("git", "show"):
                return shows.get(args[2], "")
            raise AssertionError(f"unexpected command {args}")

        return run

    def test_an_edit_under_a_status_directory_with_the_status_unchanged_is_an_amendment(
        self, monkeypatch
    ):
        path = "sips/implemented/SIP-0058-Capability-Contracts-Reference-Workloads.md"
        fm = self._FM.format(uid="U58", status="implemented")
        monkeypatch.setattr(
            build_release_package,
            "run",
            self._fake_run([f"M\t{path}"], {f"v1.7.2:{path}": fm, f"v1.7.3:{path}": fm}),
        )
        assert build_release_package.sip_moves("v1.7.2", "v1.7.3") == []
        assert build_release_package.sip_amendments("v1.7.2", "v1.7.3") == [
            {"sip": "SIP-0058-Capability-Contracts-Reference-Workloads", "status": "implemented"}
        ]

    def test_a_promotion_is_one_move_paired_by_uid_across_the_rename(self, monkeypatch):
        old = "sips/proposed/SIP-Loop-Honesty.md"
        new = "sips/accepted/SIP-0110-Loop-Honesty.md"
        monkeypatch.setattr(
            build_release_package,
            "run",
            self._fake_run(
                [f"D\t{old}", f"A\t{new}"],
                {
                    f"v1:{old}": self._FM.format(uid="U110", status="proposed"),
                    f"v2:{new}": self._FM.format(uid="U110", status="accepted"),
                },
            ),
        )
        assert build_release_package.sip_moves("v1", "v2") == [
            {"sip": "SIP-0110-Loop-Honesty", "from": "proposed", "to": "accepted"}
        ]
        assert build_release_package.sip_amendments("v1", "v2") == []

    def test_a_status_change_without_a_path_move_is_still_a_move(self, monkeypatch):
        path = "sips/accepted/SIP-0110-Loop-Honesty.md"
        monkeypatch.setattr(
            build_release_package,
            "run",
            self._fake_run(
                [f"M\t{path}"],
                {
                    f"v1:{path}": self._FM.format(uid="U110", status="accepted"),
                    f"v2:{path}": self._FM.format(uid="U110", status="implemented"),
                },
            ),
        )
        assert build_release_package.sip_moves("v1", "v2") == [
            {"sip": "SIP-0110-Loop-Honesty", "from": "accepted", "to": "implemented"}
        ]

    def test_a_registry_edit_and_a_new_proposal_read_correctly(self, monkeypatch):
        new = "sips/proposed/SIP-New-Idea.md"
        monkeypatch.setattr(
            build_release_package,
            "run",
            self._fake_run(
                ["M\tsips/registry.yaml", f"A\t{new}"],
                {f"v2:{new}": self._FM.format(uid="U9", status="proposed")},
            ),
        )
        assert build_release_package.sip_moves("v1", "v2") == [
            {"sip": "SIP-New-Idea", "from": None, "to": "proposed"}
        ]

    def test_a_squash_merged_pr_is_named_by_its_trailing_number(self):
        """What bug would this catch? The one that shipped. The repository switched to
        squash merges during 1.7.4, `merged_prs` read only `Merge pull request #N`, and the
        v1.7.4 package went out listing 33 of its 58 PRs. The v1.7.5 preview read **0 of
        50** — an empty PR table and an empty `Closes` column on the release page."""
        subjects = [
            "chore(release): 1.7.4 — the recovery half (#1440)",
            "Merge pull request #1329 from backspring-labs/x",
            # The issue AND the PR: the trailing number is the PR.
            "refactor(runtime): the app is composed from a config value (#286) (#1478)",
        ]
        assert build_release_package.merged_pr_numbers(subjects) == ["1440", "1329", "1478"]

    def test_a_pr_number_that_is_not_at_the_end_does_not_name_a_landing(self):
        """A subject may mention a PR without being that PR landing (#1369 — the v1.7.3
        package listed #1328 twice). Anchoring to the trailing parenthesis is what keeps the
        squash shape from re-introducing exactly that duplicate."""
        subjects = [
            "merge main — the v1.7.2 release package (#1328), which the guard requires",
            "docs: mention (#999) in passing and end with prose",
        ]
        assert build_release_package.merged_pr_numbers(subjects) == []

    def test_only_github_merge_subjects_name_a_pr_and_each_once(self):
        subjects = [
            "Merge pull request #1329 from backspring-labs/x",
            "merge main — the v1.7.2 release package (#1328), which the guard requires",
            "Merge pull request #1328 from backspring-labs/docs/1-7-2-release-package",
            "Merge branch 'main' into feature/y",
        ]
        assert build_release_package.merged_pr_numbers(subjects) == ["1329", "1328"]

    def test_the_page_lists_amendments_apart_from_moves(self):
        page = build_release_package.render(
            "1.7.3",
            "v1.7.3",
            {
                "pull_requests": [],
                "sip_moves": [],
                "sip_amendments": [{"sip": "SIP-0058-X", "status": "implemented"}],
                "cycles": [],
                "screenshots": [],
                "changelog": "notes",
                "date": "2026-09-07",
                "narrative": "",
            },
        )
        assert "## Improvement proposals amended in place" in page
        assert "| SIP-0058-X | implemented |" in page
        assert "## Improvement proposals\n" not in page


@pytest.mark.parametrize(
    "reason", ["the recovery path.", "the recovery path", "the recovery path. "]
)
def test_the_showcase_reason_ends_with_one_period(reason):
    """Bug caught: v1.8.2's release page reads "corrected.." because the page appended a period
    to a reason that already ended with one."""
    import yaml

    package = yaml.safe_load(
        (REPO_ROOT / "site" / "content" / "releases" / "v1.8.2" / "package.yaml").read_text()
    )
    package["showcase"] = {"cycle_id": "cyc_x", "reason": reason, "role": "counted"}

    page = build_release_package.render("1.8.2", "v1.8.2", package)

    assert "Of cycle `cyc_x` (counted) — the recovery path.\n" in page
