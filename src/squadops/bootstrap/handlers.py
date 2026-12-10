"""Handler bootstrap - Auto-registration of capability handlers.

Provides factory functions for creating handler registries
with all handlers auto-discovered and registered.

Part of SIP-0.8.8 Phase 7.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from squadops.capabilities.handlers.authoring_replay_task import AuthoringReplayHandler
from squadops.capabilities.handlers.cycle.evaluate_increment import QAEvaluateIncrementHandler
from squadops.capabilities.handlers.cycle.run_remote_operation import (
    QARunRemoteOperationHandler,
)
from squadops.capabilities.handlers.cycle_tasks import (
    BuilderAssembleHandler,
    DataReportHandler,
    DevelopmentDesignHandler,
    DevelopmentDevelopHandler,
    GovernanceReviewHandler,
    QATestHandler,
    QAValidateHandler,
    StrategyAnalyzeHandler,
)
from squadops.capabilities.handlers.impl.analyze_failure import (
    DataAnalyzeFailureHandler,
)
from squadops.capabilities.handlers.impl.correction_decision import (
    GovernanceCorrectionDecisionHandler,
)
from squadops.capabilities.handlers.impl.define_done import (
    GovernanceDefineDoneHandler,
)
from squadops.capabilities.handlers.impl.repair_handlers import (
    BuilderAssembleRepairHandler,
    DevelopmentCorrectionRepairHandler,
    QATestRepairHandler,
)
from squadops.capabilities.handlers.planning import (
    DataResearchContextHandler,
    DevelopmentAuthorManifestHandler,
    DevelopmentDesignPlanHandler,
    DevelopmentProposePlanTasksHandler,
    GovernanceIncorporateFeedbackHandler,
    GovernanceMergePlanHandler,
    GovernancePreparePlanAuthoringBriefHandler,
    GovernanceReviewPlanHandler,
    QADefineTestStrategyHandler,
    QaProposePlanTasksHandler,
    QAValidateRefinementHandler,
    StrategyFrameObjectiveHandler,
    StrategyProposeIncrementHandler,
    StrategyProposePlanGuidanceHandler,
)
from squadops.capabilities.handlers.repair_tasks import (
    DataAnalyzeVerificationHandler,
    DevelopmentRepairHandler,
    GovernanceRootCauseHandler,
    StrategyCorrectivePlanHandler,
)
from squadops.capabilities.handlers.wrapup_tasks import (
    DataClassifyUnresolvedHandler,
    DataGatherEvidenceHandler,
    GovernanceCloseoutDecisionHandler,
    GovernancePublishHandoffHandler,
    QAAssessOutcomesHandler,
)
from squadops.orchestration.handler_registry import HandlerRegistry

if TYPE_CHECKING:
    from squadops.capabilities.handlers.base import CapabilityHandler

logger = logging.getLogger(__name__)


# All handler classes with their role assignments
HANDLER_CONFIGS: list[tuple[type[CapabilityHandler], tuple[str, ...]]] = [
    # Cycle task handlers (SIP-0066: pinned task_types for cycle execution pipeline)
    (StrategyAnalyzeHandler, ("strat",)),
    (DevelopmentDesignHandler, ("dev",)),
    (QAValidateHandler, ("qa",)),
    (DataReportHandler, ("data",)),
    (GovernanceReviewHandler, ("lead",)),
    # Build handlers (SIP-Enhanced-Agent-Build-Capabilities)
    (DevelopmentDevelopHandler, ("dev",)),
    (QATestHandler, ("qa",)),
    # Builder handlers (SIP-0071: Builder Role)
    (BuilderAssembleHandler, ("builder",)),
    # Repair handlers (SIP-0070: Pulse Check Verification)
    (DataAnalyzeVerificationHandler, ("data",)),
    (GovernanceRootCauseHandler, ("lead",)),
    (StrategyCorrectivePlanHandler, ("strat",)),
    (DevelopmentRepairHandler, ("dev",)),
    # Implementation handlers (SIP-0079: Implementation Run Contract)
    (GovernanceDefineDoneHandler, ("lead",)),
    (DataAnalyzeFailureHandler, ("data",)),
    (GovernanceCorrectionDecisionHandler, ("lead",)),
    # Correction-loop repair handlers (SIP-0079 §7.7). Distinct from the
    # SIP-0070 `development.repair` registered above via
    # handlers.repair_tasks.DevelopmentRepairHandler — see issue #100 for
    # the rationale behind the split into `development.correction_repair`.
    # `qa.validate_repair` removed in #556: repair acceptance is decided
    # deterministically (patch verification #389 + retest #456).
    (DevelopmentCorrectionRepairHandler, ("dev",)),
    (BuilderAssembleRepairHandler, ("builder",)),
    # #568: own-artifact-locus qa.test repairs — eve re-authors her own suite.
    (QATestRepairHandler, ("qa",)),
    # Planning handlers (SIP-0078: Planning Workload Protocol)
    (DataResearchContextHandler, ("data",)),
    (StrategyFrameObjectiveHandler, ("strat",)),
    # SIP-0109 §9.1: the proposal run's one task; only the strategy role proposes.
    (StrategyProposeIncrementHandler, ("strat",)),
    (DevelopmentDesignPlanHandler, ("dev",)),
    # SIP-0103 §3.1 (#791): the authored-manifest stage. Dispatched only in authored
    # mode — a scaffoldable stack with no pinned contract (see
    # ``cycles.manifest_authoring.authors_interface_manifest``).
    (DevelopmentAuthorManifestHandler, ("dev",)),
    (QADefineTestStrategyHandler, ("qa",)),
    (GovernanceReviewPlanHandler, ("lead",)),
    # SIP-0093 PR 93.0: brief handler registered but not yet wired into
    # PLANNING_TASK_STEPS (cutover happens in PR 93.3).
    (GovernancePreparePlanAuthoringBriefHandler, ("lead",)),
    # SIP-0093 PR 93.2: proposer handlers — now wired into PLANNING_TASK_STEPS
    # via build_planning_steps() per plan_authoring_contributors config.
    (DevelopmentProposePlanTasksHandler, ("dev",)),
    (QaProposePlanTasksHandler, ("qa",)),
    (StrategyProposePlanGuidanceHandler, ("strat",)),
    # SIP-0093 PR 93.3 cutover: deterministic merger. Runs after the
    # proposer fan-out (or directly after the brief in sole-author mode);
    # produces canonical implementation_plan.yaml + merge_decisions.yaml.
    (GovernanceMergePlanHandler, ("lead",)),
    # Refinement handlers (SIP-0078: Planning Workload Protocol)
    (GovernanceIncorporateFeedbackHandler, ("lead",)),
    (QAValidateRefinementHandler, ("qa",)),
    # Wrap-up handlers (SIP-0080: Wrap-Up Workload Protocol)
    (DataGatherEvidenceHandler, ("data",)),
    (QAAssessOutcomesHandler, ("qa",)),
    (DataClassifyUnresolvedHandler, ("data",)),
    (GovernanceCloseoutDecisionHandler, ("lead",)),
    (GovernancePublishHandoffHandler, ("lead",)),
    # SIP-0109 §8: an increment's acceptance, deterministic, on the stack's runner.
    (QAEvaluateIncrementHandler, ("qa",)),
    # SIP-0117 R4.4: a provider's operation, run for a capability contract. Registered for
    # every stack and offered to none: a cycle plans it only where its requirements name a
    # contract over it (SIP-0116 §6.3).
    (QARunRemoteOperationHandler, ("qa",)),
    # SIP-0110 §5av (#3205): the replay, run by the agent whose handlers authored the envelopes.
    # Every authoring role holds it, and each agent replays only what its own handlers hold.
    (AuthoringReplayHandler, ("lead", "strat", "dev", "qa", "builder", "data")),
]


def get_all_handlers() -> list[tuple[type[CapabilityHandler], tuple[str, ...]]]:
    """Get all handler classes with their role assignments.

    Returns:
        List of (handler_class, roles) tuples
    """
    return list(HANDLER_CONFIGS)


def create_handler_registry(
    roles: list[str] | None = None,
) -> HandlerRegistry:
    """Create a handler registry with auto-registered handlers.

    Args:
        roles: Optional list of roles to include handlers for.
               If None, includes all handlers.

    Returns:
        HandlerRegistry with handlers registered
    """
    registry = HandlerRegistry()

    for handler_class, handler_roles in HANDLER_CONFIGS:
        # Filter by roles if specified
        if roles is not None:
            if not any(r in roles for r in handler_roles):
                continue

        try:
            handler = handler_class()
            registry.register(handler, roles=handler_roles)
            logger.debug(f"Registered handler: {handler.task_type} for roles {handler_roles}")
        except Exception as e:
            logger.warning(f"Failed to register handler {handler_class}: {e}")

    # A handler that runs other handlers is given the registry it sits in (SIP-0110 §5av).
    for task_type in registry.list_task_types():
        bind = getattr(registry.get(task_type), "bind_handlers", None)
        if callable(bind):
            bind(registry)

    logger.info(f"Created handler registry with {len(registry.list_task_types())} handlers")

    return registry
