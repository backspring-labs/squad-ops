"""What decides a verification (SIP-0119 §3.6): the baseline, judged from readings.

It is this service's own code, from a checkout that moves only by the owner's hand. The candidate's
own checks never decide it, and it runs nothing the candidate wrote.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import Any

from squadops.campaigns.box import LeaseHolder
from squadops.deploy.models import DeployRecord, RecordKind
from squadops.deploy.readings import FileReading, HeldBy, RuntimeDeploy, Service


@dataclass(frozen=True)
class BaselineReadings:
    services: Mapping[str, Service]
    files: Mapping[str, FileReading]
    applied: tuple[str, ...]
    commit_migrations: Collection[str]
    runtime: RuntimeDeploy
    agents: Mapping[str, str | None]
    held_by: HeldBy | None


#: The shortest revision label taken as naming a commit: what ``git rev-parse --short`` gives.
_SHORTEST_LABEL = 7


def names(label: str | None, revision: str) -> bool:
    """Whether a label, in full or shortened, names exactly this commit. ``-dirty`` never does."""
    return label is not None and len(label) >= _SHORTEST_LABEL and revision.startswith(label)


def _row(reading: str, wrong: Collection[str], said: str) -> dict[str, Any]:
    return {"reading": reading, "ok": not wrong, "said": "; ".join(sorted(wrong)) or said}


def judge(record: DeployRecord, r: BaselineReadings) -> list[dict[str, Any]]:
    """Each reading with whether it holds. A verification matches when every one does."""
    revision = record.revision
    rows = []

    wrong = [f"{name} doesn't run" for name in record.images if name not in r.services]
    for name, service in r.services.items():
        if record.images.get(name) != service.image_id:
            wrong.append(f"{name} runs another image than the record's")
        if service.revision is not None and not names(service.revision, revision):
            wrong.append(f"{name} is labelled {service.revision}")
    built = [s for s in r.services.values() if s.revision is not None]
    if not built:
        wrong.append("no image names a revision")
    rows.append(
        _row("images", wrong, f"{len(r.services)} services on the record's images, {len(built)} "
             f"of them labelled {revision[:9]}")
    )  # fmt: skip

    wrong = [f"{name} wasn't read" for name in {s.name for s in built} - set(r.files)]
    for name, files in r.files.items():
        if not files.read:
            wrong.append(f"{name}: no framework file was found")
        for what, listed in (
            ("differs from the commit", files.differs),
            ("is missing", files.missing),
            ("is in no commit", files.unknown),
        ):
            if listed:
                more = f" and {len(listed) - 5} more" if len(listed) > 5 else ""
                wrong.append(f"{name}: {', '.join(listed[:5])}{more} {what}")
    rows.append(
        _row("files", wrong, f"{sum(f.read for f in r.files.values())} files in {len(r.files)} "
             "containers are the commit's")
    )  # fmt: skip

    ours, applied = set(r.commit_migrations), set(r.applied)
    before = set() if record.kind is RecordKind.FOUND else set(record.migrations_before)
    wrong = [f"{name} isn't applied" for name in ours - applied]
    wrong += [f"{name} is applied and in no file of the commit" for name in applied - ours - before]
    rows.append(_row("migrations", wrong, f"the commit's {len(ours)} migrations are applied"))

    wrong = [f"{s.name}: {s.says()}" for s in r.services.values() if not s.well]
    if not names(r.runtime.revision, revision) and r.runtime.revision != revision:
        wrong.append(f"/health/deploy names {r.runtime.revision}")
    wrong += [
        f"/health/agents gives {agent} as {label}"
        for agent, label in r.agents.items()
        if not names(label, revision)
    ]
    if not r.agents:
        wrong.append("/health/agents names no agent")
    rows.append(
        _row("health", wrong, f"{len(r.services)} services are well, and the runtime and "
             f"{len(r.agents)} agents name the revision")
    )  # fmt: skip

    if record.kind is not RecordKind.FOUND:
        held = (r.held_by.holder, r.held_by.deploy_id) if r.held_by else None
        wrong = (
            [] if held == (LeaseHolder.DEPLOY, record.record_id) else [f"the box is held by {held}"]
        )
        rows.append(_row("launches", wrong, "the box is held by this record, so nothing launches"))
    return rows
