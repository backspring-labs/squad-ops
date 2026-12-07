"""Tests for executor build task wiring (SIP-Enhanced-Agent-Build-Capabilities).

Tests artifact content pre-resolution, build-only validation, and
producing_task_type metadata tracking in DispatchedFlowExecutor.

Part of Phase 2.
"""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from adapters.noop.ports import NoOpFailurePatternRecall, NoOpProposalEvidence
from squadops.capabilities.context_assembly import ACCEPTANCE_WORKSPACE_FILTER
from squadops.cycles.models import (
    ArtifactRef,
    Cycle,
    Run,
    RunStatus,
    TaskFlowPolicy,
)

pytestmark = [pytest.mark.domain_orchestration]

NOW = datetime(2026, 1, 15, 12, 0, 0, tzinfo=UTC)


def _make_artifact_ref(
    artifact_id: str,
    filename: str,
    artifact_type: str = "document",
    producing_task_type: str = "",
) -> ArtifactRef:
    metadata = {"task_id": "task_1", "role": "dev"}
    if producing_task_type:
        metadata["producing_task_type"] = producing_task_type
    return ArtifactRef(
        artifact_id=artifact_id,
        project_id="test",
        artifact_type=artifact_type,
        filename=filename,
        content_hash="abc",
        size_bytes=100,
        media_type="text/markdown",
        created_at=NOW,
        metadata=metadata,
    )


@pytest.fixture
def executor(reply_router):
    """Create a DispatchedFlowExecutor with mocked ports."""
    from squadops.execution.dispatched_flow_executor import DispatchedFlowExecutor

    vault = AsyncMock()
    registry = AsyncMock()
    queue = reply_router.bind(AsyncMock())
    squad = AsyncMock()
    project = AsyncMock()

    registry.get_latest_checkpoint.return_value = None
    registry.save_checkpoint.return_value = None

    ex = DispatchedFlowExecutor(
        task_timeout=300.0,
        cycle_registry=registry,
        artifact_vault=vault,
        queue=queue,
        squad_profile=squad,
        project_registry=project,
        reply_router=reply_router,
        campaign_registry=None,
        campaign_progress=None,
        box_verdict=None,
        failure_recall=NoOpFailurePatternRecall(),
        proposal_evidence=NoOpProposalEvidence(),
    )
    return ex


# ---------------------------------------------------------------------------
# Artifact content pre-resolution
# ---------------------------------------------------------------------------


