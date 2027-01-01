"""CampaignRegistryPort — the campaign's state, its control log and its launch outbox (SIP-0109 §16).

Every write is a control operation: the campaign's state change, its control-log row and any
launch intent it writes commit in one transaction, and the operation is acknowledged only after
they do (§13). The rules each operation follows are ``squadops.campaigns.lifecycle``'s, shared by
every adapter.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from contextlib import AbstractAsyncContextManager

from squadops.campaigns.box import (
    BoxLease,
    OperatorLeaseChange,
    OperatorLeaseEntry,
    OperatorLeaseResult,
)
from squadops.campaigns.deploy_hold import DeployHoldChange, DeployHoldEntry, DeployHoldResult
from squadops.campaigns.engineering_session import (
    EngineeringSession,
    EngineeringSessionChange,
    EngineeringSessionEntry,
    EngineeringSessionResult,
)
from squadops.campaigns.models import (
    Campaign,
    CampaignDefinition,
    CampaignState,
    CampaignTransition,
    ControlLogEntry,
    LaunchIntent,
    RefusalReason,
    TransitionResult,
)


class CampaignRegistryPort(ABC):
    """Port for campaigns: create, read, transition; the control log; the launch outbox."""

    @abstractmethod
    async def create_campaign(
        self,
        campaign: Campaign,
        *,
        actor: str,
        actor_role: str,
        reason: str,
        idempotency_key: str,
        definition: CampaignDefinition | None = None,
    ) -> TransitionResult:
        """Persist a new campaign in ``draft`` with its creation row. ``definition``, the file it
        was created from (#1954), is recorded in that row's binding.

        A repeat of the same creation (same id, key and content) replays it.

        Raises:
            CampaignExistsError: If the id is held by a different creation.
            ValueError: If the campaign is not a fresh draft.
        """

    @abstractmethod
    async def get_campaign(self, campaign_id: str) -> Campaign:
        """Return a campaign by id.

        Raises:
            CampaignNotFoundError: If the campaign_id is not found.
        """

    @abstractmethod
    async def list_campaigns(
        self, project_id: str, *, limit: int | None = None, offset: int = 0
    ) -> list[Campaign]:
        """A project's campaigns, newest first by ``created_at``. ``limit`` ``None`` is every one;
        the campaigns route pages with its own (#1976)."""

    @abstractmethod
    async def campaigns_in_state(self, *states: CampaignState) -> list[Campaign]:
        """Every project's campaigns in any of ``states``, oldest first by ``created_at``: what a
        sweep over the campaigns waiting on something reads (§24ae)."""

    @abstractmethod
    async def campaigns_read_as_having_the_engine(self) -> list[Campaign]:
        """Every campaign whose last applied ``engine_reading`` row says ``held``, whatever state it
        is in now, oldest first (§24fv). One that was paused since is among them, and hasn't the
        engine any more: ``engine_reservation.has_the_engine`` says which has, from its log."""

    @abstractmethod
    async def transition(
        self, campaign_id: str, transition: CampaignTransition
    ) -> TransitionResult:
        """Apply a control operation atomically, with its row and any launch intent it writes.

        A repeat of an applied idempotency key with the same content returns the recorded row and
        changes nothing.

        Raises:
            CampaignNotFoundError: If the campaign_id is not found.
            ControlOperationRefused: If the operation is refused. The refusal is recorded as a
                control-log row before this is raised.
            ValueError: If the operation changes the box lease: ``change_box_lease`` commits it.
        """

    @abstractmethod
    async def refuse(
        self, campaign_id: str, transition: CampaignTransition, refusal: RefusalReason
    ) -> ControlLogEntry:
        """Record a refusal the caller decided (§24da): the row of ``transition`` with
        ``outcome = refused`` and ``refusal``, committed under the campaign's lock, the state
        unchanged and no key consumed. It is the resume route's way of recording a resume the
        campaign did not delegate; the registry's own refusals are decided in ``transition``.

        Returns the row, raising nothing: the caller raises what its surface names.

        Raises:
            CampaignNotFoundError: If the campaign_id is not found.
        """

    @abstractmethod
    def transitions_held(self, project_id: str) -> AbstractAsyncContextManager[None]:
        """Hold every transition of the Project's live Campaigns for the ``async with`` body, so
        what the body reads of their logs is still true when it writes (SIP-0115 §5.5a: a split's
        guard and its revision). Reads aren't held. A Campaign created inside the body isn't
        either: it can't reach a proposal before the body ends, its calibration comes first. The
        body is short and writes nothing to the Campaign registry.
        """

    @abstractmethod
    async def box_lease(self) -> BoxLease | None:
        """The box's one lease (§9.3; #1802), or ``None`` before any was recorded."""

    @abstractmethod
    async def change_box_lease(
        self, campaign_id: str, transition: CampaignTransition, *, runs_in_flight: tuple[str, ...]
    ) -> TransitionResult:
        """Acquire or release the box lease for a campaign, with its control-log row, in one
        transaction that holds the lease's lock (§9.3; #1802).

        ``runs_in_flight`` is what the caller read of the box's running runs: an acquire is
        refused while any is. The lease's rules are ``squadops.campaigns.box``'s.

        Raises:
            CampaignNotFoundError: If the campaign_id is not found.
            ControlOperationRefused: If the change is refused, recorded as a row first.
            ValueError: If the operation is not a lease change.
        """

    @abstractmethod
    async def change_operator_lease(
        self, change: OperatorLeaseChange, *, runs_in_flight: tuple[str, ...]
    ) -> OperatorLeaseResult:
        """Acquire or release the operator's lease on the box, outside every campaign, with its
        row in the operator lease's log, in one transaction that holds the lease's lock (§24dw;
        #2287). The campaigns are read inside it: an acquire is refused while any is live.

        ``runs_in_flight`` is what the caller read of the box's running and queued runs. The
        rules are ``box.operator_lease_refusal``'s. A key already used replays its row when the
        change is the same.

        Raises:
            OperatorLeaseRefused: If the change is refused, recorded as a row first; or its key
                was used for a different change, with no row.
        """

    @abstractmethod
    async def operator_lease_log(self, *, limit: int = 50) -> list[OperatorLeaseEntry]:
        """The operator lease's log, newest first (§24dw)."""

    @abstractmethod
    async def change_deploy_hold(
        self, change: DeployHoldChange, *, runs_in_flight: tuple[str, ...]
    ) -> DeployHoldResult:
        """Take, move, confirm or give back a deploy's hold on the box, with its row in the hold's
        log, in one transaction that holds the lease's lock (§24fu; SIP-0119 §3.5). The campaigns
        are read inside it. A confirm that a run refuses gives the box back in the same transaction.

        ``runs_in_flight`` is what the caller read of the box's running and queued runs. The rules
        are ``deploy_hold.deploy_hold_refusal``'s. A key already used replays its row when the
        change is the same.

        Raises:
            DeployHoldRefused: If the change is refused, recorded as a row first; or its key was
                used for a different change, with no row.
        """

    @abstractmethod
    async def deploy_hold_log(self, *, limit: int = 50) -> list[DeployHoldEntry]:
        """The deploy hold's log, newest first (§24fu)."""

    @abstractmethod
    async def change_engineering_session(
        self, change: EngineeringSessionChange
    ) -> EngineeringSessionResult:
        """Open or close an engineering session, with its row in the sessions' log, in one transaction
        that holds the lease's lock (§24fx; SIP-0120 §3.6). The Campaigns, the lease and the log are
        read inside it. The rules are ``engineering_session.session_refusal``'s. A change that was made
        before replays its row (``engineering_session.replayed``).

        Raises:
            EngineeringSessionRefused: If the change is refused, recorded as a row first; or its key
                was used before for something that can't be answered again, with no row.
        """

    @abstractmethod
    async def engineering_session(self) -> EngineeringSession | None:
        """The engineering session open on the box now, or ``None`` (§24fx).

        It is read under the same lock as a change of it, so a session that is being opened is waited
        for and never missed. **A launch that asks reads its Campaign's committed state first**, and
        this after it. The open reads the Campaigns once it has the lock. So of a launch and an open
        that come together, whichever has the lock second finds the other."""

    @abstractmethod
    async def engineering_session_log(self, *, limit: int = 50) -> list[EngineeringSessionEntry]:
        """The engineering sessions' log, newest first (§24fx)."""

    @abstractmethod
    async def control_log(self, campaign_id: str) -> list[ControlLogEntry]:
        """The campaign's control log in commit order, refusals included.

        Raises:
            CampaignNotFoundError: If the campaign_id is not found.
        """

    @abstractmethod
    async def pending_launch_intents(self) -> list[LaunchIntent]:
        """Every intent not yet ``launched``, oldest first, whose campaign has not completed: no
        launch follows an abort, whatever was pending when it committed (§12a)."""

    @abstractmethod
    async def launch_intents(self, campaign_id: str) -> list[LaunchIntent]:
        """Every launch intent the campaign wrote, oldest first, in any state: an abort reads it
        to cancel the cycles the campaign launched (§12a).

        Raises:
            CampaignNotFoundError: If the campaign_id is not found.
        """

    @abstractmethod
    async def get_launch_intent(self, launch_id: str) -> LaunchIntent:
        """Return a launch intent by id.

        Raises:
            LaunchIntentNotFoundError: If the launch_id is not found.
        """

    @abstractmethod
    async def mark_launch_intent_launched(
        self, launch_id: str, cycle_id: str, *, actor: str
    ) -> TransitionResult:
        """Mark an intent ``launched`` with its cycle, in a control-log transition (§12b).

        Raises:
            LaunchIntentNotFoundError: If the launch_id is not found.
            ControlOperationRefused: If the intent is already marked with a different cycle.
        """
