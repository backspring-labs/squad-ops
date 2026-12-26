"""
SquadOps CLI entry point (SIP-0065 §6.1).

Typer app with global flags stored in ctx.obj (D7).
Entry point: squadops.cli.main:app (via console_scripts).
"""

from __future__ import annotations

import sys
from pathlib import Path

import typer

# Load project .env before any command reads os.environ (e.g. SQUADOPS_REALM).
# Skip during test runs to avoid polluting the test environment.
if "pytest" not in sys.modules:
    from dotenv import load_dotenv

    _repo_root = Path(__file__).resolve().parents[3]
    load_dotenv(_repo_root / ".env", override=False)

from squadops import __version__
from squadops.cli.commands.agent import app as agent_app
from squadops.cli.commands.artifacts import artifacts_app, baseline_app
from squadops.cli.commands.assignment import app as assignment_app
from squadops.cli.commands.auth import auth_app, login, logout
from squadops.cli.commands.bootstrap import bootstrap
from squadops.cli.commands.box import app as box_app
from squadops.cli.commands.campaigns import app as campaigns_app
from squadops.cli.commands.cycles import app as cycles_app
from squadops.cli.commands.deploys import app as deploys_app
from squadops.cli.commands.doctor import doctor
from squadops.cli.commands.goals import app as goals_app
from squadops.cli.commands.instructions import app as instructions_app
from squadops.cli.commands.lessons import app as lessons_app
from squadops.cli.commands.meta import app as meta_app
from squadops.cli.commands.models import app as models_app
from squadops.cli.commands.profiles import app as profiles_app
from squadops.cli.commands.projects import app as projects_app
from squadops.cli.commands.release_files import app as release_files_app
from squadops.cli.commands.request_profiles import app as request_profiles_app
from squadops.cli.commands.runs import app as runs_app
from squadops.cli.commands.scenarios import app as scenarios_app
from squadops.cli.commands.snapshots import app as snapshots_app
from squadops.cli.commands.workers import app as workers_app

app = typer.Typer(
    name="squadops",
    help="SquadOps CLI for cycle execution management (SIP-0065)",
)


def _version_callback(value: bool) -> None:
    """Print version and exit when --version is passed."""
    if value:
        typer.echo(f"squadops {__version__}")
        raise typer.Exit()


def _validate_format(value: str) -> str:
    if value not in ("table", "json"):
        raise typer.BadParameter(f"Must be 'table' or 'json', got {value!r}")
    return value


@app.callback()
def main(
    ctx: typer.Context,
    version: bool = typer.Option(
        False,
        "--version",
        "-V",
        callback=_version_callback,
        is_eager=True,
        help="Show CLI version and exit.",
    ),
    format: str = typer.Option(
        "table",
        "--format",
        "-o",
        callback=_validate_format,
        help="Output format: table|json",
    ),
    json_flag: bool = typer.Option(False, "--json", help="Shorthand for -o json"),
    quiet: bool = typer.Option(False, "--quiet", "-q", help="Minimal output for scripting"),
):
    """SquadOps CLI — operate the SIP-0064 cycle execution API."""
    ctx.ensure_object(dict)
    ctx.obj["format"] = "json" if json_flag else format  # D7: --json wins
    ctx.obj["quiet"] = quiet


# Register status as a root command (index 1 = status in meta.py)
app.command("status")(meta_app.registered_commands[1].callback)

# Register login/logout/doctor as root commands
app.command("login")(login)
app.command("logout")(logout)
app.command("doctor")(doctor)
app.command("bootstrap")(bootstrap)

# Register command groups
app.add_typer(projects_app, name="projects")
app.add_typer(goals_app, name="goals")  # SIP-0115 §8.2: a Project's goal set
app.add_typer(cycles_app, name="cycles")
app.add_typer(runs_app, name="runs")
app.add_typer(campaigns_app, name="campaigns")  # SIP-0109 §13
app.add_typer(profiles_app, name="squad-profiles")
app.add_typer(artifacts_app, name="artifacts")
app.add_typer(baseline_app, name="baseline")
app.add_typer(auth_app, name="auth")
app.add_typer(request_profiles_app, name="request-profiles")  # SIP-0074
app.add_typer(models_app, name="models")  # SIP-0074
app.add_typer(agent_app, name="agent")  # SIP-0089
app.add_typer(assignment_app, name="assignment")  # SIP-0089 §2.7
app.add_typer(lessons_app, name="lessons")  # SIP-0110 §0.6: Cross-Cycle Memory's lessons
app.add_typer(snapshots_app, name="snapshots")  # Appendix A §3.7: a unit's snapshot, re-bound
app.add_typer(instructions_app, name="instructions")  # Appendix A §3.5: task instructions
app.add_typer(scenarios_app, name="scenarios")  # SIP-0113 §4.1: held-out scenario suites
app.add_typer(workers_app, name="workers")  # #3047: the worker registry, read
app.add_typer(box_app, name="box")  # SIP-0109 §24dw (#2287): the operator's lease on the box
app.add_typer(deploys_app, name="deploys")  # SIP-0119: the deploy service, apart from the API
app.add_typer(
    release_files_app, name="release-files"
)  # SIP-0119 §6.5: a release's records, scanned


if __name__ == "__main__":
    # #3122: `python -m squadops.cli.main` is the same command as `squadops`. bootstrap.sh runs
    # its closing doctor this way, and without this it imported the app and exited 0, unread.
    app()