class TestArtifactContentsPreResolution:
    async def test_artifact_contents_injected_for_build_task(self, executor):
        """Pre-resolution returns content keyed by filename."""
        ref_strategy = _make_artifact_ref(
            "art_001",
            "strategy_analysis.md",
            "document",
            producing_task_type="strategy.analyze_prd",
        )
        ref_impl = _make_artifact_ref(
            "art_002",
            "implementation_plan.md",
            "document",
            producing_task_type="development.design",
        )

        stored = [("art_001", ref_strategy), ("art_002", ref_impl)]

        executor._artifact_vault.retrieve = AsyncMock(
            side_effect=[
                (ref_strategy, b"Strategy content"),
                (ref_impl, b"Implementation content"),
            ]
        )

        contents = await executor._resolve_artifact_contents(
            "development.develop",
            stored,
        )

        assert "strategy_analysis.md" in contents
        assert contents["strategy_analysis.md"] == "Strategy content"
        assert "implementation_plan.md" in contents
        assert contents["implementation_plan.md"] == "Implementation content"

    async def test_no_resolution_for_plan_tasks(self, executor):
        """Plan tasks (e.g., strategy.analyze_prd) get no pre-resolution."""
        contents = await executor._resolve_artifact_contents(
            "strategy.analyze_prd",
            [],
        )
        assert contents == {}

    async def test_qa_build_gets_source_artifacts(self, executor):
        """qa.test receives source artifacts by type."""
        ref_val = _make_artifact_ref(
            "art_001",
            "validation_plan.md",
            "document",
            producing_task_type="qa.validate",
        )
        ref_src = _make_artifact_ref(
            "art_002",
            "src/main.py",
            "source",
            producing_task_type="development.develop",
        )

        stored = [("art_001", ref_val), ("art_002", ref_src)]

        executor._artifact_vault.retrieve = AsyncMock(
            side_effect=[
                (ref_val, b"Validation plan"),
                (ref_src, b"print('hello')"),
            ]
        )

        contents = await executor._resolve_artifact_contents(
            "qa.test",
            stored,
        )

        assert "validation_plan.md" in contents
        assert "src/main.py" in contents

    # ------------------------------------------------------------------
    # #881 consumer side: a scaffold-seeded stub never shadows produced code
    # ------------------------------------------------------------------

    @staticmethod
    def _source_ref(art_id: str, filename: str, *, seeded: bool = False) -> ArtifactRef:
        metadata: dict = (
            {"producing_task_type": "scaffold.expand", "scaffold_seeded": True}
            if seeded
            else {"producing_task_type": "development.develop"}
        )
        return ArtifactRef(
            artifact_id=art_id,
            project_id="test",
            artifact_type="source",
            filename=filename,
            content_hash="abc",
            size_bytes=100,
            media_type="text/plain",
            created_at=NOW,
            metadata=metadata,
        )

    async def _resolve(self, executor, entries):
        stored = [(ref.artifact_id, ref) for ref, _ in entries]
        executor._artifact_vault.retrieve = AsyncMock(
            side_effect=[(ref, content) for ref, content in entries]
        )
        return await executor._resolve_artifact_contents("qa.test", stored)

    async def test_reseeded_stub_after_fill_loses(self, executor):
        """The checkpoint-21 shape from roll 14's resume: the re-seeded stub sits
        AFTER the dev fill in the restored order and previously won last-writer-
        wins, so the qa workspace materialized a route that throws by design."""
        fill = self._source_ref("art_fill", "app/api/runs/route.ts")
        stub = self._source_ref("art_stub", "app/api/runs/route.ts", seeded=True)

        contents = await self._resolve(
            executor, [(fill, b"export async function POST() {}"), (stub, b"throw stub")]
        )

        assert contents["app/api/runs/route.ts"] == "export async function POST() {}"

    async def test_produced_after_stub_wins(self, executor):
        """The normal fresh-run shape: seed first, develop fills later."""
        stub = self._source_ref("art_stub", "app/api/runs/route.ts", seeded=True)
        fill = self._source_ref("art_fill", "app/api/runs/route.ts")

        contents = await self._resolve(executor, [(stub, b"throw stub"), (fill, b"filled")])

        assert contents["app/api/runs/route.ts"] == "filled"

    async def test_latest_produced_version_still_wins(self, executor):
        """RC3: the latest correction attempt supersedes earlier produced
        versions — the #881 rule must not freeze the first fill."""
        v1 = self._source_ref("art_v1", "lib/store_use.ts")
        v2 = self._source_ref("art_v2", "lib/store_use.ts")

        contents = await self._resolve(executor, [(v1, b"attempt 1"), (v2, b"attempt 2")])

        assert contents["lib/store_use.ts"] == "attempt 2"

    async def test_frozen_file_latest_seeded_wins(self, executor):
        """Frozen files exist ONLY as seeded artifacts — among seeded versions
        the latest must still win, or a re-seeded frozen fix would be invisible."""
        s1 = self._source_ref("art_s1", "lib/errors.ts", seeded=True)
        s2 = self._source_ref("art_s2", "lib/errors.ts", seeded=True)

        contents = await self._resolve(executor, [(s1, b"frozen v1"), (s2, b"frozen v2")])

        assert contents["lib/errors.ts"] == "frozen v2"

    async def test_a_tree_past_the_limit_is_refused_never_cut_short(self, executor):
        """#3118. Bug caught: the resolution stopping at its limit and handing the task the files
        before it, which the task reads as the whole tree (a check failing on an import the
        workspace lost, or a test author shown half the package)."""
        from squadops.capabilities.context_assembly import (
            ARTIFACT_CONTENTS_LIMIT_BYTES,
            ContentsOverLimit,
        )

        half = b"x" * (ARTIFACT_CONTENTS_LIMIT_BYTES // 2)
        entries = [(self._source_ref(f"art_{n}", f"src/file{n}.luau"), half) for n in range(3)]

        with pytest.raises(ContentsOverLimit, match="over 3 files, past the 4,194,304-byte"):
            await self._resolve(executor, entries)

    async def test_a_file_rewritten_many_times_counts_once(self, executor):
        """#3118. Bug caught: every stored version of a file counted toward the limit, so a run
        whose repairs rewrote one file across rounds is refused for a tree it doesn't carry."""
        from squadops.capabilities.context_assembly import ARTIFACT_CONTENTS_LIMIT_BYTES

        third = b"x" * (ARTIFACT_CONTENTS_LIMIT_BYTES // 3)
        entries = [(self._source_ref(f"art_{n}", "src/Main.luau"), third) for n in range(5)]

        contents = await self._resolve(executor, entries)

        assert list(contents) == ["src/Main.luau"]

    async def test_a_task_whose_tree_is_past_the_limit_ends_the_run_by_name(self, executor):
        """#3118, entered at ``_enrich_envelope``, the call every dispatch makes. Bug caught: the
        refusal escaping as an unclassified error, or swallowed, so the run retries a dispatch
        that is refused every time, or proceeds without the task's tree."""
        from squadops.capabilities.context_assembly import ARTIFACT_CONTENTS_LIMIT_BYTES
        from squadops.cycles.failure_attribution import CONTENTS_OVER_LIMIT, TerminalKind
        from squadops.execution.execution_errors import _ExecutionError
        from squadops.tasks.models import TaskEnvelope

        half = b"x" * (ARTIFACT_CONTENTS_LIMIT_BYTES // 2)
        entries = [(self._source_ref(f"art_{n}", f"src/file{n}.luau"), half) for n in range(3)]
        stored = [(ref.artifact_id, ref) for ref, _ in entries]
        executor._artifact_vault.retrieve = AsyncMock(side_effect=lambda art_id: next(
            (ref, content) for ref, content in entries if ref.artifact_id == art_id))  # fmt: skip
        envelope = TaskEnvelope(
            task_id="t-qa", agent_id="eve", cycle_id="c", pulse_id="p", project_id="proj",
            task_type="qa.test", correlation_id="x", causation_id="x", trace_id="x", span_id="x",
        )  # fmt: skip

        with pytest.raises(_ExecutionError) as raised:
            await executor._enrich_envelope(envelope, {}, [], stored)

        terminal = raised.value.terminal
        assert (terminal.kind, terminal.failure_classification, terminal.task_id) == (
            TerminalKind.INPUT_REFUSED,
            CONTENTS_OVER_LIMIT,
            "t-qa",
        )
        assert "qa.test's context would carry 6,291,456 bytes" in terminal.termination_reason

    @pytest.mark.parametrize(
        ("error", "kind"),
        [
            ("not-found", "artifact_missing"),
            ("unreadable", "artifact_unreadable"),
            ("unreachable", "artifact_unretrieved"),
        ],
    )
    async def test_a_file_the_vault_cant_return_ends_the_run_naming_it(self, executor, error, kind):
        """#3120, entered at ``_enrich_envelope``, the call every dispatch makes. Bugs caught: a
        file the vault failed to return dropped with a warning, so the task is handed the tree
        without it and reads the rest as the whole; a missing artifact reported as the vault not
        answering, or the other way round."""
        from squadops.cycles.failure_attribution import TerminalKind
        from squadops.cycles.models import ArtifactNotFoundError, ArtifactUnreadableError
        from squadops.execution.execution_errors import _ExecutionError
        from squadops.tasks.models import TaskEnvelope

        raised = {
            "not-found": ArtifactNotFoundError("art_2"),
            "unreadable": ArtifactUnreadableError("art_2: content doesn't match its hash"),
            "unreachable": ConnectionError("the vault didn't answer"),
        }[error]
        kept = self._source_ref("art_1", "src/Shared/Rules.luau")
        lost = self._source_ref("art_2", "src/Server/Main.server.luau")

        async def retrieve(art_id):
            if art_id == "art_2":
                raise raised
            return kept, b"return {}"

        executor._artifact_vault.retrieve = AsyncMock(side_effect=retrieve)
        envelope = TaskEnvelope(
            task_id="t-qa", agent_id="eve", cycle_id="c", pulse_id="p", project_id="proj",
            task_type="qa.test", correlation_id="x", causation_id="x", trace_id="x", span_id="x",
        )  # fmt: skip

        with pytest.raises(_ExecutionError) as ended:
            await executor._enrich_envelope(envelope, {}, [], [("art_1", kept), ("art_2", lost)])

        terminal = ended.value.terminal
        assert (terminal.kind, terminal.failure_classification, terminal.task_id) == (
            TerminalKind.INFRASTRUCTURE_FAILED,
            kind,
            "t-qa",
        )
        assert "src/Server/Main.server.luau (artifact art_2)" in terminal.termination_reason

    async def test_repair_patch_wins_over_original_on_filename_collision(self, executor):
        """RC3 (pf-23): when stored_artifacts accumulates a correction repair's
        patched file AFTER the original (same filename), re-resolution returns the
        PATCH — not the stale original. This is the property the correction loop
        relies on after the RC3 fix: re-resolving artifact_contents from the live
        stored_artifacts hands the drift detector the accumulated fix, so it stops
        re-reporting drift the prior attempt already corrected. Note the repair's
        producing_task_type (development.correction_repair) is NOT in the qa.test
        by_producing_task list — it survives only via by_type=source."""
        ref_orig = _make_artifact_ref(
            "art_001",
            "backend/models.py",
            "source",
            producing_task_type="development.develop",
        )
        ref_patch = _make_artifact_ref(
            "art_002",
            "backend/models.py",
            "source",
            producing_task_type="development.correction_repair",
        )
        # Append order: original dev output first, repair patch last (as the
        # executor accumulates them across attempts).
        stored = [("art_001", ref_orig), ("art_002", ref_patch)]
        executor._artifact_vault.retrieve = AsyncMock(
            side_effect=[
                (ref_orig, b"class RunEvent:\n    pace: str\n"),
                (ref_patch, b"class RunEvent:\n    pace_target: str\n"),
            ]
        )

        contents = await executor._resolve_artifact_contents("qa.test", stored)

        # Last-wins: the repair's patched content supersedes the original.
        assert contents["backend/models.py"] == "class RunEvent:\n    pace_target: str\n"
        assert "pace_target" in contents["backend/models.py"]
        assert "    pace:" not in contents["backend/models.py"]


class TestAcceptanceWorkspaceResolution:
    """#643 (fay-1): the dev prompt filter has no by_type clause, so scaffold
    source files never reached the dev envelope and module_imports evaluated
    in a routes.py-only workspace. The acceptance workspace resolves with the
    full-tree spec regardless of task type."""

    async def test_full_tree_spec_includes_scaffold_source_for_dev(self, executor):
        # The scaffold sibling (source, scaffold.expand provenance) is exactly
        # what development.develop's own filter excludes.
        ref_scaffold = _make_artifact_ref(
            "art_001",
            "backend/errors.py",
            "source",
            producing_task_type="scaffold.expand",
        )
        stored = [("art_001", ref_scaffold)]
        executor._artifact_vault.retrieve = AsyncMock(
            side_effect=[(ref_scaffold, b"class ApiError(Exception):\n    pass\n")]
        )

        default = await executor._resolve_artifact_contents("development.develop", stored)
        assert "backend/errors.py" not in default

        executor._artifact_vault.retrieve = AsyncMock(
            side_effect=[(ref_scaffold, b"class ApiError(Exception):\n    pass\n")]
        )
        workspace = await executor._resolve_artifact_contents(
            "development.develop",
            stored,
            filter_spec=ACCEPTANCE_WORKSPACE_FILTER.to_spec(),
        )
        assert workspace["backend/errors.py"] == "class ApiError(Exception):\n    pass\n"

    async def test_workspace_spec_excludes_rejected_repair_candidates(self, executor):
        # pf-31 Fix E composes with #643: a rejected repair candidate must not
        # enter the acceptance workspace of a fresh dispatch.
        ref_scaffold = _make_artifact_ref(
            "art_001",
            "backend/errors.py",
            "source",
            producing_task_type="scaffold.expand",
        )
        ref_candidate = _make_artifact_ref(
            "art_002",
            "backend/routes.py",
            "source",
            producing_task_type="development.correction_repair",
        )
        stored = [("art_001", ref_scaffold), ("art_002", ref_candidate)]
        executor._artifact_vault.retrieve = AsyncMock(
            side_effect=[(ref_scaffold, b"class ApiError(Exception):\n    pass\n")]
        )

        workspace = await executor._resolve_artifact_contents(
            "development.develop",
            stored,
            include_repair_candidates=False,
            filter_spec=ACCEPTANCE_WORKSPACE_FILTER.to_spec(),
        )
        assert "backend/errors.py" in workspace
        assert "backend/routes.py" not in workspace


class TestProducingTaskTypeMetadata:
    async def test_store_artifact_includes_producing_task_type(self, executor):
        from squadops.tasks.models import TaskEnvelope

        cycle = Cycle(
            cycle_id="cyc_001",
            project_id="test",
            created_at=NOW,
            created_by="system",
            prd_ref="prd",
            squad_profile_id="full",
            squad_profile_snapshot_ref="sha256:abc",
            task_flow_policy=TaskFlowPolicy(mode="sequential"),
            build_strategy="fresh",
        )

        envelope = TaskEnvelope(
            task_id="task_1",
            agent_id="neo",
            cycle_id="cyc_001",
            pulse_id="pulse_1",
            project_id="test",
            task_type="development.develop",
            correlation_id="corr_1",
            causation_id="corr_1",
            trace_id="trace_1",
            span_id="span_1",
            inputs={"prd": "test"},
            metadata={"role": "dev", "step_index": 5},
        )

        # Mock vault.store to return the ref as-is
        executor._artifact_vault.store = AsyncMock(side_effect=lambda ref, content: ref)

        art_dict = {
            "name": "src/main.py",
            "content": "print('hello')",
            "type": "source",
            "media_type": "text/x-python",
        }

        ref = await executor._store_artifact(
            art_dict,
            cycle,
            "run_001",
            envelope,
            producing_task_type="development.develop",
        )

        assert ref.metadata["producing_task_type"] == "development.develop"
        assert ref.metadata["task_id"] == "task_1"
        assert ref.metadata["role"] == "dev"


# ---------------------------------------------------------------------------
# Build-only validation
# ---------------------------------------------------------------------------


class TestBuildOnlyValidation:
    async def test_build_only_missing_refs_fails(self, reply_router):
        """Build-only cycle without plan_artifact_refs raises _ExecutionError."""
        from squadops.execution.dispatched_flow_executor import (
            DispatchedFlowExecutor,
        )

        cycle = Cycle(
            cycle_id="cyc_001",
            project_id="test",
            created_at=NOW,
            created_by="system",
            prd_ref="prd",
            squad_profile_id="full",
            squad_profile_snapshot_ref="sha256:abc",
            task_flow_policy=TaskFlowPolicy(mode="sequential"),
            build_strategy="fresh",
            applied_defaults={
                "plan_tasks": False,
                "build_tasks": ["development.develop", "qa.test"],
            },
            execution_overrides={},  # no plan_artifact_refs
        )

        run = Run(
            run_id="run_001",
            cycle_id="cyc_001",
            run_number=1,
            status="queued",
            initiated_by="api",
            resolved_config_hash="hash",
        )

        registry = AsyncMock()
        registry.get_cycle = AsyncMock(return_value=cycle)
        registry.get_run = AsyncMock(return_value=run)
        registry.update_run_status = AsyncMock()
        registry.get_latest_checkpoint = AsyncMock(return_value=None)
        registry.save_checkpoint = AsyncMock(return_value=None)

        squad = AsyncMock()
        from squadops.cycles.models import AgentProfileEntry, SquadProfile

        squad.resolve_snapshot = AsyncMock(
            return_value=(
                SquadProfile(
                    profile_id="full",
                    name="Full",
                    description="",
                    version=1,
                    agents=(
                        AgentProfileEntry(
                            agent_id="neo",
                            role="dev",
                            model="m",
                            enabled=True,
                            serves_roles=("dev",),
                        ),
                        AgentProfileEntry(
                            agent_id="eve", role="qa", model="m", enabled=True, serves_roles=("qa",)
                        ),
                    ),
                    created_at=NOW,
                ),
                "snap",
            )
        )

        ex = DispatchedFlowExecutor(
            task_timeout=300.0,
            cycle_registry=registry,
            artifact_vault=AsyncMock(),
            queue=reply_router.bind(AsyncMock()),
            squad_profile=squad,
            reply_router=reply_router,
            project_registry=None,
            campaign_registry=None,
            campaign_progress=None,
            box_verdict=None,
            failure_recall=NoOpFailurePatternRecall(),
            proposal_evidence=NoOpProposalEvidence(),
        )

        await ex.execute_run("cyc_001", "run_001")

        # Run should transition to FAILED
        registry.update_run_status.assert_any_call("run_001", RunStatus.RUNNING)
        # The executor catches _ExecutionError and transitions to FAILED
        calls = [c.args for c in registry.update_run_status.call_args_list]
        assert ("run_001", RunStatus.FAILED) in calls


class TestBuildOnlySeeding:
    """Build-only runs seed stored_artifacts from plan_artifact_refs."""

    async def test_build_only_seeds_from_plan_refs(self, executor):
        """When seed_artifact_refs is provided, _execute_sequential loads them."""
        ref_plan = _make_artifact_ref(
            "art_plan_001",
            "implementation_plan.md",
            "document",
        )

        executor._artifact_vault.retrieve = AsyncMock(
            return_value=(ref_plan, b"Plan content here"),
        )

        # We can't easily run the full _execute_sequential (needs queue/dispatch),
        # but we can verify the seeding logic by testing _resolve_artifact_contents
        # after manually seeding stored_artifacts the same way the executor does.
        stored_artifacts: list[tuple[str, ArtifactRef]] = []
        seed_refs = ["art_plan_001"]

        for art_id in seed_refs:
            ref, _ = await executor._artifact_vault.retrieve(art_id)
            stored_artifacts.append((art_id, ref))

        # Now pre-resolve for a build task — the seeded artifact should be found
        # via by_type_fallback (document type, no producing_task_type)
        executor._artifact_vault.retrieve = AsyncMock(
            return_value=(ref_plan, b"Plan content here"),
        )
        contents = await executor._resolve_artifact_contents(
            "development.develop",
            stored_artifacts,
        )

        assert "implementation_plan.md" in contents
        assert contents["implementation_plan.md"] == "Plan content here"

    async def test_build_only_with_valid_refs_passes_validation(self, reply_router):
        """Build-only cycle with plan_artifact_refs does not raise."""
        from squadops.execution.dispatched_flow_executor import DispatchedFlowExecutor

        ref_plan = _make_artifact_ref("art_plan_001", "implementation_plan.md", "document")

        cycle = Cycle(
            cycle_id="cyc_001",
            project_id="test",
            created_at=NOW,
            created_by="system",
            prd_ref="prd",
            squad_profile_id="full",
            squad_profile_snapshot_ref="sha256:abc",
            task_flow_policy=TaskFlowPolicy(mode="sequential"),
            build_strategy="fresh",
            applied_defaults={
                "plan_tasks": False,
                "build_tasks": ["development.develop", "qa.test"],
            },
            execution_overrides={
                "plan_artifact_refs": ["art_plan_001"],
            },
        )

        run = Run(
            run_id="run_001",
            cycle_id="cyc_001",
            run_number=1,
            status="queued",
            initiated_by="api",
            resolved_config_hash="hash",
        )

        registry = AsyncMock()
        registry.get_cycle = AsyncMock(return_value=cycle)
        registry.get_run = AsyncMock(return_value=run)
        registry.update_run_status = AsyncMock()
        registry.append_artifact_refs = AsyncMock()
        registry.get_latest_checkpoint = AsyncMock(return_value=None)
        registry.save_checkpoint = AsyncMock(return_value=None)

        vault = AsyncMock()
        vault.retrieve = AsyncMock(return_value=(ref_plan, b"Plan content"))
        vault.store = AsyncMock(side_effect=lambda ref, content: ref)

        from squadops.cycles.models import AgentProfileEntry, SquadProfile

        squad = AsyncMock()
        squad.resolve_snapshot = AsyncMock(
            return_value=(
                SquadProfile(
                    profile_id="full",
                    name="Full",
                    description="",
                    version=1,
                    agents=(
                        AgentProfileEntry(
                            agent_id="neo",
                            role="dev",
                            model="m",
                            enabled=True,
                            serves_roles=("dev",),
                        ),
                        AgentProfileEntry(
                            agent_id="eve", role="qa", model="m", enabled=True, serves_roles=("qa",)
                        ),
                    ),
                    created_at=NOW,
                ),
                "snap",
            )
        )

        from squadops.tasks.models import TaskResult

        reply_router.responder = lambda env: TaskResult(
            task_id=env["task_id"],
            status="SUCCEEDED",
            outputs={
                "summary": "done",
                "role": env["metadata"].get("role"),
                "artifacts": [
                    {
                        "name": "src/main.py",
                        "content": "print(1)",
                        "type": "source",
                        "media_type": "text/x-python",
                    },
                ],
            },
        )

        ex = DispatchedFlowExecutor(
            task_timeout=300.0,
            cycle_registry=registry,
            artifact_vault=vault,
            queue=reply_router.bind(AsyncMock()),
            squad_profile=squad,
            reply_router=reply_router,
            project_registry=None,
            campaign_registry=None,
            campaign_progress=None,
            box_verdict=None,
            failure_recall=NoOpFailurePatternRecall(),
            proposal_evidence=NoOpProposalEvidence(),
        )

        await ex.execute_run("cyc_001", "run_001")

        # Should complete successfully
        calls = [c.args for c in registry.update_run_status.call_args_list]
        assert ("run_001", RunStatus.COMPLETED) in calls

        # Vault.retrieve should have been called for the seeded ref
        vault.retrieve.assert_any_call("art_plan_001")


class TestBuilderDeliverableCompleteness:
    """#291: the executor fails a builder run whose emitted set is missing a
    file the build profile requires — the run-level net the per-task validator
    (#107) can't provide once framing decomposes builder work."""

    @staticmethod
    def _builder_squad():
        from squadops.cycles.models import AgentProfileEntry, SquadProfile

        squad = AsyncMock()
        squad.resolve_snapshot = AsyncMock(
            return_value=(
                SquadProfile(
                    profile_id="full",
                    name="Full",
                    description="",
                    version=1,
                    agents=(
                        AgentProfileEntry(
                            agent_id="neo",
                            role="dev",
                            model="m",
                            enabled=True,
                            serves_roles=("dev",),
                        ),
                        AgentProfileEntry(
                            agent_id="bob",
                            role="builder",
                            model="m",
                            enabled=True,
                            serves_roles=("builder",),
                        ),
                        AgentProfileEntry(
                            agent_id="eve", role="qa", model="m", enabled=True, serves_roles=("qa",)
                        ),
                    ),
                    created_at=NOW,
                ),
                "snap",
            )
        )
        return squad

    @staticmethod
    def _builder_cycle():
        return Cycle(
            cycle_id="cyc_001",
            project_id="test",
            created_at=NOW,
            created_by="system",
            prd_ref="prd",
            squad_profile_id="full",
            squad_profile_snapshot_ref="sha256:abc",
            task_flow_policy=TaskFlowPolicy(mode="sequential"),
            build_strategy="fresh",
            applied_defaults={
                "plan_tasks": False,
                # truthy build_tasks + a builder role → BUILDER_ASSEMBLY_TASK_STEPS
                # (development.develop → builder.assemble → qa.test).
                "build_tasks": ["builder.assemble"],
                "build_profile": "fullstack_fastapi_react",
            },
            # build-only run: seed the approved plan so it isn't rejected before
            # dispatch (the deliverable-completeness gate is what we're testing).
            execution_overrides={"plan_artifact_refs": ["art_plan_001"]},
        )

    @staticmethod
    def _vault():
        ref_plan = _make_artifact_ref("art_plan_001", "implementation_plan.md", "document")
        vault = AsyncMock()
        vault.store = AsyncMock(side_effect=lambda ref, content: ref)
        vault.retrieve = AsyncMock(return_value=(ref_plan, b"Plan content"))
        return vault

    @staticmethod
    def _registry(cycle, run):
        registry = AsyncMock()
        registry.get_cycle = AsyncMock(return_value=cycle)
        registry.get_run = AsyncMock(return_value=run)
        registry.update_run_status = AsyncMock()
        registry.append_artifact_refs = AsyncMock()
        registry.get_latest_checkpoint = AsyncMock(return_value=None)
        registry.save_checkpoint = AsyncMock(return_value=None)
        return registry

    async def test_builder_run_missing_required_file_fails(self, reply_router):
        """fullstack_fastapi_react requires Dockerfile + qa_handoff.md. The build
        emits only qa_handoff.md (no Dockerfile) → the run must transition FAILED,
        not COMPLETED. This is the exact #276 green-on-broken-deliverable bug."""
        from squadops.execution.dispatched_flow_executor import DispatchedFlowExecutor
        from squadops.tasks.models import TaskResult

        cycle = self._builder_cycle()
        run = Run(
            run_id="run_001",
            cycle_id="cyc_001",
            run_number=1,
            status="queued",
            initiated_by="api",
            resolved_config_hash="hash",
        )
        registry = self._registry(cycle, run)
        vault = self._vault()

        # Builder emits the retired handoff but never the notes its profile requires (#598).
        reply_router.responder = lambda env: TaskResult(
            task_id=env["task_id"],
            status="SUCCEEDED",
            outputs={
                "summary": "done",
                "role": env["metadata"].get("role"),
                "artifacts": [
                    {
                        "name": "qa_handoff.md",
                        "content": "## How to Run\n## How to Test\n## Expected Behavior\n",
                        "type": "document",
                        "media_type": "text/markdown",
                    }
                ],
            },
        )

        ex = DispatchedFlowExecutor(
            task_timeout=300.0,
            cycle_registry=registry,
            artifact_vault=vault,
            queue=reply_router.bind(AsyncMock()),
            squad_profile=self._builder_squad(),
            reply_router=reply_router,
            project_registry=None,
            campaign_registry=None,
            campaign_progress=None,
            box_verdict=None,
            failure_recall=NoOpFailurePatternRecall(),
            proposal_evidence=NoOpProposalEvidence(),
        )

        await ex.execute_run("cyc_001", "run_001")

        calls = [c.args for c in registry.update_run_status.call_args_list]
        assert ("run_001", RunStatus.FAILED) in calls
        assert ("run_001", RunStatus.COMPLETED) not in calls

    async def test_builder_run_with_all_required_files_completes(self, reply_router):
        """The gate must not over-fire: when the build emits the profile's required notes, the
        run completes — proving the FAILED case above is the missing file, not merely 'a
        builder run'."""
        from squadops.execution.dispatched_flow_executor import DispatchedFlowExecutor
        from squadops.tasks.models import TaskResult

        cycle = self._builder_cycle()
        run = Run(
            run_id="run_001",
            cycle_id="cyc_001",
            run_number=1,
            status="queued",
            initiated_by="api",
            resolved_config_hash="hash",
        )
        registry = self._registry(cycle, run)
        vault = self._vault()

        reply_router.responder = lambda env: TaskResult(
            task_id=env["task_id"],
            status="SUCCEEDED",
            outputs={
                "summary": "done",
                "role": env["metadata"].get("role"),
                "artifacts": [
                    {
                        "name": "assembly_notes.md",
                        "content": "The scaffold's packaging and declarations are used unchanged.\n",
                        "type": "document",
                        "media_type": "text/markdown",
                    },
                ],
            },
        )

        ex = DispatchedFlowExecutor(
            task_timeout=300.0,
            cycle_registry=registry,
            artifact_vault=vault,
            queue=reply_router.bind(AsyncMock()),
            squad_profile=self._builder_squad(),
            reply_router=reply_router,
            project_registry=None,
            campaign_registry=None,
            campaign_progress=None,
            box_verdict=None,
            failure_recall=NoOpFailurePatternRecall(),
            proposal_evidence=NoOpProposalEvidence(),
        )

        await ex.execute_run("cyc_001", "run_001")

        calls = [c.args for c in registry.update_run_status.call_args_list]
        assert ("run_001", RunStatus.COMPLETED) in calls
        assert ("run_001", RunStatus.FAILED) not in calls


class TestPlanOnlyCyclesUnaffected:
    """Regression: plan-only cycles still work as before."""

    async def test_plan_only_cycle_no_build_validation(self, reply_router):
        """Plan-only cycle doesn't trigger build-only validation."""
        from squadops.execution.dispatched_flow_executor import DispatchedFlowExecutor

        cycle = Cycle(
            cycle_id="cyc_001",
            project_id="test",
            created_at=NOW,
            created_by="system",
            prd_ref="prd",
            squad_profile_id="full",
            squad_profile_snapshot_ref="sha256:abc",
            task_flow_policy=TaskFlowPolicy(mode="sequential"),
            build_strategy="fresh",
            applied_defaults={"build_strategy": "fresh"},
            execution_overrides={},
        )

        run = Run(
            run_id="run_001",
            cycle_id="cyc_001",
            run_number=1,
            status="queued",
            initiated_by="api",
            resolved_config_hash="hash",
        )

        registry = AsyncMock()
        registry.get_cycle = AsyncMock(return_value=cycle)
        registry.get_run = AsyncMock(return_value=run)
        registry.update_run_status = AsyncMock()
        registry.get_latest_checkpoint = AsyncMock(return_value=None)
        registry.save_checkpoint = AsyncMock(return_value=None)

        vault = AsyncMock()
        vault.store = AsyncMock(side_effect=lambda ref, content: ref)

        squad = AsyncMock()
        from squadops.cycles.models import AgentProfileEntry, SquadProfile

        squad.resolve_snapshot = AsyncMock(
            return_value=(
                SquadProfile(
                    profile_id="full",
                    name="Full",
                    description="",
                    version=1,
                    agents=(
                        AgentProfileEntry(
                            agent_id="nat",
                            role="strat",
                            model="m",
                            enabled=True,
                            serves_roles=("strat",),
                        ),
                        AgentProfileEntry(
                            agent_id="neo",
                            role="dev",
                            model="m",
                            enabled=True,
                            serves_roles=("dev",),
                        ),
                        AgentProfileEntry(
                            agent_id="eve", role="qa", model="m", enabled=True, serves_roles=("qa",)
                        ),
                        AgentProfileEntry(
                            agent_id="data",
                            role="data",
                            model="m",
                            enabled=True,
                            serves_roles=("data",),
                        ),
                        AgentProfileEntry(
                            agent_id="max",
                            role="lead",
                            model="m",
                            enabled=True,
                            serves_roles=("lead",),
                        ),
                    ),
                    created_at=NOW,
                ),
                "snap",
            )
        )

        from squadops.tasks.models import TaskResult

        reply_router.responder = lambda env: TaskResult(
            task_id=env["task_id"],
            status="SUCCEEDED",
            outputs={"summary": "done", "role": env["metadata"].get("role")},
        )

        ex = DispatchedFlowExecutor(
            task_timeout=300.0,
            cycle_registry=registry,
            artifact_vault=vault,
            queue=reply_router.bind(AsyncMock()),
            squad_profile=squad,
            reply_router=reply_router,
            project_registry=None,
            campaign_registry=None,
            campaign_progress=None,
            box_verdict=None,
            failure_recall=NoOpFailurePatternRecall(),
            proposal_evidence=NoOpProposalEvidence(),
        )

        await ex.execute_run("cyc_001", "run_001")

        # Should complete successfully (not fail with build-only error)
        calls = [c.args for c in registry.update_run_status.call_args_list]
        assert ("run_001", RunStatus.COMPLETED) in calls


class TestSeededScaffoldReachesVerification:
    """#443: provenance-less seeded scaffold documents must reach qa.test and
    builder.assemble — attempt 3.5 ran frontend_build/tests_pass against a
    workspace missing package.json and the backend modules and failed both."""

    def _scaffold_and_source(self):
        ref_scaffold = _make_artifact_ref(
            "art_001",
            "frontend/package.json",
            "document",  # uploaded seed: no producing_task_type, type document
        )
        ref_src = _make_artifact_ref(
            "art_002",
            "backend/routes.py",
            "source",
            producing_task_type="development.develop",
        )
        return ref_scaffold, ref_src

    async def test_qa_test_receives_seeded_scaffold(self, executor):
        ref_scaffold, ref_src = self._scaffold_and_source()
        executor._artifact_vault.retrieve = AsyncMock(
            side_effect=[
                (ref_scaffold, b'{"name": "app"}'),
                (ref_src, b"routes"),
            ]
        )
        contents = await executor._resolve_artifact_contents(
            "qa.test", [("art_001", ref_scaffold), ("art_002", ref_src)]
        )
        assert "frontend/package.json" in contents
        assert "backend/routes.py" in contents

    async def test_builder_assemble_receives_seeded_scaffold(self, executor):
        ref_scaffold, ref_src = self._scaffold_and_source()
        executor._artifact_vault.retrieve = AsyncMock(
            side_effect=[
                (ref_scaffold, b'{"name": "app"}'),
                (ref_src, b"routes"),
            ]
        )
        contents = await executor._resolve_artifact_contents(
            "builder.assemble", [("art_001", ref_scaffold), ("art_002", ref_src)]
        )
        assert "frontend/package.json" in contents

    async def test_framing_documents_with_provenance_stay_excluded_from_qa(self, executor):
        """The fallback is for provenance-less seeds only — framing docs carry
        producing_task_type and must not flood the qa workspace."""
        ref_framing = _make_artifact_ref(
            "art_001",
            "context_research.md",
            "document",
            producing_task_type="data.research_context",
        )
        executor._artifact_vault.retrieve = AsyncMock()
        contents = await executor._resolve_artifact_contents("qa.test", [("art_001", ref_framing)])
        assert contents == {}


class TestRepairCandidateExclusion:
    """pf-31 Fix E: fresh dispatches see the ACCEPTED state only.

    A rejected repair candidate's emission (stored for RC3 accumulation)
    must not supersede the accepted version in a later task's workspace —
    the pf-31 endpoint_defined final-verification regression: repair-04's
    rejected {run_id} routes.py was the last-stored version, so the final
    qa attempt evaluated (and failed) the discarded candidate."""

    async def test_fresh_dispatch_excludes_rejected_candidate(self, executor):
        accepted = _make_artifact_ref(
            "art_ok",
            "backend/routes.py",
            "source",
            producing_task_type="development.develop",
        )
        candidate = _make_artifact_ref(
            "art_candidate",
            "backend/routes.py",
            "source",
            producing_task_type="development.correction_repair",
        )
        stored = [("art_ok", accepted), ("art_candidate", candidate)]
        executor._artifact_vault.retrieve = AsyncMock(
            side_effect=[(accepted, b"ACCEPTED = True\n")]
        )

        contents = await executor._resolve_artifact_contents(
            "qa.test", stored, include_repair_candidates=False
        )

        # Last-wins would have given the candidate; the accepted version survives.
        assert contents["backend/routes.py"] == "ACCEPTED = True\n"

    async def test_correction_path_keeps_candidates_by_default(self, executor):
        """RC3: the correction loop's own re-resolution must keep candidate
        accumulation — analyze needs each attempt's content."""
        accepted = _make_artifact_ref(
            "art_ok",
            "backend/routes.py",
            "source",
            producing_task_type="development.develop",
        )
        candidate = _make_artifact_ref(
            "art_candidate",
            "backend/routes.py",
            "source",
            producing_task_type="development.correction_repair",
        )
        stored = [("art_ok", accepted), ("art_candidate", candidate)]
        executor._artifact_vault.retrieve = AsyncMock(
            side_effect=[(accepted, b"ACCEPTED = True\n"), (candidate, b"CANDIDATE = True\n")]
        )

        contents = await executor._resolve_artifact_contents("qa.test", stored)

        assert contents["backend/routes.py"] == "CANDIDATE = True\n"


class TestRepairTaskTypesDerivation:
    def test_repair_task_types_derived_from_dispatch_tables(self):
        """The provenance filter and the dispatch tables must never drift: a
        new repair step type added to the tables is automatically a candidate
        type (#559 — no re-typed literals)."""
        from squadops.cycles.task_plan import (
            _REPAIR_STEPS_BY_FAILED_TASK_TYPE,
            REPAIR_TASK_TYPES,
        )

        table_types = {
            task_type
            for steps in _REPAIR_STEPS_BY_FAILED_TASK_TYPE.values()
            for task_type, _ in steps
        }
        assert table_types <= REPAIR_TASK_TYPES
        assert "development.develop" not in REPAIR_TASK_TYPES


# ---------------------------------------------------------------------------
# #657: planning-chain context threading (RC-22 pre-resolution)
# ---------------------------------------------------------------------------


class TestPlanningContextThreading:
    """The brief author and plan-task proposers receive upstream documents.

    Bug caught: the executor drops planning artifact content when chaining
    ``prior_outputs`` (role-keyed summaries only), so the qa proposer is
    instructed to gap-catch against Development's proposal while rendering
    "(brief not yet provided)" and PRD-prefix stubs — the #657 blindness that
    produced the fill-slot-claiming qa tasks across FAY windows 1–2.
    """

    @staticmethod
    def _envelope(task_type: str, agent_id: str = "eve"):
        from squadops.tasks.models import TaskEnvelope

        return TaskEnvelope(
            task_id="t1",
            agent_id=agent_id,
            cycle_id="cyc_001",
            pulse_id="p1",
            project_id="proj_001",
            task_type=task_type,
            correlation_id="c",
            causation_id="ca",
            trace_id="tr",
            span_id="s",
        )

    @staticmethod
    def _planning_stored():
        refs = [
            _make_artifact_ref(
                "art_ctx",
                "context_research.md",
                producing_task_type="data.research_context",
            ),
            _make_artifact_ref(
                "art_objective",
                "objective_frame.md",
                producing_task_type="strategy.frame_objective",
            ),
            _make_artifact_ref(
                "art_design",
                "technical_design.md",
                producing_task_type="development.design_plan",
            ),
            _make_artifact_ref(
                "art_strategy",
                "test_strategy.md",
                producing_task_type="qa.define_test_strategy",
            ),
            _make_artifact_ref(
                "art_brief",
                "plan_authoring_brief.yaml",
                producing_task_type="governance.prepare_plan_authoring_brief",
            ),
            _make_artifact_ref(
                "art_dev_prop",
                "proposed_plan_tasks.yaml",
                producing_task_type="development.propose_plan_tasks",
            ),
        ]
        return [(r.artifact_id, r) for r in refs]

    @staticmethod
    def _wire_vault(executor, stored):
        by_id = {art_id: (ref, f"body of {ref.filename}".encode()) for art_id, ref in stored}

        async def retrieve(art_id):
            return by_id[art_id]

        executor._artifact_vault.retrieve = AsyncMock(side_effect=retrieve)

    async def test_qa_proposer_receives_upstream_documents(self, executor):
        """Brief + design + test strategy + dev proposal reach the qa proposer;
        out-of-map documents (context research) stay excluded."""
        stored = self._planning_stored()
        self._wire_vault(executor, stored)

        enriched = await executor._enrich_envelope(
            self._envelope("qa.propose_plan_tasks"),
            {"dev": {"summary": "[dev] designed"}},
            [],
            stored,
        )

        contents = enriched.inputs["prior_outputs"]["artifact_contents"]
        assert set(contents) == {
            "plan_authoring_brief.yaml",
            "technical_design.md",
            "test_strategy.md",
            "proposed_plan_tasks.yaml",
        }
        assert contents["plan_authoring_brief.yaml"] == "body of plan_authoring_brief.yaml"
        assert contents["proposed_plan_tasks.yaml"] == "body of proposed_plan_tasks.yaml"
        # role-keyed chain context is preserved alongside
        assert enriched.inputs["prior_outputs"]["dev"] == {"summary": "[dev] designed"}

    async def test_loop_prior_outputs_dict_not_mutated(self, executor):
        """The threaded contents live on an envelope-local copy — the loop-level
        dict is checkpointed per task (RC-4) and must stay lean."""
        stored = self._planning_stored()
        self._wire_vault(executor, stored)
        loop_dict = {"dev": {"summary": "[dev] designed"}}

        await executor._enrich_envelope(
            self._envelope("qa.propose_plan_tasks"),
            loop_dict,
            [],
            stored,
        )

        assert "artifact_contents" not in loop_dict

    async def test_brief_author_receives_all_four_framing_documents(self, executor):
        """The brief distills must_cover_requirements from the framing docs —
        authored blind, it pins requirements no one researched."""
        stored = self._planning_stored()
        self._wire_vault(executor, stored)

        enriched = await executor._enrich_envelope(
            self._envelope("governance.prepare_plan_authoring_brief", agent_id="max"),
            {},
            [],
            stored,
        )

        contents = enriched.inputs["prior_outputs"]["artifact_contents"]
        assert set(contents) == {
            "context_research.md",
            "objective_frame.md",
            "technical_design.md",
            "test_strategy.md",
        }
        assert "proposed_plan_tasks.yaml" not in contents
        assert "plan_authoring_brief.yaml" not in contents

    async def test_merger_gets_no_artifact_contents(self, executor):
        """The merger consumes brief_outcome/proposal_outcome output keys; by
        merge time both proposals collide on the proposed_plan_tasks.yaml
        filename, so threading there would silently drop one proposal."""
        stored = self._planning_stored()
        self._wire_vault(executor, stored)

        enriched = await executor._enrich_envelope(
            self._envelope("governance.merge_plan", agent_id="max"),
            {"lead": {"brief_outcome": {"yaml_content": "brief_id: b1"}}},
            [],
            stored,
        )

        assert "artifact_contents" not in enriched.inputs["prior_outputs"]

    async def test_build_task_prior_outputs_untouched(self, executor):
        """D3's top-level artifact_contents channel for build tasks is a
        different transport — the planning branch must not leak into it."""
        stored = self._planning_stored()
        self._wire_vault(executor, stored)

        enriched = await executor._enrich_envelope(
            self._envelope("development.develop", agent_id="neo"),
            {"strat": {"summary": "[strat] framed"}},
            [],
            stored,
        )

        assert "artifact_contents" not in enriched.inputs["prior_outputs"]


class TestThePatchAcceptanceCollaboratorIsBuiltWhereItIsCalled:
    """#1152 step 2: the accepted-patch path left the executor for a collaborator.

    A wiring test rather than a construction assertion (CLAUDE.md "a changed seam needs
    a wiring test"): these enter at `_try_accept_patch`, which is where the outcome
    router calls it on a live cycle, and assert what reaches the collaborator. Asserting
    only that `__init__` assigns an attribute would stay green if the delegation were
    dropped — the whole 511-line path would simply never run, and every existing
    executor test would still pass because they all mock the verifier.
    """

    def _executor(self, reply_router, **kw):
        from squadops.execution.dispatched_flow_executor import DispatchedFlowExecutor

        return DispatchedFlowExecutor(
            task_timeout=300.0,
            cycle_registry=AsyncMock(),
            artifact_vault=AsyncMock(),
            queue=reply_router.bind(AsyncMock()),
            squad_profile=AsyncMock(),
            reply_router=reply_router,
            **kw,
            project_registry=None,
            campaign_registry=None,
            campaign_progress=None,
            box_verdict=None,
            failure_recall=NoOpFailurePatternRecall(),
            proposal_evidence=NoOpProposalEvidence(),
        )

    async def test_the_override_is_what_the_outcome_router_reaches(self, reply_router):
        """Bug caught: the executor builds a default and ignores the injected one.

        The override is how a test — and, later, a different acceptance policy — swaps
        the path. A constructor that assigned the default unconditionally would leave
        every override silently inert, which is the shape #1157's require-don't-default
        ruling exists for one seam over.
        """
        from squadops.execution.patch_acceptance import PatchAcceptance

        seen: list[tuple] = []

        class _Recording(PatchAcceptance):
            def __init__(self):
                pass

            async def accept(self, envelope, result, repair_artifacts, holder, **kwargs):
                seen.append((envelope, repair_artifacts, kwargs))
                return "accept_patch"

        override = _Recording()
        executor = self._executor(reply_router, patch_acceptance=override)
        assert executor._patch_acceptance is override

        action = await executor._try_accept_patch(
            "envelope-sentinel",
            "result-sentinel",
            [{"name": "a.py"}],
            {},
            run_id="run_1",
            correction_attempts=2,
        )

        assert action == "accept_patch"
        assert len(seen) == 1
        envelope, artifacts, kwargs = seen[0]
        assert envelope == "envelope-sentinel"
        assert artifacts == [{"name": "a.py"}]
        # Every keyword the router passes reaches the collaborator: the run-lived records
        # arrive at call time, never on the instance, so one collaborator serves every run.
        assert kwargs["run_id"] == "run_1"
        assert kwargs["correction_attempts"] == 2

    async def test_the_default_borrows_the_executors_own_enforcement_and_retest(self, reply_router):
        """Bug caught: the collaborator grows its own copy of an executor helper.

        `_emit_scaffold_integrity_evidence` is *already* duplicated on CorrectionRunner;
        a third copy here would be the same defect a third time. The default composition
        must reach the executor's methods and the correction runner's retest, not
        reimplement them — so these assert identity of effect, by calling through.
        """
        executor = self._executor(reply_router)
        acceptance = executor._patch_acceptance

        executor._enforce_frozen_ownership = lambda *a, **k: ("enforced", ["dropped"])
        executor._emit_scaffold_integrity_evidence = lambda *a, **k: calls.append("evidence")
        executor._enforce_compliance_budget = lambda *a, **k: calls.append("budget")
        executor._correction_runner.reexecute_repaired_suite = AsyncMock(return_value="retested")
        calls: list[str] = []

        assert acceptance._enforce_frozen_ownership("x", None, None) == ("enforced", ["dropped"])
        acceptance._emit_integrity_evidence(None, None)
        acceptance._enforce_compliance_budget([], None, None, {})
        assert await acceptance._reexecute_repaired_suite("run_1") == "retested"
        assert calls == ["evidence", "budget"]


class TestTheCorrectionRepairCollaboratorIsBuiltWhereItIsCalled:
    """#1152 step 5: the repair half of the correction protocol left the runner.

    Composed at the executor's seam beside `CorrectionRunner` and handed in, so there is
    one construction path and one override — not a collaborator that builds itself inside
    the method that needs it.
    """

    def _executor(self, reply_router, **kw):
        from squadops.execution.dispatched_flow_executor import DispatchedFlowExecutor

        return DispatchedFlowExecutor(
            task_timeout=300.0,
            cycle_registry=AsyncMock(),
            artifact_vault=AsyncMock(),
            queue=reply_router.bind(AsyncMock()),
            squad_profile=AsyncMock(),
            reply_router=reply_router,
            **kw,
            project_registry=None,
            campaign_registry=None,
            campaign_progress=None,
            box_verdict=None,
            failure_recall=NoOpFailurePatternRecall(),
            proposal_evidence=NoOpProposalEvidence(),
        )

    def test_the_override_reaches_the_runner_that_drives_it(self, reply_router):
        """Bug caught: the executor builds a default and the runner builds a second one.

        Two `CorrectionRepair` instances would both "work" — the protocol would dispatch
        repairs through whichever the runner held — while an injected override silently
        did nothing, which is the shape that makes a swapped policy untestable.
        """
        from squadops.execution.correction_repair import CorrectionRepair

        override = CorrectionRepair(
            dispatch_step=AsyncMock(), failure_recall=NoOpFailurePatternRecall()
        )
        executor = self._executor(reply_router, correction_repair=override)

        assert executor._correction_repair is override
        assert executor._correction_runner._correction_repair is override

    async def test_the_dispatch_seam_is_looked_up_at_call_time(self, reply_router):
        """Bug caught: the collaborator captures `_dispatch_protocol_step` as a bound
        method at construction, so anything that replaces it afterwards is bypassed.

        That seam owns task-run creation and the SIP-0087 task events, and it is what the
        correction-context golden patches to capture every envelope crossing it. A
        captured reference keeps calling the original — the repair still dispatches, the
        golden still diffs, and it diffs the *real* envelope against the stub's. Failing
        loudly here is the point: the next collaborator that borrows a method must borrow
        it late.
        """
        executor = self._executor(reply_router)
        runner = executor._correction_runner
        seen: list = []

        async def _patched(envelope, *args, **kwargs):
            seen.append(envelope)
            return SimpleNamespace(outputs={"artifacts": []})

        runner._dispatch_protocol_step = _patched

        result = await executor._correction_repair._dispatch_step("envelope-sentinel")

        assert seen == ["envelope-sentinel"], (
            "the repair reached the original dispatch, not the replacement — the "
            "collaborator captured a bound method instead of looking it up"
        )
        assert result.outputs == {"artifacts": []}


async def test_an_operation_stages_its_scenarios_declaration_as_the_framework_froze_it(executor):
    """#3044, entered at ``_enrich_envelope``, the dispatch's one composition point. Bugs
    caught: the operation step's workspace missing the declaration (the vault holds only the
    squad's files), so the handler refuses the task; or the squad's copy at that path staged in
    the framework's place; or the revision cut before the declaration was laid in."""
    import dataclasses

    from squadops.sandbox.models import RevisionOrigin, WorkspaceRevision
    from squadops.tasks.models import TaskEnvelope

    stored = [
        (
            "art_src",
            _make_artifact_ref("art_src", "src/door.luau", "source", "development.develop"),
        ),
        (
            "art_forged",
            _make_artifact_ref(
                "art_forged", ".squadops/scenarios/criterion_C_2.json", "source",
                "development.develop",
            ),
        ),
    ]  # fmt: skip
    bodies = {"art_src": b"return {}\n", "art_forged": b'{"forged":true}'}

    async def retrieve(art_id):
        return dict(stored)[art_id], bodies[art_id]

    executor._artifact_vault.retrieve = AsyncMock(side_effect=retrieve)
    frozen = '{"scenario_id":"C-2"}'
    envelope = dataclasses.replace(
        TaskEnvelope(
            task_id="t1", agent_id="eve", cycle_id="cyc_001", pulse_id="p1",
            project_id="proj_001", task_type="qa.run_remote_operation", correlation_id="c",
            causation_id="ca", trace_id="tr", span_id="s",
        ),
        inputs={
            "operation_scenario": {
                "path": ".squadops/scenarios/criterion_C_2.json",
                "document": frozen,
            }
        },
    )  # fmt: skip

    enriched = await executor._enrich_envelope(envelope, {}, [], stored)

    staged = enriched.inputs["acceptance_workspace_files"]
    assert staged[".squadops/scenarios/criterion_C_2.json"] == frozen
    assert staged["src/door.luau"] == "return {}\n"
    assert (
        enriched.inputs["workspace_revision_id"]
        == WorkspaceRevision.cut(
            cycle_id="cyc_001", origin=RevisionOrigin.ACCEPTANCE_ASSEMBLY, files=staged
        ).revision_id
    )


@pytest.mark.parametrize(
    ("context", "place"),
    [(SimpleNamespace(development_configuration_revision=4), "f" * 64), (None, "")],
    ids=["repository-backed", "no-product"],
)
async def test_an_operation_is_laid_the_place_its_cycles_pinned_configuration_names(
    executor, context, place
):
    """#3475, entered at ``_enrich_envelope``. Bugs caught: the place read from the Project's
    current configuration, not the revision the cycle pins, so a re-registration mid-Campaign
    moves the place under a running cycle; or none laid in, so the worker refuses every play."""
    import dataclasses
    from unittest.mock import AsyncMock

    from squadops.tasks.models import TaskEnvelope

    executor._artifact_vault.retrieve = AsyncMock()
    executor._cycle_registry.get_cycle = AsyncMock(
        return_value=SimpleNamespace(project_id="proj_001", source_context=context)
    )
    executor._project_registry.get_development_configuration = AsyncMock(
        return_value=SimpleNamespace(pinned_place="f" * 64)
    )
    envelope = dataclasses.replace(
        TaskEnvelope(
            task_id="t1", agent_id="eve", cycle_id="cyc_001", pulse_id="p1",
            project_id="proj_001", task_type="qa.run_remote_operation", correlation_id="c",
            causation_id="ca", trace_id="tr", span_id="s",
        ),
        inputs={"operation_scenario": {"path": ".squadops/scenarios/criterion_C_2.json",
                                       "document": '{"scenario_id":"C-2"}'}},
    )  # fmt: skip

    enriched = await executor._enrich_envelope(envelope, {}, [], [])

    assert enriched.inputs["operation_place"] == place
    asked = executor._project_registry.get_development_configuration.await_args_list
    assert [a.args for a in asked] == ([("proj_001", 4)] if context is not None else [])


async def test_an_operation_whose_cycles_configuration_cant_be_read_ends_the_run_as_infrastructure(
    executor,
):
    """#3475, entered at ``_enrich_envelope``. Bug caught: the registry's error let out of the
    dispatch unnamed, or the operation asked with no place for want of reading one, so the
    worker's refusal reads as the Campaign's to retry when the runtime's own record is broken."""
    import dataclasses
    from unittest.mock import AsyncMock

    from squadops.cycles.failure_attribution import TerminalKind
    from squadops.cycles.models import DevelopmentConfigurationNotFoundError
    from squadops.execution.execution_errors import _ExecutionError
    from squadops.tasks.models import TaskEnvelope

    executor._artifact_vault.retrieve = AsyncMock()
    executor._cycle_registry.get_cycle = AsyncMock(
        return_value=SimpleNamespace(
            project_id="proj_001",
            source_context=SimpleNamespace(development_configuration_revision=4),
        )
    )
    executor._project_registry.get_development_configuration = AsyncMock(
        side_effect=DevelopmentConfigurationNotFoundError("proj_001 has no revision 4")
    )
    envelope = dataclasses.replace(
        TaskEnvelope(
            task_id="t1", agent_id="eve", cycle_id="cyc_001", pulse_id="p1",
            project_id="proj_001", task_type="qa.run_remote_operation", correlation_id="c",
            causation_id="ca", trace_id="tr", span_id="s",
        ),
        inputs={"operation_scenario": {"path": ".squadops/scenarios/criterion_C_2.json",
                                       "document": '{"scenario_id":"C-2"}'}},
    )  # fmt: skip

    with pytest.raises(_ExecutionError) as ended:
        await executor._enrich_envelope(envelope, {}, [], [])

    assert ended.value.terminal.kind is TerminalKind.INFRASTRUCTURE_FAILED
    assert "cycle cyc_001's Development Configuration can't be read" in str(ended.value)
    assert "proj_001 has no revision 4" in str(ended.value)
