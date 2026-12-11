"""
ProjectRegistryPort — abstract interface for project lookup (SIP-0064 §7.1), and registration
(SIP-0112 FR-02, E.4.1).
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from squadops.cycles.models import Project
from squadops.projects.baseline import InheritedBaseline
from squadops.projects.derived_profile import DerivedProfile
from squadops.projects.development_configuration import DevelopmentConfiguration
from squadops.projects.registration import ProjectRegistration

if TYPE_CHECKING:
    from squadops.projects.contribution import Contribution
    from squadops.projects.initialization import ProjectInitialization
    from squadops.projects.models import ProjectEvent
    from squadops.projects.workspaces import SourceMapping


class ProjectRegistryPort(ABC):
    """Port for listing and retrieving pre-registered projects."""

    @abstractmethod
    async def list_projects(self) -> list[Project]:
        """Return all registered projects."""

    @abstractmethod
    async def get_project(self, project_id: str) -> Project:
        """Return a project by ID.

        Raises:
            ProjectNotFoundError: If the project_id is not found.
        """

    @abstractmethod
    async def register_project(
        self, registration: ProjectRegistration, *, actor: str
    ) -> tuple[Project, bool]:
        """Register an existing product, as ``REGISTERING``; return it and whether this was a
        replay of an earlier request with the same idempotency key.

        Raises:
            ProjectRegistryReadOnlyError: The registry refuses writes.
            ProjectIdTakenError: The Project ID is held.
            RegistrationKeyConflictError: The key registered different content.
        """

    @abstractmethod
    async def record_validation(
        self,
        project_id: str,
        *,
        commit: str | None,
        diagnostic: str | None,
        actor: str,
        idempotency_key: str,
        expected_baseline: str | None,
    ) -> tuple[Project, bool]:
        """Record a registered Project's validation (SIP-0112 E.4.2, §B.6): READY at ``commit``
        when its source was reached, FAILED_REGISTRATION with ``diagnostic`` when not. Exactly
        one of the two is given. Returns the Project and whether this replayed an earlier
        validation under the same key.

        **The fence** (H.30, #2862). ``expected_baseline`` is the development baseline the caller
        read before it fetched. Under the Project's lock, a baseline that is no longer it, and isn't
        ``commit`` either, means another validation adopted a commit in between: nothing is written,
        and ``ProjectBaselineMovedError`` names the commit held. A baseline already at ``commit``
        is answered as it stands, with nothing written. So a stale validation never moves a newer
        adoption back.

        **The replay.** A key that recorded a validation before replays it: the Project as it is
        now, and ``True``, whatever this attempt found. The replay says the key was used, not that
        the Project is at the commit it adopted then: a caller that needs that compares the
        Project's commit.

        Raises:
            ProjectRegistryReadOnlyError: The registry refuses writes.
            ProjectStateConflictError: The Project is not REGISTERING, FAILED_REGISTRATION or READY.
            ProjectBaselineMovedError: The baseline moved after ``expected_baseline`` was read.
            RegistrationKeyConflictError: The key recorded a different validation.
        """

    @abstractmethod
    async def record_development_configuration(
        self,
        configuration: DevelopmentConfiguration,
        *,
        actor: str,
        idempotency_key: str,
        request_hash: str,
    ) -> tuple[DevelopmentConfiguration, bool]:
        """Record ``configuration`` as its Project's next revision (SIP-0112 §B.5, E.4.2), which
        must follow the current one. Returns it and whether this replayed an earlier recording
        under the same key.

        Raises:
            ProjectRegistryReadOnlyError: The registry refuses writes.
            StaleConfigurationRevisionError: Its revision doesn't follow the current one.
            RegistrationKeyConflictError: The key recorded different content.
        """

    @abstractmethod
    async def get_development_configuration(
        self, project_id: str, revision: int | None = None
    ) -> DevelopmentConfiguration:
        """A Project's Development Configuration: ``revision``, or the current one.

        Raises:
            DevelopmentConfigurationNotFoundError: None is recorded, or not that revision.
        """

    @abstractmethod
    async def record_source_mapping(self, mapping: SourceMapping) -> None:
        """Record one tree's three identifiers (contract 3). Recording the same one again is a
        no-op: a seed is idempotent, and so is its mapping."""

    @abstractmethod
    async def source_mappings(
        self, project_id: str, *, workspace_id: str | None = None
    ) -> list[SourceMapping]:
        """A Project's recorded mappings, oldest first, or one workspace's."""

    @abstractmethod
    async def record_inherited_baseline(
        self,
        baseline: InheritedBaseline,
        *,
        actor: str,
        idempotency_key: str,
        request_hash: str,
        derived_profile: DerivedProfile | None = None,
    ) -> tuple[InheritedBaseline, bool]:
        """Record a captured inherited baseline (FR-20), with the profile derived at that capture
        beside it (H.4, contract 8). Returns it and whether this replayed an earlier capture under
        the same key."""

    @abstractmethod
    async def get_inherited_baseline(self, project_id: str) -> InheritedBaseline:
        """The Project's latest inherited baseline.

        Raises:
            InheritedBaselineNotFoundError: none is captured.
        """

    @abstractmethod
    async def get_derived_profile(
        self, project_id: str, *, at: tuple[str, int] | None = None
    ) -> DerivedProfile:
        """The derived profile recorded with the Project's latest inherited baseline (contract 8),
        or with the latest captured at ``at``: the commit and configuration revision a unit
        pinned.

        Raises:
            DerivedProfileNotFoundError: no such baseline is captured, or it has no profile.
        """

    @abstractmethod
    async def record_contribution(
        self, contribution: Contribution, *, idempotency_key: str, request_hash: str
    ) -> tuple[Contribution, bool]:
        """Record a run's contribution, pending (FR-06, E.4.3). Returns it and whether this
        replayed an earlier one: the same key, or the same run contributed already."""

    @abstractmethod
    async def contributions(self, project_id: str) -> list[Contribution]:
        """A Project's contributions, oldest first."""

    @abstractmethod
    async def record_contribution_state(
        self,
        project_id: str,
        cycle_id: str,
        run_id: str,
        *,
        state: str,
        integrated_commit: str | None,
        actor: str,
    ) -> Contribution:
        """Record where a contribution now stands (E.4.4): integrated, through the commit the
        product took it by, or closed."""

    @abstractmethod
    async def record_sync(
        self, document: dict, *, actor: str, idempotency_key: str, request_hash: str
    ) -> tuple[dict, bool]:
        """Record one read of upstream against the approved baseline (FR-21). Returns the
        document and whether this replayed an earlier sync under the same key."""

    @abstractmethod
    async def source_syncs(self, project_id: str) -> list[dict]:
        """A Project's syncs, oldest first: the drift findings a later unit resolves (FR-09)."""

    @abstractmethod
    async def record_initialization(
        self, initialization: ProjectInitialization, *, idempotency_key: str, request_hash: str
    ) -> tuple[ProjectInitialization, bool]:
        """Record a greenfield Project's first commit (SIP-0112 E.4.6), once per Project. Returns
        it and whether this replayed an earlier one: the same key, or the Project initialized
        already.

        Raises:
            ProjectRegistryReadOnlyError: The registry refuses writes.
            RegistrationKeyConflictError: The key recorded different content.
        """

    @abstractmethod
    async def get_initialization(self, project_id: str) -> ProjectInitialization | None:
        """The Project's initialization, or ``None`` for a Project that wasn't initialized here: an
        existing product, or a sample application."""

    @abstractmethod
    async def project_history(self, project_id: str) -> list[ProjectEvent]:
        """The Project's events, oldest first (SIP-0112 FR-14, E.4.5): every change the registry
        made to its record. A provider that records no changes holds none for any Project."""

    @abstractmethod
    async def record_archive(
        self,
        project_id: str,
        *,
        expected_version: int,
        actor: str,
        reason: str,
        idempotency_key: str,
        request_hash: str,
    ) -> tuple[Project, bool]:
        """Archive a READY Project (SIP-0112 §B.6, FR-16, E.4.5): no new Cycle starts on it, and
        its record, revisions and history stay. Returns it and whether this replayed an earlier
        archive under the same key. The caller has read that no work is under way on it.

        Raises:
            ProjectRegistryReadOnlyError: The registry refuses writes.
            RegistrationKeyConflictError: The key recorded different content.
            StaleProjectVersionError: The record is no longer at ``expected_version``.
            ProjectStateConflictError: The Project isn't READY.
        """

    @abstractmethod
    async def record_restore(
        self,
        project_id: str,
        *,
        commit: str,
        expected_version: int,
        actor: str,
        idempotency_key: str,
        request_hash: str,
    ) -> tuple[Project, bool]:
        """Return an ARCHIVED Project to READY at ``commit``, the source's commit its validation
        reached (FR-16: "Restoring runs validation before returning the Project to READY"). A
        commit other than the development baseline it was archived at becomes the baseline, as a
        re-validation's does (E.4.4). Returns it and whether this replayed an earlier restore.

        Raises:
            ProjectRegistryReadOnlyError: The registry refuses writes.
            RegistrationKeyConflictError: The key recorded different content.
            StaleProjectVersionError: The record is no longer at ``expected_version``.
            ProjectStateConflictError: The Project isn't ARCHIVED.
        """

    @abstractmethod
    async def record_update(
        self,
        project_id: str,
        *,
        changes: Mapping[str, Any],
        expected_version: int,
        actor: str,
        idempotency_key: str,
        request_hash: str,
    ) -> tuple[Project, bool]:
        """Change the Project Record's descriptive fields (SIP-0112 E.4.5, §API's
        version-preconditioned update): ``changes`` names any of ``name``, ``description`` and
        ``tags``. A change that leaves every field as it is writes nothing. Returns the Project and
        whether this replayed an earlier update under the same key.

        Raises:
            ProjectRegistryReadOnlyError: The registry refuses writes.
            RegistrationKeyConflictError: The key recorded different content.
            StaleProjectVersionError: The record is no longer at ``expected_version``.
        """
