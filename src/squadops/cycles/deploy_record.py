"""What a deploy put in service: each service's image, and the model weights it serves (#1720).

#80 stamps a cycle with the runtime API's own commit. That names one service. On 1.8.2's deploy
A′ the agents ran another commit's images while every cycle recorded the runtime's, and nothing
on record could show it; a model re-pulled under the same tag is the same blind spot for the
weights. A deploy record is the Helm-style answer: each deploy writes one numbered record of
exactly what it put in service, and a cycle references the record current when it was created.

The deploy step writes it, because only the host can read a container's image: the runtime API
has no Docker access, and a container cannot reliably read its own image ID.
``rebuild_and_deploy.sh`` gathers each service's image and revision label and hands them to
``python -m squadops.api.runtime.record_deploy``, run in the runtime image, which adds the model
digests and writes through ``DeployRegistryPort``.

Unknown stays unknown: a service whose image carries no revision label, and a model the provider
reports without a digest, record ``None``, never a guess.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum
from typing import Any


class DeployFactsError(ValueError):
    """The deploy step handed over facts the record cannot be built from."""


@dataclass(frozen=True)
class ServiceImage:
    """One service as the deploy left it running."""

    service: str
    image_id: str
    #: The image's ``org.opencontainers.image.revision`` label: #80's source hash, ``-dirty``
    #: from a modified tree, or ``None`` when the image carries none (not built by the script).
    revision: str | None


@dataclass(frozen=True)
class ModelWeights:
    """A model the deploy serves (a squad profile's or an agent's own), and the weights the provider
    served under that name."""

    model: str
    #: ``None`` when the provider does not report a digest, or does not serve the model at all.
    digest: str | None
    #: #2561: whether the deploy's provider listed the model, so a ``None`` digest says which of
    #: the two it is. ``None`` when the listing couldn't be read, and on records written before.
    served: bool | None = None


@dataclass(frozen=True)
class EngineIdentity:
    """The inference engine the deploy serves on, as it runs (SIP-0113 §10af, #3340): the
    effective configuration, read from the engine and not from a recipe's name."""

    engine: str
    #: The image the engine runs (its tag) and its id.
    image: str
    image_id: str
    #: The engine's whole command line, as the container runs it: TensorFold 0.6.6 reports no
    #: configuration of its own, so this is what it serves (checkpoint, window, drafter,
    #: ``--parallel``).
    command_line: tuple[str, ...]
    #: The recipe whose command line and image are exactly these, and its file's digest; ``None``
    #: when no recipe describes what runs.
    recipe: str | None
    recipe_sha256: str | None
    #: The ids the engine lists (``/v1/models``); empty when the listing couldn't be read.
    served_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class ProfileVersion:
    """A squad profile as the registry held it when the deploy was recorded (#3504)."""

    profile_id: str
    #: The registry's own count of the profile's edits, the file's changes it applied among them.
    version: int
    #: ``compute_profile_snapshot_hash``, which a cycle stores as ``squad_profile_snapshot_ref``.
    snapshot_ref: str


@dataclass(frozen=True)
class DeployRecord:
    deploy_id: str
    recorded_at: datetime
    #: What wrote it: the deploy script and its target, e.g. ``rebuild_and_deploy.sh all``.
    recorded_by: str
    #: The checkout the deploy built from (``source_hash.sh``), or ``None`` outside a checkout.
    source_revision: str | None
    services: tuple[ServiceImage, ...]
    models: tuple[ModelWeights, ...]
    #: #3340: the engine the deploy serves on, when the engine switch started one (TensorFold);
    #: ``None`` for a deploy on Ollama's compose service, and on records written before.
    engine: EngineIdentity | None = None
    #: #3504: each registered squad profile's version, by id. ``None`` on records written before.
    squad_profiles: tuple[ProfileVersion, ...] | None = None

    def service(self, name: str) -> ServiceImage | None:
        return next((s for s in self.services if s.service == name), None)


class VerificationResult(StrEnum):
    """Whether what runs is what the record says, as a deploy verifier read it (SIP-0119 §3.6)."""

    MATCHED = "matched"
    NOT_MATCHED = "not_matched"


@dataclass(frozen=True)
class DeployVerification:
    """One verification of a deploy record (#3532). A deploy that read ``not_matched`` may be
    verified again, so a record can have several, and the newest is what stands. The record itself is
    never rewritten."""

    #: The deploy record's own id, as the runtime keeps it.
    deploy_id: str
    result: VerificationResult
    #: Who verified it, and the role it acted under. ``/health/deploy`` gives the role only.
    verifier: str
    verifier_role: str
    verified_at: datetime
    #: The deploy service's own record of the deploy.
    record: str
    idempotency_key: str
    #: The identity that sent it, which is the deploy service's and not the verifier's.
    recorded_by: str
    recorded_at: datetime

    def repeats(self, other: DeployVerification) -> bool:
        """Whether both say the same, whenever each was received: a retry of the same request."""
        return replace(self, recorded_at=other.recorded_at) == other


class VerificationKeyReusedError(ValueError):
    """The idempotency key was used for another verification."""


def services_from_facts(facts: Mapping[str, Any]) -> tuple[ServiceImage, ...]:
    """The deploy step's ``services`` list, validated: every entry names a service and an image.

    Raises:
        DeployFactsError: no services, or an entry without a service name or image ID. A record
            that silently dropped a service would claim a deploy it did not describe.
    """
    raw = facts.get("services")
    if not isinstance(raw, list) or not raw:
        raise DeployFactsError("the deploy facts carry no services")
    services: list[ServiceImage] = []
    for entry in raw:
        name, image_id = entry.get("service"), entry.get("image_id")
        if not name or not image_id:
            raise DeployFactsError(f"a service entry lacks its name or image: {entry!r}")
        revision = (entry.get("revision") or "").strip()
        services.append(
            ServiceImage(
                service=name,
                image_id=image_id,
                revision=revision if revision and revision != "unknown" else None,
            )
        )
    return tuple(sorted(services, key=lambda s: s.service))


def instance_models(
    instances: Iterable[Mapping[str, Any]], services: Iterable[ServiceImage]
) -> set[str]:
    """The model each enabled agent instance names, when the deploy runs that agent (#2676).

    An agent no squad profile names still serves from the deploy: Joi answers chat on its
    instance's model. Left undeclared, a chat turn left a model resident that the quiet box read
    as foreign, and every launch was refused until the engine unloaded it. An instance is the
    service of its name, as each agent's service sets ``SQUADOPS__AGENT__ID`` to its own.
    """
    running = {s.service for s in services}
    return {
        i["model"]
        for i in instances
        if i.get("enabled") and i.get("model") and i.get("id") in running
    }


def model_weights(
    named: set[str], digests: Mapping[str, str | None] | None
) -> tuple[ModelWeights, ...]:
    """Each model the deploy names, with the digest the provider reported for it, if any, and
    whether the provider listed it. ``digests`` is ``None`` when the listing couldn't be read."""
    if digests is None:
        return tuple(ModelWeights(model=m, digest=None) for m in sorted(named))
    return tuple(
        ModelWeights(model=m, digest=digests.get(m), served=m in digests) for m in sorted(named)
    )


def revision_matches_deploy(reported: str | None, deployed: str | None) -> bool | None:
    """Whether a running service reports the revision the latest deploy record holds for it
    (#1720).

    The record reads the image each container actually runs, so an agent a deploy failed to
    replace (#370's class) is visible in the record itself, at its old revision beside the rest.
    This comparison catches what changed after the record: ``False`` is a service rebuilt or
    recreated since, without a new record, so cycles created now would reference a deploy that
    no longer describes it. ``None`` when either side is unknown — an image with no revision
    label, no deploy recorded, or a service the record does not name — because an unknown
    compared with anything is not a finding.
    """
    if reported is None or deployed is None:
        return None
    return reported == deployed
