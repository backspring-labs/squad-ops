"""The authoring replay runner (SIP-0110 §0.11; slice 2, #2106), entered at ``replay`` with a proposal
envelope captured as the live agent captures it, the real handler and prompt assets, and a scripted
model.

What bugs would these catch? A case authored before its instrument validity is checked; a memory
arm whose prompt differs from the baseline by more than the lessons; an authoring that records an
envelope or writes anywhere but its own records (isolation); a scheduled arm silently skipped.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

from squadops.llm.models import ChatMessage
from squadops.memory.authoring_envelope import envelope_id
from tests.unit.capabilities.test_strategy_propose_increment import _REFERENCE, _fenced
from tests.unit.memory.test_authoring_reconstruct import _captured_envelope, _tools

pytestmark = [pytest.mark.domain_memory]

_SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "dev" / "authoring_replay.py"
_spec = importlib.util.spec_from_file_location("authoring_replay", _SCRIPT)
_module = importlib.util.module_from_spec(_spec)
sys.modules["authoring_replay"] = _module
_spec.loader.exec_module(_module)


class _Model:
    default_model = "m"

    def __init__(self) -> None:
        self.asked = 0

    async def chat_stream_with_usage(self, messages, **kwargs):
        self.asked += 1
        return ChatMessage(role="assistant", content=_fenced(_REFERENCE))


def _payload(envelope: dict, **change) -> dict:
    envelope = {**envelope, "envelope_id": envelope_id(envelope)}
    return {
        "experiment_id": "proposals-v1",
        "cases": [envelope],
        "lessons": [{"revision_id": "pat_a@1", "text": "Name the manifest element it checks."}],
        "case_lessons": {envelope["envelope_id"]: ["pat_a@1"]},
        "static_guidance": "Check the manifest before naming a criterion.",
        "arms": ["baseline", "scoped_memory", "static_guidance"],
        "schedule": [
            [envelope["envelope_id"], "scoped_memory", 0],
            [envelope["envelope_id"], "baseline", 0],
            [envelope["envelope_id"], "static_guidance", 0],
        ],
        **change,
    }


async def test_a_valid_case_is_authored_under_every_scheduled_arm_and_writes_nowhere():
    envelope = await _captured_envelope()
    registry, prompt_service, renderer = _tools()
    model = _Model()

    records = await _module.replay(_payload(envelope), registry, prompt_service, renderer, model)

    [check] = [r for r in records if r["record"] == "validity"]
    authored = [r for r in records if r["record"] == "authoring"]
    assert (check["baseline_exact"], check["memory_differs_only_by_its_section"]) == (True, True)
    assert [r["arm"] for r in authored] == ["scoped_memory", "baseline", "static_guidance"]
    assert all(r["success"] and r["artifacts"] for r in authored)
    assert len({r["calls"][0]["messages_sha256"] for r in authored}) == 3  # three prompts
    assert model.asked == 3


async def test_the_baseline_authoring_records_that_its_call_was_the_captured_prompt():
    """Bug caught: a call record hashed differently from the envelope, so the scored baseline's
    fidelity cannot be read from the records (the exploratory run's first records, #2106); or a
    baseline whose real call is not the capture. Only the baseline claims it."""
    envelope = await _captured_envelope()
    registry, prompt_service, renderer = _tools()

    records = await _module.replay(_payload(envelope), registry, prompt_service, renderer, _Model())

    by_arm = {r["arm"]: r for r in records if r["record"] == "authoring"}
    assert by_arm["baseline"]["calls"][0]["messages_sha256"] == envelope["messages_sha256"]
    assert by_arm["baseline"]["first_call_is_the_capture"] is True
    assert [arm for arm, r in by_arm.items() if "first_call_is_the_capture" in r] == ["baseline"]
    assert by_arm["scoped_memory"]["calls"][0]["messages_sha256"] != envelope["messages_sha256"]


async def test_a_case_whose_reproduction_differs_is_reported_and_never_authored():
    """Bug caught: a replay scored on an envelope whose inputs no longer produce its prompt, so the
    baseline arm authors from a different prompt than the model saw."""
    envelope = await _captured_envelope()
    envelope["inputs"]["prd"] = "## Expansion Tier 1\n1. Something else entirely"
    registry, prompt_service, renderer = _tools()
    model = _Model()

    records = await _module.replay(_payload(envelope), registry, prompt_service, renderer, model)

    [check] = records
    assert (check["record"], check["valid"], check["baseline_exact"]) == ("validity", False, False)
    assert model.asked == 0


async def test_validity_only_checks_without_calling_the_model():
    envelope = await _captured_envelope()
    registry, prompt_service, renderer = _tools()
    model = _Model()

    records = await _module.replay(
        _payload(envelope, validity_only=True), registry, prompt_service, renderer, model
    )

    assert [r["record"] for r in records] == ["validity"] and model.asked == 0


# --- skills cases (SIP-0116 §17p) ------------------------------------------------------------

_STOP_LINE = "no scenario: the total shows itself as a sound, which roblox-studio/1 can't observe"


class _SkilledModel:
    """Answers a prompt that shows the scenario skill with ``with_skill``, and any other with the
    reference proposal."""

    default_model = "m"

    def __init__(self, with_skill: str) -> None:
        self.with_skill = with_skill
        self.prompts: list[str] = []

    async def chat_stream_with_usage(self, messages, **kwargs):
        prompt = "\n".join(m.content for m in messages)
        self.prompts.append(prompt)
        skilled = "Play scenarios for a Roblox game" in prompt
        return ChatMessage(
            role="assistant", content=self.with_skill if skilled else _fenced(_REFERENCE)
        )


def _skills_payload(envelope: dict, **case) -> dict:
    envelope = {**envelope, "envelope_id": envelope_id(envelope) + "#strategy-case"}
    return {
        "experiment_id": "roblox-skills-v1",
        "cases": [envelope],
        "arms": ["baseline", "skills"],
        "schedule": [
            [envelope["envelope_id"], "skills", 0],
            [envelope["envelope_id"], "baseline", 0],
        ],
        "skill_cases": {
            envelope["envelope_id"]: {
                "case": "strategy-case",
                "skillset": "roblox-increment-design",
                "swaps": [],
                **case,
            }
        },
    }


async def test_a_skills_case_is_authored_with_and_without_the_skills_its_cycle_would_hand():
    """Entered at ``replay`` with a captured proposal, the real handler and prompt assets and the
    packaged skillsets. Bug caught: a skills arm that hands the task no skill, or changes its
    prompt elsewhere, so the comparison isn't the skill's."""
    envelope = await _captured_envelope()
    model = _SkilledModel(_fenced(_REFERENCE))

    records = await _module.replay(_skills_payload(envelope), *_tools(), model)

    [check] = [r for r in records if r["record"] == "validity"]
    assert (check["case"], check["capture_checked"], check["valid"]) == (
        "strategy-case",
        True,
        True,
    )
    assert (check["baseline_exact"], check["skills_differ_only_by_their_section"]) == (True, True)
    assert list(check["skills"]) == ["roblox-increment-design/play-scenario-authoring"]
    assert check["prompt_chars"]["skills"] > check["prompt_chars"]["baseline"] > 0
    by_arm = {r["arm"]: r for r in records if r["record"] == "authoring"}
    assert sorted(by_arm) == ["baseline", "skills"]
    assert by_arm["baseline"]["first_call_is_the_capture"] is True
    assert [r["skill_stop"] for r in by_arm.values()] == [None, None]
    assert all(r["success"] and r["case"] == "strategy-case" for r in by_arm.values())
    # A proposal's task names no expected file, and the record says so rather than leaving it out.
    assert [r["expected_artifacts"] for r in by_arm.values()] == [[], []]
    # A proposal has no suite to hand to a product's runner, and the record says so (#3150).
    assert [r["left_to_the_product_runner"] for r in by_arm.values()] == [False, False]
    assert sum("Play scenarios for a Roblox game" in p for p in model.prompts) == 1


async def test_a_skills_arm_answered_with_its_skills_stop_records_the_stop_and_asks_once():
    """Bug caught: the stop lost between ``_llm_call`` and the record, so a stop case can only be
    judged by the handler's failure, which any refusal also produces."""
    envelope = await _captured_envelope()
    model = _SkilledModel(f"`{_STOP_LINE}`")

    records = await _module.replay(_skills_payload(envelope), *_tools(), model)

    by_arm = {r["arm"]: r for r in records if r["record"] == "authoring"}
    assert by_arm["skills"]["success"] is False
    assert by_arm["skills"]["skill_stop"] == {
        "skillset": "roblox-increment-design",
        "skill": "play-scenario-authoring",
        "opening": "no scenario:",
        "line": _STOP_LINE,
    }
    assert len(by_arm["skills"]["calls"]) == 1
    assert (by_arm["baseline"]["success"], by_arm["baseline"]["skill_stop"]) == (True, None)


async def test_a_swapped_case_is_checked_against_its_own_baseline_and_claims_no_capture():
    """Bug caught: a swapped case failing validity because its prompt isn't the capture's (so no
    swapped case could ever run), or its baseline claiming to be the captured prompt."""
    envelope = await _captured_envelope()
    path = ["resolved_config", "campaign_proposal", "objective", "statement"]
    swaps = [{"path": path, "value": "A chime plays when a run is saved."}]
    model = _SkilledModel(_fenced(_REFERENCE))

    records = await _module.replay(_skills_payload(envelope, swaps=swaps), *_tools(), model)

    [check] = [r for r in records if r["record"] == "validity"]
    assert (check["capture_checked"], check["baseline_exact"], check["valid"]) == (
        False,
        None,
        True,
    )
    assert check["skills_differ_only_by_their_section"] is True
    by_arm = {r["arm"]: r for r in records if r["record"] == "authoring"}
    assert "first_call_is_the_capture" not in by_arm["baseline"]
    assert all("A chime plays when a run is saved." in p for p in model.prompts)
    assert len(model.prompts) == 2


@pytest.mark.parametrize(
    ("case", "says"),
    [
        ({"skillset": "roblox-studio-qa"}, "is for qa, not"),
        ({"skillset": "absent"}, "holds no skillset absent"),
        ({"swaps": [{"path": ["absent"], "value": "x"}]}, "hold no absent to swap"),
        ({"vocabulary_skillset": "roblox-studio-qa"}, "hold no product_proposal"),
    ],
    ids=["another-roles-skillset", "unknown-skillset", "a-swap-of-nothing", "nowhere-for-it"],
)
async def test_a_skills_case_that_cant_be_built_is_reported_and_never_authored(case, says):
    """Bug caught: a mistyped case authored anyway, with no skills or with the capture's own
    task, and recorded under the case's name."""
    envelope = await _captured_envelope()
    model = _SkilledModel(_fenced(_REFERENCE))

    records = await _module.replay(_skills_payload(envelope, **case), *_tools(), model)

    [check] = records
    assert (check["record"], check["valid"]) == ("validity", False)
    assert says in check["reason"]
    assert model.prompts == []


# --- a capture taken with the equipment (SIP-0116 §17ac, #3435) -------------------------------

_CAPTURED_COPY = "CAPTURED-COPY-ONLY"


async def _equipped_capture(*, fixture_reader: bool = False) -> dict:
    """A proposal captured as a cycle on a mapped place captures it today: with its skills (the
    captured copy marked, so a prompt shows which copy it was built from), its scenario reader's
    vocabulary and the place's map. The reader is the packaged Roblox one, or with
    ``fixture_reader`` the fixture's, which no packaged skillset keeps."""
    from adapters.remote_execution.fixture_operation_runner import VOCABULARY
    from squadops.capabilities.handlers.planning.proposal import StrategyProposeIncrementHandler
    from squadops.capabilities.skillsets import load_skillsets
    from squadops.cycles.skillset_replay import task_equipment
    from squadops.tasks.task_types import TaskType
    from tests.unit.capabilities import test_strategy_propose_product_increment as product
    from tests.unit.capabilities.test_authoring_capture import _dispatched, _executor
    from tests.unit.remote_execution.place_map_fixture import door_map

    equipment = task_equipment(
        load_skillsets(),
        skillset="roblox-increment-design",
        role="strat",
        agent_id="nat",
        task_type=TaskType.STRATEGY_PROPOSE_INCREMENT.value,
        vocabulary_skillset="roblox-studio-qa",
    )
    inputs = product._inputs()
    inputs["prd"] = "Tally adds up a ledger and reports it."
    inputs["skills"] = equipment.skills
    inputs["skills"][0]["files"]["SKILL.md"] += f"\n{_CAPTURED_COPY}\n"
    vocabulary = VOCABULARY.to_document() if fixture_reader else equipment.scenario_vocabulary
    inputs["product_proposal"]["scenario_vocabulary"] = vocabulary
    inputs["product_proposal"]["place_map"] = {**door_map(), "reader": vocabulary["reader"]}
    ports = product._ctx(product._fenced(product._REQUEST)).ports
    result = await _executor(StrategyProposeIncrementHandler(), ports).execute(
        _dispatched(TaskType.STRATEGY_PROPOSE_INCREMENT, inputs)
    )
    assert result.authoring_envelope is not None
    assert _CAPTURED_COPY in result.authoring_envelope["messages"][-1]["content"]
    return result.authoring_envelope


async def test_a_capture_taken_with_its_skills_and_a_map_is_replayed_against_itself_less_them():
    """Entered at ``replay`` with a proposal captured holding its skills, its reader's vocabulary
    and a place map, as every capture since the skillsets shipped does. Bug caught (#3435): the
    capture refused as "no baseline", so a skill could only be replayed on prompts older than the
    map; or a baseline that kept the captured skills, or a skills arm built from the captured copy
    rather than the image's."""
    envelope = await _equipped_capture()
    model = _SkilledModel(_fenced(_REFERENCE))

    records = await _module.replay(
        _skills_payload(envelope, vocabulary_skillset="roblox-studio-qa"), *_tools(), model
    )

    [check] = [r for r in records if r["record"] == "validity"]
    assert check["valid"] is True, check
    assert (check["baseline"], check["equipment_taken_out"], check["kept_in_baseline"]) == (
        "the capture less its equipment",
        ["skills", "product_proposal.scenario_vocabulary"],
        ["product_proposal.scenario_vocabulary"],
    )
    # The instrument still reproduces the capture, from the capture's own skills.
    assert (check["capture_checked"], check["baseline_exact"]) == (True, True)
    assert check["skills_differ_only_by_their_section"] is True
    by_arm = {r["arm"]: r for r in records if r["record"] == "authoring"}
    assert sorted(by_arm) == ["baseline", "skills"]
    # A baseline that isn't the captured prompt makes no claim to be it.
    assert "first_call_is_the_capture" not in by_arm["baseline"]
    skilled = [p for p in model.prompts if "Play scenarios for a Roblox game" in p]
    bare = [p for p in model.prompts if "Play scenarios for a Roblox game" not in p]
    assert skilled and bare
    assert not any(_CAPTURED_COPY in p for p in model.prompts)
    assert all("### The place's map, read on tree" in p for p in model.prompts)


async def test_a_capture_whose_map_another_reader_read_is_reported_with_the_handlers_reason():
    """Bug caught: an arm whose task ends before its model call recorded as an invalid case with
    no reason (its prompts 0 characters), or authored anyway under a reader that didn't read the
    map."""
    envelope = await _equipped_capture(fixture_reader=True)
    model = _SkilledModel(_fenced(_REFERENCE))

    records = await _module.replay(
        _skills_payload(envelope, vocabulary_skillset="roblox-studio-qa"), *_tools(), model
    )

    [check] = records
    assert (check["record"], check["valid"]) == ("validity", False)
    assert check["reason"].startswith("the baseline arm's task ended before its model call: ")
    assert "the place map was read by fixture/1" in check["reason"]
    assert model.prompts == []


async def test_a_capture_with_no_equipment_keeps_its_baseline_as_captured():
    """Bug caught: the record of an older capture's replay saying its baseline was rebuilt, or
    losing the claim that its first call is the captured prompt."""
    envelope = await _captured_envelope()

    records = await _module.replay(
        _skills_payload(envelope), *_tools(), _SkilledModel(_fenced(_REFERENCE))
    )

    [check] = [r for r in records if r["record"] == "validity"]
    assert (check["baseline"], check["equipment_taken_out"], check["kept_in_baseline"]) == (
        "as captured",
        [],
        [],
    )
    [baseline] = [r for r in records if r["record"] == "authoring" and r["arm"] == "baseline"]
    assert baseline["first_call_is_the_capture"] is True
