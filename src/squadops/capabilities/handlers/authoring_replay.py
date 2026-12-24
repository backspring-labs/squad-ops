"""The authoring replay, run in the agent of the envelopes' role (SIP-0110 §0.11; slice 2, #2106).
Until §5at (#3205) this was a script copied into the agent's container; that script
(``scripts/dev/authoring_replay.py``) is now this module's entry point there, and a dispatched
replay calls the same functions.

For each case it first checks **instrument validity**: the baseline arm, re-run up to its model call,
sends exactly the captured prompt, and the memory arm's prompt differs from it only by the lessons'
section. A case that fails is reported and never authored. Then each scheduled ``(case, arm,
generation)`` is authored for real, with the image's own handler, prompt assets and model port, and
its prompt, the model's replies and the handler's outputs are recorded.

**A skills case** (SIP-0116 §17p; ``payload["skill_cases"]``) is authored under two arms: the
baseline, and the task handed the skills its cycle would hand it if its development profile
required the case's skillset. Its equipment is built here, from the image's own packaged
skillsets. A case with swaps has no capture behind its prompt, so only an unswapped case is
checked against one; every case's skills arm must differ from its baseline by the skills'
section alone, with the list of its item's sentences where a skill declares that rule (§17ag).
Each authoring records the declared stop its model answered with, if any.

**A capture taken with the equipment** (§17ac, #3435: every capture since the skillsets shipped)
has its captured skills taken out for the baseline, and the skills arm is handed the image's own
in their place. The scenario reader's vocabulary is the image's in both arms: a prompt that
carries a place map can't be built without one. The validity record says how the baseline was
made, and such a baseline never claims to be the captured prompt.

**Isolation:** nothing here touches a store. The context carries no authoring capture, so no
envelope is recorded, and the records go only to the caller.
"""

from __future__ import annotations

import copy
from types import SimpleNamespace
from typing import Any

from squadops.campaigns.change_request import PRODUCT_PROPOSAL_INPUT
from squadops.capabilities.handlers.authoring_reconstruct import _Captured, _StopAtTheCall
from squadops.capabilities.handlers.context import ExecutionContext
from squadops.capabilities.handlers.cross_cycle_lessons import cross_cycle_lessons_section
from squadops.capabilities.handlers.item_sentences import item_sentences_section
from squadops.capabilities.handlers.skills import skills_section
from squadops.capabilities.skill_stops import SkillStop
from squadops.capabilities.skillsets import SKILLS_INPUT, load_skillsets
from squadops.cycles.skillset_replay import task_equipment
from squadops.llm.exceptions import MODEL_SERVER_AWAY, LLMUnreachableError
from squadops.memory.authoring_envelope import (
    AuthoringReplayEnvelope,
    inputs_as_handed,
    messages_digest,
)
from squadops.memory.authoring_envelope import envelope_id as id_of
from squadops.memory.replay import (
    Arm,
    ReplayLesson,
    arm_inputs,
    equipped,
    less_equipment,
    swapped_inputs,
    validity,
)

#: How a skills case's baseline was made, as its validity record says it (SIP-0116 §17ac).
BASELINE_AS_CAPTURED = "as captured"
BASELINE_LESS_EQUIPMENT = "the capture less its equipment"


class _Recording:
    """The model port, recording every call's messages and reply."""

    def __init__(self, llm: Any) -> None:
        self._llm = llm
        self.default_model = getattr(llm, "default_model", None)
        self.calls: list[dict[str, Any]] = []

    async def chat_stream_with_usage(self, messages: list[Any], **kwargs: Any) -> Any:
        reply = await self._llm.chat_stream_with_usage(messages, **kwargs)
        self._record(messages, reply)
        return reply

    async def chat(self, messages: list[Any], **kwargs: Any) -> Any:
        reply = await self._llm.chat(messages, **kwargs)
        self._record(messages, reply)
        return reply

    def _record(self, messages: list[Any], reply: Any) -> None:

        # The envelope's own digest, so a baseline call reads against its case's messages_sha256.
        self.calls.append(
            {
                "messages_sha256": messages_digest(
                    [{"role": m.role, "content": m.content} for m in messages]
                ),
                "reply": str(getattr(reply, "content", reply)),
            }
        )


