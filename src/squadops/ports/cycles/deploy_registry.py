"""DeployRegistryPort — the record of what each deploy put in service (#1720)."""

from abc import ABC, abstractmethod

from squadops.cycles.deploy_record import DeployRecord, DeployVerification


class DeployRegistryPort(ABC):
    """Port for deploy records. Written by the deploy step, read when a cycle is created."""

    @abstractmethod
    async def record(self, record: DeployRecord) -> None:
        """Store a deploy's record. Records are write-once: a deploy_id is never rewritten."""

    @abstractmethod
    async def latest(self) -> DeployRecord | None:
        """The most recently recorded deploy, or ``None`` when no deploy has been recorded."""

    @abstractmethod
    async def get(self, deploy_id: str) -> DeployRecord | None:
        """A deploy's record by id, or ``None`` when there is none."""

    @abstractmethod
    async def record_verification(
        self, verification: DeployVerification
    ) -> tuple[DeployVerification, bool]:
        """Append a verification of a record that exists (SIP-0119 §3.6), and return it with whether
        it was already there: a repeated idempotency key returns the first one's row. The deploy
        record is never changed.

        Raises:
            VerificationKeyReusedError: the key was used for another verification. Nothing is
                written.
        """

    @abstractmethod
    async def latest_verification(self, deploy_id: str) -> DeployVerification | None:
        """The newest verification of a deploy record, by the order they were recorded in, or
        ``None`` when nobody has verified it."""