def _context(envelope: dict, llm: Any, prompt_service: Any, renderer: Any) -> Any:

    ports = SimpleNamespace(
        llm=llm,
        prompt_service=prompt_service,
        request_renderer=renderer,
        llm_observability=None,
        filesystem=None,
        queue=None,
        metrics=None,
        events=None,
    )
    return ExecutionContext.create(
        agent_id=envelope["agent_id"],
        role_id=envelope["role"],
        task_id=envelope["task_id"],
        cycle_id=envelope["cycle_id"],
        ports=ports,  # type: ignore[arg-type]
        project_id=envelope["project_id"],
    )


async def _prompt(handler: Any, envelope: dict, inputs: dict, prompt_service: Any, renderer: Any):
    """What the handler would send for ``inputs``, stopped at the model call."""
    context = _context(envelope, _StopAtTheCall(), prompt_service, renderer)
    try:
        await handler.handle(context, copy.deepcopy(inputs))
    except _Captured as stop:
        return [m.content for m in stop.messages]
    return None


async def _arm_prompt(
    arm: Arm, handler: Any, envelope: dict, inputs: dict, prompt_service: Any, renderer: Any
) -> list[str]:
    """An arm's prompt. A task that ends before its model call is refused with what it said: an
    arm's inputs the handler can't build a prompt from (a place map another reader read) would
    otherwise be an invalid case with no reason."""
    context = _context(envelope, _StopAtTheCall(), prompt_service, renderer)
    try:
        result = await handler.handle(context, copy.deepcopy(inputs))
    except _Captured as stop:
        return [m.content for m in stop.messages]
    said = getattr(result, "error", None) or "it gave no error"
    raise ValueError(f"the {arm.value} arm's task ended before its model call: {said}")


async def _skill_case(
    envelope_id: str,
    envelope: dict,
    case: dict,
    handler: Any,
    prompt_service: Any,
    renderer: Any,
    catalog: Any,
    experiment: str,
) -> tuple[dict, dict[str, dict]]:
    """One skills case's validity record, and its inputs by arm (empty when it isn't valid).

    A case that can't be built as written (a swap that changes nothing, a skillset that loads
    no skill for the task) is reported with its reason and never authored."""

    swaps = case.get("swaps") or []
    record: dict[str, Any] = {
        "record": "validity",
        "envelope_id": envelope_id,
        "case": case["case"],
        "capture_checked": not swaps,
    }
    try:
        own = swapped_inputs(envelope["inputs"], swaps) if swaps else envelope["inputs"]
        equipment = task_equipment(
            catalog,
            skillset=case["skillset"],
            role=envelope["role"],
            agent_id=envelope["agent_id"],
            task_type=envelope["task_type"],
            vocabulary_skillset=case.get("vocabulary_skillset") or "",
        )
        handed: list[tuple[tuple[str, ...], Any]] = [((SKILLS_INPUT,), equipment.skills)]
        if equipment.scenario_vocabulary is not None:
            handed.append(
                ((PRODUCT_PROPOSAL_INPUT, "scenario_vocabulary"), equipment.scenario_vocabulary)
            )
        bare, taken = less_equipment(own, [path for path, _ in handed])
        # The capture's cycle had a scenario reader: both arms keep one, the image's own.
        reader = [
            (path, value)
            for path, value in handed
            if path != (SKILLS_INPUT,) and ".".join(path) in taken
        ]
        record["baseline"] = BASELINE_LESS_EQUIPMENT if taken else BASELINE_AS_CAPTURED
        record["equipment_taken_out"] = taken
        record["kept_in_baseline"] = [".".join(path) for path, _ in reader]
        inputs = {
            Arm.BASELINE.value: equipped(
                arm_inputs(bare, Arm.BASELINE, experiment_id=experiment), reader
            ),
            Arm.SKILLS.value: arm_inputs(
                bare, Arm.SKILLS, experiment_id=experiment, equipment=handed
            ),
        }
        baseline = await _arm_prompt(
            Arm.BASELINE, handler, envelope, inputs[Arm.BASELINE.value], prompt_service, renderer
        )
        skills = await _arm_prompt(
            Arm.SKILLS, handler, envelope, inputs[Arm.SKILLS.value], prompt_service, renderer
        )
    except ValueError as exc:
        return {**record, "valid": False, "reason": str(exc)}, {}
    # A skill that declares a coverage rule adds the item's sentences too (§17ag), higher up in
    # the prompt than its own section.
    section = await item_sentences_section(renderer, inputs[Arm.SKILLS.value])
    section += await skills_section(renderer, inputs[Arm.SKILLS.value])
    if swaps:
        # No capture stands behind a swapped prompt, so there is nothing to reproduce.
        captured = reproduced = baseline
    else:
        captured = [m["content"] for m in envelope["messages"]]
        reproduced = await _prompt(
            handler,
            envelope,
            inputs_as_handed(AuthoringReplayEnvelope.from_dict(envelope)),
            prompt_service,
            renderer,
        )
    verdict = validity(captured, reproduced or [], baseline, skills, section)
    record.update(
        {
            "baseline_exact": verdict.baseline_exact if not swaps else None,
            "skills_differ_only_by_their_section": verdict.memory_differs_only_by_its_section,
            "valid": verdict.valid,
            "skills": equipment.digests(),
            "prompt_chars": {
                "baseline": sum(len(m) for m in baseline),
                "skills": sum(len(m) for m in skills),
            },
        }
    )
    return record, inputs if record["valid"] else {}


def _refuse_an_authoring_no_model_answered(context: ExecutionContext) -> None:
    """#3799: a model server that stayed away says nothing of the arm. Recorded as its failed
    authoring, it would be read as one, and each authoring left would wait as long."""
    block = context.infrastructure_block or {}
    if block.get("reason") == MODEL_SERVER_AWAY:
        raise LLMUnreachableError(block["message"])


async def replay(
    payload: dict,
    registry: Any,
    prompt_service: Any,
    renderer: Any,
    llm: Any,
    catalog: Any = None,
) -> list[dict]:
    """The experiment's records: each case's validity, then each scheduled authoring.
    ``catalog`` is the skillsets a skills case's equipment is built from: the image's own
    packaged ones when it isn't given."""
    # deferred (pair): hoisting it would make capabilities and execution import each other at load
    from squadops.execution.product_suite import left_to_the_product_runner

    experiment = payload["experiment_id"]
    lessons_by_id = {
        lesson["revision_id"]: ReplayLesson(lesson["revision_id"], lesson["text"], ())
        for lesson in payload.get("lessons", [])
    }
    cases = {e.get("envelope_id") or id_of(e): e for e in payload["cases"]}
    skill_cases = payload.get("skill_cases") or {}
    if skill_cases and catalog is None:
        catalog = load_skillsets()
    records: list[dict] = []
    valid: set[str] = set()
    inputs_of: dict[tuple[str, str], dict] = {}
    for envelope_id, envelope in cases.items():
        handler = registry.get(envelope["task_type"])
        if envelope_id in skill_cases:
            check, by_arm = await _skill_case(
                envelope_id,
                envelope,
                skill_cases[envelope_id],
                handler,
                prompt_service,
                renderer,
                catalog,
                experiment,
            )
            records.append(check)
            if check["valid"]:
                valid.add(envelope_id)
            inputs_of.update({(envelope_id, arm): held for arm, held in by_arm.items()})
            continue
        own = envelope["inputs"]
        lessons = [lessons_by_id[r] for r in payload.get("case_lessons", {}).get(envelope_id, [])]
        arms = [Arm(a) for a in payload["arms"]]
        for arm in arms:
            if arm is Arm.SCOPED_MEMORY and not lessons:
                continue
            inputs_of[(envelope_id, arm.value)] = arm_inputs(
                own,
                arm,
                experiment_id=experiment,
                lessons=lessons,
                static_guidance=payload.get("static_guidance", ""),
            )
        handed = inputs_as_handed(AuthoringReplayEnvelope.from_dict(envelope))
        reproduced = await _prompt(handler, envelope, handed, prompt_service, renderer)
        baseline = (
            reproduced
            if handed == own
            else await _prompt(handler, envelope, own, prompt_service, renderer)
        )
        memory_inputs = inputs_of.get((envelope_id, Arm.SCOPED_MEMORY.value))
        memory = (
            await _prompt(handler, envelope, memory_inputs, prompt_service, renderer)
            if memory_inputs
            else None
        )
        section = (
            await cross_cycle_lessons_section(renderer, memory_inputs) if memory_inputs else ""
        )
        captured = [m["content"] for m in envelope["messages"]]
        verdict = validity(captured, reproduced or [], baseline or [], memory, section)
        records.append(
            {
                "record": "validity",
                "envelope_id": envelope_id,
                "baseline_exact": verdict.baseline_exact,
                "memory_differs_only_by_its_section": verdict.memory_differs_only_by_its_section,
                "valid": verdict.valid,
            }
        )
        if verdict.valid:
            valid.add(envelope_id)
    if payload.get("validity_only"):
        return records
    # A baseline made by taking the capture's equipment out isn't the captured prompt (§17ac).
    rebuilt = {r["envelope_id"] for r in records if r.get("baseline") == BASELINE_LESS_EQUIPMENT}
    for envelope_id, arm_name, generation in payload["schedule"]:
        inputs = inputs_of.get((envelope_id, arm_name))
        if envelope_id not in valid or inputs is None:
            continue
        envelope = cases[envelope_id]
        recording = _Recording(llm)
        context = _context(envelope, recording, prompt_service, renderer)
        result = await registry.get(envelope["task_type"]).handle(context, copy.deepcopy(inputs))
        _refuse_an_authoring_no_model_answered(context)
        # Validity checked the baseline's prompt before the model was called; this is the call the
        # scored authoring actually made, read against the capture.
        case = skill_cases.get(envelope_id)
        swapped = bool(case and case.get("swaps"))
        fidelity = (
            {
                "first_call_is_the_capture": bool(recording.calls)
                and recording.calls[0]["messages_sha256"] == envelope["messages_sha256"]
            }
            if arm_name == Arm.BASELINE.value and not swapped and envelope_id not in rebuilt
            else {}
        )
        if case is not None:
            # SIP-0116 §17o: the declared stop the model answered with, as ``_llm_call`` read
            # it. The handler's own failure is whatever its seam makes of a failed call.
            stop = context.skill_stop
            fidelity = {
                **fidelity,
                "case": case["case"],
                "skill_stop": stop.to_dict() if isinstance(stop, SkillStop) else None,
                # What the task as authored expected, after the case's swaps: a captured case
                # names no file of its own, since another capture brings another plan.
                "expected_artifacts": [str(e) for e in inputs.get("expected_artifacts") or ()],
                # #3150: a suite the qa image left to the product's own runner (SIP-0112 H.26)
                # comes back ``success=False`` with no verdict of its own. The framework's own
                # reading of that, so the judge never takes a hand-off for a refusal.
                "left_to_the_product_runner": left_to_the_product_runner(result),
            }
        records.append(
            {
                "record": "authoring",
                "envelope_id": envelope_id,
                "arm": arm_name,
                "generation": generation,
                **fidelity,
                "success": bool(getattr(result, "success", False)),
                "error": getattr(result, "error", None),
                "calls": recording.calls,
                "artifacts": [
                    {"name": a.get("name"), "content": a.get("content")}
                    for a in (getattr(result, "outputs", {}) or {}).get("artifacts", [])
                    if isinstance(a, dict)
                ],
            }
        )
    return records
