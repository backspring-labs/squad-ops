"""Contract-first build scaffolding — the deterministic walking-skeleton expander.

Per ``sips/proposed/SIP-Contract-First-Build-Scaffolding.md``: framing emits a typed
*interface manifest* (entities / endpoints / routes); this module deterministically
materializes a **walking skeleton** from it — a wired application that already builds
and boots — into which the dev agent fills bodies at fixed, scaffold-owned slots.

The dividing line between deterministic and generative work is *interface vs.
implementation*: everything identical regardless of what the app does (entry files,
config, bootstrap, cross-file wiring) is scaffolded here; only the endpoint/component
*bodies* are left for the model.

This is pure logic (``manifest -> list[{name, content}]``) — no port, no NoOp, no
factory, sibling to ``build_profiles.py``/``development_profiles.py``. The output shape
(``{"name", "content"}``) matches ``patch_verification.materialize_artifacts`` so the
expanded files ride the existing artifact-seeding rail with no new adapter.

Phase-0.5 spike scope: the ``fullstack_fastapi_react`` stack only; standalone parse
(not yet wired into ``ImplementationPlan.from_yaml`` or the executor seam — that is the
post-verdict integration). The emitted skeleton is deliberately *empty*: routes and
components exist, wire together, build, and boot, but their bodies are stubs.
"""

from __future__ import annotations

import ast
import hashlib
import json
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

import yaml

# Each stack's expander lives in its own module (#822 for stack #2, #1131 for stack #1);
# this module is the manifest model, the parser and the ``ScaffoldStack`` registry. No
# cycle: the stack modules annotate against ``InterfaceManifest`` under ``TYPE_CHECKING``
# and import nothing here at runtime.
from squadops.stacks.app_invocation import AppInvocation
from squadops.stacks.client_surface import ClientSurface
from squadops.stacks.stack_fastapi_react import (
    APP_INVOCATION as _APP_INVOCATION_FASTAPI_REACT,
)
from squadops.stacks.stack_fastapi_react import (
    CLIENT_SURFACE as _CLIENT_SURFACE_FASTAPI_REACT,
)
from squadops.stacks.stack_fastapi_react import STACK_NAME as _FASTAPI_REACT_NAME
from squadops.stacks.stack_fastapi_react import (
    client_surface_lines as _client_surface_lines_fastapi_react,
)
from squadops.stacks.stack_fastapi_react import (
    expand_fullstack_fastapi_react as _expand_fullstack_fastapi_react,
)
from squadops.stacks.stack_fastapi_react import (
    fill_slots_fullstack_fastapi_react as _fill_slots_fullstack_fastapi_react,
)
from squadops.stacks.stack_fastapi_react import (
    model_brief_lines as _model_brief_lines_fastapi_react,
)
from squadops.stacks.stack_fastapi_react import (
    store_brief_lines as _store_brief_lines_fastapi_react,
)
from squadops.stacks.stack_nextjs_ts import APP_INVOCATION as _APP_INVOCATION_NEXTJS_TS
from squadops.stacks.stack_nextjs_ts import CLIENT_SURFACE as _CLIENT_SURFACE_NEXTJS_TS
from squadops.stacks.stack_nextjs_ts import PAGE_LOADER_IMPORT as _PAGE_LOADER_IMPORT_NEXTJS_TS
from squadops.stacks.stack_nextjs_ts import PAGE_LOADER_PATH as _PAGE_LOADER_PATH_NEXTJS_TS
from squadops.stacks.stack_nextjs_ts import ROUTE_CALLER_IMPORT as _ROUTE_CALLER_IMPORT_NEXTJS_TS
from squadops.stacks.stack_nextjs_ts import ROUTE_CALLER_PATH as _ROUTE_CALLER_PATH_NEXTJS_TS
from squadops.stacks.stack_nextjs_ts import STACK_NAME as _NEXTJS_TS_NAME
from squadops.stacks.stack_nextjs_ts import (
    client_surface_lines_nextjs_ts as _client_surface_lines_nextjs_ts,
)
from squadops.stacks.stack_nextjs_ts import expand_nextjs_ts as _expand_nextjs_ts
from squadops.stacks.stack_nextjs_ts import (
    fill_slots_nextjs_ts as _fill_slots_nextjs_ts,
)
from squadops.stacks.stack_nextjs_ts import (
    model_brief_lines_nextjs_ts as _model_brief_lines_nextjs_ts,
)
from squadops.stacks.success_status import (  # noqa: F401 — re-exported: the seam's home
    derived_success_status,
    success_status_for,
)
from squadops.stacks.type_tokens import base_type_name

# Schema v1 is frozen (SIP-0099 phase 99.1): the shape below is the canonical
# interface-manifest contract the fullstack_fastapi_react expander was proven against
# in the Phase-0.5 spike. A manifest declaring any other version/kind is rejected at
# parse time rather than silently mis-expanded — a future v2 gets its own expander.
INTERFACE_MANIFEST_VERSION = 1
INTERFACE_MANIFEST_KIND = "interface_manifest"

# --------------------------------------------------------------------------- schema


@dataclass(frozen=True)
class ManifestField:
    """A field on an entity (``entities[].fields[]``)."""

    name: str
    type: str
    required: bool = True
    generated: bool = False
    default: Any = None
    has_default: bool = False


@dataclass(frozen=True)
class Entity:
    name: str
    fields: tuple[ManifestField, ...] = ()


@dataclass(frozen=True)
class RequestShape:
    """A request body shape (``api.request_shapes``) — a projection of entity fields."""

    name: str
    required: tuple[str, ...] = ()
    optional: tuple[str, ...] = ()
    #: Declared candidate values per field, for fields whose value *selects a behaviour*
    #: rather than carrying data (#948). A shape that says ``{"action": ("join", "leave")}``
    #: is stating that those two strings are the whole domain of ``action``.
    #:
    #: Why the manifest has to say it rather than the deriver guessing: without declared
    #: values a synthesized body is ``{"action": "sample"}``, which a CORRECT application
    #: rejects — so relaxing derivation to probe these endpoints anyway would manufacture
    #: false failures. Roll 2 folded join and leave into one body-discriminated endpoint
    #: and bought **zero** behavioural probes as a result; the fix is to let the author
    #: declare the domain, not to let the deriver invent it.
    values: tuple[tuple[str, tuple[str, ...]], ...] = ()

    def declared_values(self, field: str) -> tuple[str, ...]:
        """The declared domain of ``field``, or empty when it carries data not a choice."""
        return dict(self.values).get(field, ())

    @property
    def discriminator(self) -> str | None:
        """The single required field whose value selects a behaviour, if there is one.

        Exactly one, deliberately. Two discriminators would make the probe set a cross
        product whose size the author never sees, and "which combinations are legal" is a
        question the shape cannot answer — so a shape declaring two is treated as
        declaring none, and the endpoint reports as uncovered (#951) rather than being
        probed on a guess.
        """
        declared = [name for name, options in self.values if options and name in self.required]
        return declared[0] if len(declared) == 1 else None


#: The directions a declared list order may take (#2202).
ORDER_DIRECTIONS = ("asc", "desc")
#: Field types whose JSON values compare the same way in every judge: strings lexically,
#: numbers numerically (#2202). A boolean, a list or an entity has no order to declare.
ORDERABLE_FIELD_TYPES = frozenset(
    {"string", "str", "datetime", "date", "integer", "int", "number", "float", "decimal"}
)


@dataclass(frozen=True)
class ListOrder:
    """The order a GET collection endpoint returns its elements in (#2202).

    **Structure, not prose.** Campaign 3's calibration manifest declared datetime sorting as a
    ``decisions[]`` entry, its delivered ``GET /runs`` returned insertion order, and every gate
    passed: no gate reads a decision. A judgment whose choice is checkable belongs here, where
    the contract derives a probe from it. A decision may still carry the warrant.
    """

    field: str
    direction: str

    def instruction(self) -> str:
        """The line a route stub carries, so the developer filling it reads the declared order
        where they write the handler. Both stacks render this one sentence."""
        word = "descending" if self.direction == "desc" else "ascending"
        return f"Return the list ordered by {self.field}, {word}: the contract checks it."


#: The types a query parameter may declare (#2378): the ones both stacks read from a query
#: string's text without a schema of their own.
QUERY_PARAM_TYPES = frozenset(
    {"string", "str", "integer", "int", "number", "float", "boolean", "bool"}
)
_QUERY_PARAM_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


@dataclass(frozen=True)
class QueryParam:
    """An input an endpoint reads from its query string (#2378).

    **Structure, not prose.** A manifest chose ``DELETE /runs/{run_id}/participants`` with the
    name "as a query param" in its summary and a decision. No field held it, so the scaffold seeded
    a signature without it, the signature check refused the conventional handler, and the repair
    read the parameter through a context variable to get past the check (#2378). Declared here,
    the scaffold seeds it, the check pins it, and QA and the route stub read it.
    """

    name: str
    type: str = "string"
    required: bool = True

    def placeholder(self) -> str:
        """``name=<string>``, as QA and the route stub read it."""
        return f"{self.name}=<{self.type}{'' if self.required else ', optional'}>"


@dataclass(frozen=True)
class Endpoint:
    method: str
    path: str
    summary: str = ""
    request: str | None = None  # names a RequestShape
    response: str | None = None  # e.g. "RunEvent" or "list[RunEvent]"
    errors: tuple[str, ...] = ()
    # Success status the endpoint must return. ``ErrorCode.http`` already models the
    # *error* statuses, so before pf-39 the manifest could declare "422 on validation
    # failure" but not "201 on create" — the expander emitted a bare
    # ``@router.post(path)`` (FastAPI default 200) while the derived contract probe
    # pinned 201, making the skeleton unable to satisfy its own contract. Green then
    # depended on the dev agent volunteering ``status_code=201``: pf-38 did, pf-39 did
    # not, and that single token was the whole difference. None = framework default.
    success_status: int | None = None
    #: A collection GET's declared element order (#2202). ``None`` declares none.
    order: ListOrder | None = None
    #: The inputs it reads from its query string, in declaration order (#2378).
    query: tuple[QueryParam, ...] = ()

    def query_suffix(self) -> str:
        """``?name=<string>&page=<integer, optional>``, or nothing when it declares no query."""
        return "?" + "&".join(p.placeholder() for p in self.query) if self.query else ""


@dataclass(frozen=True)
class ErrorCode:
    code: str
    http: int
    #: #2205 gap 3 (the owner's ruling, 2026-10-14): the contract may declare an error's message
    #: text. The frozen error module then renders it word for word, whatever message the raise
    #: passes, so every later increment keeps it until a change declares another. ``None``: the
    #: raise's own message, as before.
    message: str | None = None


@dataclass(frozen=True)
class ErrorContract:
    shape: str = ""
    codes: tuple[ErrorCode, ...] = ()


@dataclass(frozen=True)
class Api:
    base_path: str = ""
    request_shapes: tuple[RequestShape, ...] = ()
    endpoints: tuple[Endpoint, ...] = ()
    error_contract: ErrorContract | None = None


@dataclass(frozen=True)
class Route:
    path: str
    view: str
    purpose: str = ""
    # #659: the view's DOM anchor contract — scaffold-owned data-testid names
    # both prompt sides receive (dev: attach/preserve; qa: query only these).
    # First entry is the ROOT anchor, stamped on the expanded stub's container.
    testids: tuple[str, ...] = ()
    # §24fw (#3876): the declared route this one sends the visitor to. Such a route has no page of
    # its own, so no ``testids``: it is held when its page shows that route's root anchor.
    redirects_to: str = ""


@dataclass(frozen=True)
class Frontend:
    framework: str = "react_vite"
    language: str = "javascript"
    api_client: str = "fetch"
    routes: tuple[Route, ...] = ()


@dataclass(frozen=True)
class Decision:
    """One design judgment the schema cannot express mechanically (SIP-0103 §5c.4).

    Pagination behavior, authorization boundaries, idempotency, caching — decisions a
    designer must make and the manifest's structural fields cannot hold. Recording them
    with a PRD ``warrant`` makes the judgment explicit, reviewable at the human gate,
    and auditable afterwards.

    ``unresolved`` marks a question the author declines to answer (§5c.10): a PRD that
    does not determine something should surface as a stated question rather than a
    silent default. An unresolved entry carries its ``question`` instead of a
    ``choice``.

    Deliberately NOT part of the structural projection — see ``_canonical``.
    """

    id: str
    choice: str = ""
    warrant: str = ""
    unresolved: bool = False
    question: str = ""


@dataclass(frozen=True)
class Revision:
    """Why one authoring attempt was rejected (#803, M5).

    Classes come from M6's taxonomy, never free text: "took three tries" cannot say whether
    those were schema failures, winnability rejections, or the author's own refinement, and
    the three have opposite remedies. The proofs are kept alongside so a reader can see the
    specific finding without re-deriving it from the class.
    """

    attempt: int
    classes: dict[str, int] = field(default_factory=dict)
    proofs: tuple[str, ...] = ()


@dataclass(frozen=True)
class Provenance:
    """How this manifest came to be (SIP-0103 §5c.5, #803).

    **System-owned and observed, never claimed.** The one part of the document an author may
    not write: an attempt count the author asserts about itself is a lie surface, and the
    schema gate rejects an author-supplied block for that reason.

    **Presence is the signal.** A manifest with provenance was authored by a squad and this
    block says how; one without did not come from this system (operator-seeded, including the
    reference instance). Data-driven, like every other mode decision here — no flag.

    Deliberately NOT part of the structural projection — see ``_canonical``. The expander
    ignores it, and a manifest whose only change is *how it was written* must expand to the
    same skeleton and keep the contract bound to it valid.
    """

    mode: str = ""
    cycle_id: str = ""
    task_id: str = ""
    attempts: int = 0
    revisions: tuple[Revision, ...] = ()


@dataclass(frozen=True)
class InterfaceManifest:
    """The typed interface contract framing emits and the expander consumes."""

    version: int
    kind: str
    project_id: str
    stack: str
    source_prd: str = ""
    scope: str = ""
    entities: tuple[Entity, ...] = ()
    api: Api = field(default_factory=Api)
    frontend: Frontend = field(default_factory=Frontend)
    persistence: str = "in_memory"
    #: Design judgments and open questions (SIP-0103 §5c.4/§5c.10). Provenance, not
    #: structure: excluded from ``_canonical`` so revising an explanation never moves
    #: the hash the verification contract is bound to.
    decisions: tuple[Decision, ...] = ()
    #: How the document was authored (#803). ``None`` for anything this system did not
    #: author. Excluded from ``_canonical`` for the same reason ``decisions`` is.
    provenance: Provenance | None = None

    def field_type(self, field: str) -> str:
        """A request field's declared type: the type an entity declares for a field of that
        name, or ``string`` when none does. Request shapes are projections of entity fields,
        so their bodies take the entities' types — the one lookup the create probe's body and
        the scaffold's request models share (#1876: the models typed every field ``str``, and
        an integer field refused every integer it was sent)."""
        # The last entity declaring the name wins, as the probe bodies have always read it.
        types = {f.name: f.type for e in self.entities for f in e.fields}
        return types.get(field, "string")

    def request_body_fields(self, request: str | None) -> tuple[str, ...]:
        """The fields a body for ``request`` must carry — the ONE answer (#1128).

        ``request`` is an endpoint's ``request:`` and validation accepts either a declared
        request shape or an entity (see ``usability_errors``). The contract generator used
        to resolve bodies only through ``request_shapes``, so an entity-typed request got
        ``json: {}`` — a probe expecting 201 then 409 from a body the seeded route (which
        takes the entity as its payload class) must 422. Unsatisfiable by construction;
        1.6.5 FastAPI+React roll 3 was rejected on it while the loop correctly said
        ``plan_defect``. A shape answers with its ``required``; an entity with the fields a
        body MUST carry — required, not generated, no declared default; anything else
        with nothing.
        """
        if not request:
            return ()
        for shape in self.api.request_shapes:
            if shape.name == request:
                return tuple(shape.required)
        for entity in self.entities:
            if entity.name == request:
                return tuple(
                    f.name
                    for f in entity.fields
                    if f.required and not f.generated and not f.has_default
                )
        return ()

    def request_model_name(self, request: str | None) -> str | None:
        """The Python model the route takes as its payload for ``request`` (#1128).

        A declared shape is its own model. An entity-typed request gets a synthesized
        ``{Entity}Body`` — the entity's body fields per :meth:`request_body_fields` — never
        the entity class itself: the frozen entity requires its generated ``id``, so as a
        payload class it could not accept the body the contract sends.
        """
        if not request:
            return None
        if any(shape.name == request for shape in self.api.request_shapes):
            return request
        if any(entity.name == request for entity in self.entities):
            return f"{request}Body"
        return None

    def entity_typed_requests(self) -> tuple[str, ...]:
        """Entities used directly as an endpoint's ``request:``, in first-use order."""
        shape_names = {shape.name for shape in self.api.request_shapes}
        entity_names = {entity.name for entity in self.entities}
        seen: list[str] = []
        for ep in self.api.endpoints:
            if ep.request and ep.request in entity_names and ep.request not in shape_names:
                if ep.request not in seen:
                    seen.append(ep.request)
        return tuple(seen)

    @classmethod
    def from_yaml(cls, content: str) -> InterfaceManifest:
        data = yaml.safe_load(content)
        if not isinstance(data, dict):
            raise ValueError("interface manifest must be a YAML mapping")
        return cls.from_dict(data)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> InterfaceManifest:
        required_keys = ("version", "kind", "project_id", "stack")
        missing = [k for k in required_keys if k not in data]
        if missing:
            raise ValueError(f"interface manifest missing required keys: {missing}")

        version = int(data["version"])
        if version != INTERFACE_MANIFEST_VERSION:
            raise ValueError(
                f"unsupported interface manifest version {version}; "
                f"this expander is schema v{INTERFACE_MANIFEST_VERSION}"
            )
        kind = str(data["kind"])
        if kind != INTERFACE_MANIFEST_KIND:
            raise ValueError(
                f"interface manifest kind must be {INTERFACE_MANIFEST_KIND!r}, got {kind!r}"
            )

        entities = tuple(_parse_entity(e) for e in data.get("entities", []))
        api = _parse_api(data.get("api", {}) or {})
        frontend = _parse_frontend(data.get("frontend", {}) or {})
        return cls(
            version=version,
            kind=kind,
            project_id=str(data["project_id"]),
            stack=str(data["stack"]),
            source_prd=str(data.get("source_prd", "")),
            scope=str(data.get("scope", "")),
            entities=entities,
            api=api,
            frontend=frontend,
            persistence=str(data.get("persistence", "in_memory")),
            decisions=tuple(
                Decision(
                    id=str(d.get("id", "")),
                    choice=str(d.get("choice", "")),
                    warrant=str(d.get("warrant", "")),
                    unresolved=bool(d.get("unresolved", False)),
                    question=str(d.get("question", "")),
                )
                for d in (data.get("decisions") or [])
                if isinstance(d, dict)
            ),
            provenance=_parse_provenance(data.get("provenance")),
        )

    def _canonical(self) -> dict[str, Any]:
        """Deterministic structural projection for hashing — every field the expander
        reads to produce the skeleton, and nothing else. Provenance (``source_prd``,
        ``scope``) is excluded: the expander ignores it, so a provenance-only edit must
        not spuriously move the hash and invalidate the verification contract bound to
        it (SIP-0098 §10 drift). ``project_id`` IS included — it is substituted into the
        emitted package name and app title, so it changes the skeleton."""
        return {
            "version": self.version,
            "kind": self.kind,
            "project_id": self.project_id,
            "stack": self.stack,
            "persistence": self.persistence,
            "entities": [
                {
                    "name": e.name,
                    "fields": [
                        {
                            "name": f.name,
                            "type": f.type,
                            "required": f.required,
                            "generated": f.generated,
                            "default": f.default,
                            "has_default": f.has_default,
                        }
                        for f in e.fields
                    ],
                }
                for e in self.entities
            ],
            "api": {
                "base_path": self.api.base_path,
                # ``values`` is emitted ONLY when declared (#948). It belongs in the
                # projection — it changes the derived contract's probe set, and a manifest
                # whose contract differs must not share a hash with one whose contract does
                # not. But emitting it unconditionally as an empty list would move the hash
                # of every manifest ever written, invalidating each stored contract binding
                # to record the absence of a field none of them use. Present-when-declared
                # keeps both properties: existing manifests hash exactly as before, and a
                # manifest that adopts the field hashes differently, which is correct.
                "request_shapes": [
                    {
                        "name": s.name,
                        "required": list(s.required),
                        "optional": list(s.optional),
                        **(
                            {"values": [[f, list(opts)] for f, opts in s.values]}
                            if s.values
                            else {}
                        ),
                    }
                    for s in self.api.request_shapes
                ],
                "endpoints": [
                    {
                        "method": ep.method,
                        "path": ep.path,
                        "summary": ep.summary,
                        "request": ep.request,
                        "response": ep.response,
                        "errors": list(ep.errors),
                        # The expander emits this onto the decorator, so it changes the
                        # skeleton and must move the hash — omitting it would let two
                        # manifests that produce different skeletons hash identically
                        # and silently keep a contract bound to the wrong one.
                        "success_status": ep.success_status,
                        # #2202: present only when declared, for the reason ``values`` is
                        # above. It changes the derived probes, so it moves the hash; a
                        # manifest that declares none hashes exactly as it did before.
                        **(
                            {"order": {"field": ep.order.field, "direction": ep.order.direction}}
                            if ep.order
                            else {}
                        ),
                        # #2378: present only when declared, as ``order`` is. It changes the
                        # seeded signature, so it moves the hash.
                        **(
                            {
                                "query": [
                                    {"name": q.name, "type": q.type, "required": q.required}
                                    for q in ep.query
                                ]
                            }
                            if ep.query
                            else {}
                        ),
                    }
                    for ep in self.api.endpoints
                ],
                "error_contract": (
                    {
                        "shape": self.api.error_contract.shape,
                        # A declared message is written only when there is one, so a manifest
                        # that declares none hashes as it did before #2205.
                        "codes": [
                            {"code": c.code, "http": c.http}
                            | ({"message": c.message} if c.message is not None else {})
                            for c in self.api.error_contract.codes
                        ],
                    }
                    if self.api.error_contract
                    else None
                ),
            },
            "frontend": {
                "framework": self.frontend.framework,
                "language": self.frontend.language,
                "api_client": self.frontend.api_client,
                "routes": [
                    {
                        "path": r.path,
                        "view": r.view,
                        "purpose": r.purpose,
                        **({"testids": list(r.testids)} if r.testids else {}),
                        **({"redirects_to": r.redirects_to} if r.redirects_to else {}),
                    }
                    for r in self.frontend.routes
                ],
            },
        }

    def content_hash(self) -> str:
        """Stable sha256 identifying the skeleton this manifest expands to. SIP-0098's
        verification contract binds ``skeleton.interface_manifest_hash`` to this value,
        so drift between a contract and the skeleton it verifies becomes detectable."""
        canonical = json.dumps(self._canonical(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def lint(self) -> list[str]:
        """Return the consistency defects that make this manifest unusable for
        scaffolding — the "malformed/incomplete" net a framing LLM emission is checked
        against (SIP-0099 phase 99.2). Gross malformation (bad version/kind, missing
        required keys) is already raised by ``from_dict``; this catches the manifests
        that *parse* but cannot be expanded (no endpoints, an endpoint referencing an
        undeclared request shape, a route with no view). Empty list ⇒ usable.
        """
        errors: list[str] = []
        if not self.project_id:
            errors.append("project_id is required")
        if self.stack not in _STACKS:
            errors.append(
                f"stack {self.stack!r} has no scaffold expander (known: {sorted(_STACKS)})"
            )
        if not self.api.endpoints:
            errors.append("api.endpoints is empty — declare at least one endpoint to scaffold")

        entity_names = {e.name for e in self.entities}
        shape_names = {s.name for s in self.api.request_shapes}
        contract = self.api.error_contract
        declared_codes = {c.code for c in contract.codes} if contract is not None else set()
        for ep in self.api.endpoints:
            label = f"endpoint {ep.method} {ep.path}".rstrip()
            if not ep.method or not ep.path:
                errors.append(f"{label}: method and path are required")
            if ep.request and ep.request not in shape_names and ep.request not in entity_names:
                errors.append(
                    f"{label}: request {ep.request!r} is not a declared request_shape or entity"
                )
            if ep.response:
                base = base_type_name(ep.response)
                # a capitalized response type names an entity; a lowercase one is a
                # primitive (str/int/…) the expander passes through.
                if base and base[0].isupper() and base not in entity_names:
                    errors.append(f"{label}: response references undeclared entity {base!r}")
            # #1817: an error the contract does not define has no status, and the expander
            # drops it without a trace — the app cannot raise it and a probe cannot assert it.
            undeclared = [code for code in ep.errors if code not in declared_codes]
            if undeclared:
                errors.append(
                    f"{label}: errors {undeclared} are not defined in api.error_contract.codes"
                )
            errors.extend(f"{label}: {e}" for e in self._order_errors(ep))
            errors.extend(f"{label}: {e}" for e in self._query_errors(ep))

        for route in self.frontend.routes:
            if not route.view:
                errors.append(f"frontend route {route.path!r}: view is required")
        errors.extend(self._redirect_errors())

        return errors

    def _redirect_errors(self) -> list[str]:
        """Why a route's declared redirect can't be judged, if it can't (§24fw, #3876)."""
        routes = {r.path: r for r in self.frontend.routes}
        errors: list[str] = []
        for route in self.frontend.routes:
            target = route.redirects_to
            if not target:
                continue
            label = f"frontend route {route.path!r}: redirects_to {target!r}"
            if target == route.path:
                errors.append(f"{label} is the route itself; name the page it sends visitors to")
            elif target not in routes:
                errors.append(
                    f"{label} is not a declared route; name the `path` of one of "
                    f"{sorted(p for p in routes if p != route.path)}"
                )
            elif routes[target].redirects_to:
                errors.append(
                    f"{label} redirects in turn; name the route it ends at, "
                    f"{routes[target].redirects_to!r}"
                )
            elif "{" in target or any(s.startswith((":", "[", "*")) for s in target.split("/")):
                errors.append(
                    f"{label} has a path parameter, which nothing would fill; redirect to a "
                    "route without one"
                )
            if route.testids:
                errors.append(
                    f"{label}: a redirecting route has no page of its own to anchor; remove its "
                    "`testids`"
                )
        return errors

    def _query_errors(self, ep: Endpoint) -> list[str]:
        """Why ``ep``'s declared query parameters can't be seeded, if any can't (#2378).

        Each is a name a handler couldn't take as its own argument: not an identifier, or the name
        of a path parameter or a body field, which the handler already reads by that name. And a
        type no stack reads from text. A mapping can't name a parameter twice."""
        errors: list[str] = []
        path_params = set(re.findall(r"\{(\w+)\}", ep.path))
        body_fields = set(self.request_body_fields(ep.request)) if ep.request else set()
        for param in ep.query:
            if not _QUERY_PARAM_NAME.match(param.name):
                errors.append(f"query parameter {param.name!r} is not an identifier")
            if param.name in path_params:
                errors.append(f"query parameter {param.name!r} is also a path parameter")
            if param.name in body_fields:
                errors.append(f"query parameter {param.name!r} is also a request body field")
            if param.type.strip().lower() not in QUERY_PARAM_TYPES:
                errors.append(
                    f"query parameter {param.name!r} type {param.type!r} must be one of "
                    f"{sorted(QUERY_PARAM_TYPES)}"
                )
        return errors

    def _order_errors(self, ep: Endpoint) -> list[str]:
        """Why ``ep``'s declared order cannot be checked, if it declares one and it cannot
        (#2202).

        Each refusal is a declaration the derived probe could not test without inventing
        something: a body that is not a list, a field some elements may lack, or no create to
        seed the list from. A declared order that nothing tests is the defect this field exists
        to remove, so it is refused rather than carried.
        """
        order = ep.order
        if order is None:
            return []
        response = (ep.response or "").strip()
        if ep.method != "GET" or "{" in ep.path or not response.startswith("list["):
            return [
                "order is declared only on a GET collection endpoint: no path parameters and a "
                "list[Entity] response"
            ]
        errors: list[str] = []
        if order.direction not in ORDER_DIRECTIONS:
            errors.append(
                f"order.direction {order.direction!r} must be one of {list(ORDER_DIRECTIONS)}"
            )
        listed = base_type_name(response)
        entity = next((e for e in self.entities if e.name == listed), None)
        declared = (
            next((f for f in entity.fields if f.name == order.field), None) if entity else None
        )
        if declared is None:
            errors.append(f"order.field {order.field!r} is not a field of {listed!r}")
        elif not declared.required or declared.type.strip().lower() not in ORDERABLE_FIELD_TYPES:
            errors.append(
                f"order.field {order.field!r} must be a required string or number field, which "
                f"every element carries (it is {declared.type!r}, "
                f"{'required' if declared.required else 'optional'})"
            )
        if not any(e.method == "POST" and e.path == ep.path for e in self.api.endpoints):
            errors.append(f"order needs a POST {ep.path} to create the elements it is checked on")
        return errors


def _parse_provenance(raw: Any) -> Provenance | None:
    """Parse the system-owned provenance block, or ``None`` when absent.

    Tolerant by design: provenance is a record, not a contract. A malformed block must not
    make an otherwise-valid design unparseable, because that would let a bookkeeping defect
    reject a manifest the squad got right.
    """
    if not isinstance(raw, dict):
        return None
    revisions = tuple(
        Revision(
            attempt=int(r.get("attempt", 0)),
            classes={str(k): int(v) for k, v in (r.get("classes") or {}).items()},
            proofs=tuple(str(x) for x in (r.get("proofs") or [])),
        )
        for r in (raw.get("revisions") or [])
        if isinstance(r, dict)
    )
    return Provenance(
        mode=str(raw.get("mode", "")),
        cycle_id=str(raw.get("cycle_id", "")),
        task_id=str(raw.get("task_id", "")),
        attempts=int(raw.get("attempts", 0)),
        revisions=revisions,
    )


#: The keys each manifest element's parser reads (``_parse_entity``, ``_parse_api``,
#: ``_parse_frontend``). ``from_dict`` drops any other key without a word, so a change request
#: whose delta carries one would be built from a manifest that silently lost it (#2205): the
#: rails refuse it by name instead. Named by ``DeltaTarget``'s values, plus the entity's fields.
#: ``test_each_declared_key_is_one_the_parser_reads`` holds this table to the parsers.
#:
#: **Derived from the element's dataclass, not kept by hand.** A field added to ``Endpoint`` (as
#: #2202's ``order`` is) is a key its parser reads, and a hand-kept list would go on refusing it
#: in every change request that declared it. The exceptions are named: ``has_default`` is derived
#: from whether ``default`` was written, and a request shape's and an error code's ``name`` and
#: ``code`` are the mapping keys they sit under, not keys of their definitions.
def _definition_keys(cls: type, *, not_written: tuple[str, ...] = ()) -> frozenset[str]:
    import dataclasses

    return frozenset(f.name for f in dataclasses.fields(cls)) - set(not_written)


MANIFEST_ELEMENT_KEYS: dict[str, frozenset[str]] = {
    "entity": _definition_keys(Entity),
    "entity_field": _definition_keys(ManifestField, not_written=("has_default",)),
    "request_shape": _definition_keys(RequestShape, not_written=("name",)),
    "endpoint": _definition_keys(Endpoint),
    "client_route": _definition_keys(Route),
    "error_code": _definition_keys(ErrorCode, not_written=("code",)),
}
#: An element whose definition nests others, by the key that holds them and the nested kind.
_NESTED_MANIFEST_KEYS: dict[str, tuple[str, str]] = {"entity": ("fields", "entity_field")}


def undefined_manifest_keys(element: str, definition: Any) -> list[str]:
    """The keys of one element's ``definition`` the manifest does not define, as written there:
    ``messages``, or ``fields[status].label`` for an entity field's. Empty for a definition that
    is not a mapping (the delta's own fit check refuses that)."""
    if not isinstance(definition, dict):
        return []
    found = sorted(str(k) for k in set(definition) - MANIFEST_ELEMENT_KEYS[element])
    if element in _NESTED_MANIFEST_KEYS:
        holder, kind = _NESTED_MANIFEST_KEYS[element]
        for item in definition.get(holder) or []:
            if isinstance(item, dict):
                found += [
                    f"{holder}[{item.get('name')}].{k}"
                    for k in sorted(set(item) - MANIFEST_ELEMENT_KEYS[kind])
                ]
    return found


def _parse_entity(raw: dict[str, Any]) -> Entity:
    fields = []
    for f in raw.get("fields", []):
        has_default = "default" in f
        fields.append(
            ManifestField(
                name=str(f["name"]),
                type=str(f["type"]),
                required=bool(f.get("required", True)),
                generated=bool(f.get("generated", False)),
                default=f.get("default"),
                has_default=has_default,
            )
        )
    return Entity(name=str(raw["name"]), fields=tuple(fields))


def _parse_api(raw: dict[str, Any]) -> Api:
    shapes = tuple(
        RequestShape(
            name=str(name),
            required=tuple(str(x) for x in (spec or {}).get("required", [])),
            optional=tuple(str(x) for x in (spec or {}).get("optional", [])),
            values=tuple(
                (str(field), tuple(str(v) for v in options))
                for field, options in ((spec or {}).get("values", {}) or {}).items()
                if options
            ),
        )
        for name, spec in (raw.get("request_shapes", {}) or {}).items()
    )
    endpoints = tuple(
        Endpoint(
            method=str(ep["method"]).upper(),
            path=str(ep["path"]),
            summary=str(ep.get("summary", "")),
            request=(str(ep["request"]) if ep.get("request") else None),
            response=(str(ep["response"]) if ep.get("response") else None),
            errors=tuple(str(x) for x in ep.get("errors", [])),
            success_status=(
                int(ep["success_status"]) if ep.get("success_status") is not None else None
            ),
            order=_parse_order(ep.get("order")),
            query=_parse_query(ep.get("query")),
        )
        for ep in raw.get("endpoints", [])
    )
    ec_raw = raw.get("error_contract")
    error_contract = None
    if ec_raw:
        codes = tuple(
            ErrorCode(
                code=str(code),
                http=int((spec or {}).get("http", 400)),
                message=(
                    str((spec or {})["message"])
                    if (spec or {}).get("message") is not None
                    else None
                ),
            )
            for code, spec in (ec_raw.get("codes", {}) or {}).items()
        )
        error_contract = ErrorContract(shape=str(ec_raw.get("shape", "")), codes=codes)
    return Api(
        base_path=str(raw.get("base_path", "")),
        request_shapes=shapes,
        endpoints=endpoints,
        error_contract=error_contract,
    )


def _parse_order(raw: Any) -> ListOrder | None:
    """An endpoint's ``order: {field, direction}``, or ``None`` when it declares none (#2202)."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError(f"an endpoint's order must be a mapping {{field, direction}}, got {raw!r}")
    return ListOrder(
        field=str(raw.get("field", "")), direction=str(raw.get("direction", "")).strip().lower()
    )


def _parse_query(raw: Any) -> tuple[QueryParam, ...]:
    """An endpoint's ``query``, in declaration order (#2378): a mapping of each parameter's name to
    its type (``{name: string}``), or to ``{type, required}`` when it is optional. Required by
    default, as a parameter a handler reads is."""
    if raw is None:
        return ()
    if not isinstance(raw, dict):
        raise ValueError(f"an endpoint's query must map each name to its type, got {raw!r}")
    params = []
    for name, spec in raw.items():
        if isinstance(spec, dict):
            params.append(
                QueryParam(
                    name=str(name),
                    type=str(spec.get("type", "string")),
                    required=bool(spec.get("required", True)),
                )
            )
        else:
            params.append(QueryParam(name=str(name), type=str(spec or "string")))
    return tuple(params)


def _parse_frontend(raw: dict[str, Any]) -> Frontend:
    routes = tuple(
        Route(
            path=str(r["path"]),
            view=str(r["view"]),
            purpose=str(r.get("purpose", "")),
            testids=tuple(str(t) for t in r.get("testids", [])),
            redirects_to=str(r.get("redirects_to") or ""),
        )
        for r in raw.get("routes", [])
    )
    return Frontend(
        framework=str(raw.get("framework", "react_vite")),
        language=str(raw.get("language", "javascript")),
        api_client=str(raw.get("api_client", "fetch")),
        routes=routes,
    )


# ------------------------------------------------------------------------- expander


def expand(manifest: InterfaceManifest) -> list[dict[str, str]]:
    """Materialize the walking skeleton for ``manifest.stack``.

    Returns a list of ``{"name": <workspace-relative path>, "content": <str>}`` —
    the shape ``patch_verification.materialize_artifacts`` writes to disk.
    """
    return _stack(manifest.stack).expand(manifest)


def materialize(manifest: InterfaceManifest, dest: Path) -> int:
    """Write the expanded skeleton under ``dest``. Returns the file count.

    The canonical writer for ``expand`` output. Two copies of this loop had grown in
    ``scripts/dev/`` (one with the chroot guard, one without); callers that need a
    skeleton on disk use this instead of re-implementing the walk, so the safety check
    below can never be the one that gets left out.

    Raises:
        ValueError: if an expander emits a name that escapes ``dest``.
    """
    root = dest.resolve()
    files = expand(manifest)
    for f in files:
        out = (dest / f["name"]).resolve()
        # chroot safety: an expander must never write outside the target root.
        if root != out and root not in out.parents:
            raise ValueError(f"refusing to write outside {root}: {f['name']!r}")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(f["content"], encoding="utf-8")
    return len(files)


def _resource_prefix(path: str) -> str:
    """``/runs/{run_id}/join`` → ``/runs``: the collection an endpoint acts on.

    Everything after the first path parameter addresses one member of that collection
    (``/{run_id}``) or an action on it (``/join``), so the single-object entities returned
    under one prefix are shapes of one stored thing, not of several.
    """
    kept: list[str] = []
    for segment in path.strip().split("/"):
        if "{" in segment:
            break
        kept.append(segment)
    return "/".join(kept) or "/"


def _projection_of_a_sibling(
    name: str, siblings: list[str], fields_of: dict[str, set[str]]
) -> bool:
    """``name`` is provably a shape of another entity returned under the same resource:
    every one of its field names is one of the sibling's, and the sibling has more.

    A proper subset is the one relation the manifest states outright — ``JoinResult
    {id, participants}`` is ``Run`` seen after a join, ``Run {…, participant_count}`` is
    ``RunDetail`` without its participants. An entity carrying a field no sibling has
    (``LeaveResult.removed``) is not provably a projection and keeps its table; narrowing
    on that guess is the failure this rule exists to prevent, in the other direction.
    """
    own = fields_of.get(name, set())
    return any(other != name and own < fields_of.get(other, set()) for other in siblings)


def root_persisted_entities(manifest: InterfaceManifest) -> tuple[str, ...]:
    """The entities a correct application persists as rows of their own (#1087).

    A manifest declares an entity for every *shape* it needs — ``Participant`` because
    ``Run.participants`` is ``list[Participant]``, ``RunSummary`` because ``GET /runs``
    returns ``list[RunSummary]`` — but only some of those are things the application
    stores. The rest are embedded in another entity's row or projected from it. Handing
    the qa author a table for each declared entity told it nothing about which ones a
    correct app writes, and in the 1.6.3 set two working applications were rejected for
    ``expect(all(TABLES.Participant)).toHaveLength(1)`` against a table no correct
    implementation ever touches.

    The manifest already says which are root-persisted, in the one place it is not
    ambiguous: **an entity returned as a single object by some endpoint** is addressable
    on its own — created by a POST, read by id — and therefore stored on its own.
    ``Run`` is (``POST /runs → Run``, ``GET /runs/{id} → Run``); ``RunSummary`` is
    returned only inside ``list[RunSummary]`` and ``Participant`` is never returned at
    all. Declaration order is kept so the store's first table is stable.

    **Single-object projections (#1112).** Two single-object responses under one resource
    can be two shapes of one stored thing: 1.6.6 roll 4 declared ``Run`` (the create's
    response, with ``participant_count``) and ``RunDetail`` (the read-by-id, with
    ``participants``), and its developer kept ``run_store``, ``run_detail_store`` and a
    ``participant_store`` in sync by hand across every handler. The relation the manifest
    states is field containment: an entity whose field names are a proper subset of a
    sibling's under the same resource prefix is that sibling's projection and gets no
    table — the widest shape is the row. An entity with a field no sibling has is not
    provably a projection and keeps its table (roll 3's ``LeaveResult.removed``). Grouping
    by resource keeps two genuine roots apart when one's fields happen to be a subset of
    the other's (``/api/summaries`` beside ``/api/runs``).

    Two fallbacks, both deliberate and both widening: a manifest whose endpoints return
    only collections keeps every entity some endpoint returns; one with no typed responses
    keeps every entity. Narrowing on a guess would remove a table a correct app needs,
    which is the failure this exists to prevent — in the other direction.
    """
    # Duck-typed like the expander's other manifest readers: the stack modules' tests hand
    # in bare entity lists, and a manifest with no api section has no typed responses.
    entities = list(getattr(manifest, "entities", ()) or ())
    declared = [e.name for e in entities]
    fields_of = {e.name: {f.name for f in (getattr(e, "fields", ()) or ())} for e in entities}
    endpoints = getattr(getattr(manifest, "api", None), "endpoints", ()) or ()
    responses = [ep.response for ep in endpoints if getattr(ep, "response", None)]
    # Single-object responses, grouped by the resource they are returned under.
    by_resource: dict[str, list[str]] = {}
    for ep in endpoints:
        response = getattr(ep, "response", None)
        if not response or base_type_name(response) != response.strip():
            continue
        name = response.strip()
        if name not in fields_of:
            continue
        members = by_resource.setdefault(_resource_prefix(getattr(ep, "path", "")), [])
        if name not in members:
            members.append(name)
    roots = [
        name
        for name in declared
        if any(
            name in members and not _projection_of_a_sibling(name, members, fields_of)
            for members in by_resource.values()
        )
    ]
    if roots:
        return tuple(roots)
    any_response = {base_type_name(r) for r in responses}
    roots = [name for name in declared if name in any_response]
    return tuple(roots) if roots else tuple(declared)


def shape_entities(manifest: InterfaceManifest) -> tuple[str, ...]:
    """The declared entities that are NOT stored on their own — the complement of
    :func:`root_persisted_entities`, in declaration order: embedded shapes and projections.
    Named on the frozen store so the developer reads why they have no table (#1087)."""
    roots = set(root_persisted_entities(manifest))
    return tuple(e.name for e in (getattr(manifest, "entities", ()) or ()) if e.name not in roots)


def fill_slot_paths(manifest: InterfaceManifest) -> tuple[str, ...]:
    """Workspace-relative paths of the *fill slots* — the files the dev agent fills
    bodies into. Everything else ``expand`` emits is frozen (scaffold-owned): the
    SIP-0098 verification contract pins those by hash and hangs per-file criteria only
    on these slots. Same stack dispatch as ``expand``; raises for an unknown stack.

    Each stack answers this for itself (#S1). It used to be answered inline behind a guard
    that only checked whether the stack was *registered*, so a second stack would silently
    have inherited ``backend/routes.py`` and ``.jsx`` view paths — a wrong answer that
    nothing would have objected to, because the guard it passed asks a different question.
    """
    return _stack(manifest.stack).fill_slots(manifest)


@dataclass(frozen=True)
class ErrorSeam:
    """How one stack renders the error contract — the facts prompts must not guess.

    The envelope is scaffold-owned: the expander writes it, freezes it, and every probe
    and fill asserts against it. It was nonetheless absent from every surface an author
    is shown (#911), and the one surface that described the *raise* convention asserted
    stack #1's Python facts for every stack (#912). Both prompt surfaces now render from
    this one declaration, so they cannot disagree with each other or drift from the
    template that actually emits the bytes.

    ``body_field`` is deliberately per-stack rather than read from the manifest's
    declared ``error_contract.shape`` — the envelope is blueprint-owned (#795's
    resolution): the generator is the authority, the manifest's ``shape`` is
    descriptive and gate-checked against it (root key must be ``error``), and both
    stacks now agree on ``message`` (the nextjs ``detail`` divergence was reconciled
    generator-side at #795 — the reference manifests and stack #1 already said
    ``message``, and the generator was the odd one out).
    """

    #: The frozen module, as the author sees it on disk.
    module: str
    #: The import form that resolves to it in this stack.
    import_form: str
    #: The raise convention, with the constructor's REAL parameter names.
    raise_form: str
    #: The second field inside ``error`` — ``message`` on both stacks since #795's
    #: reconciliation; the field stays declarative so a future stack CAN differ.
    body_field: str
    #: The framework exception a dev wrongly reaches for on THIS stack, named so the
    #: prohibition stays specific. ``HTTPException`` is what pf-33/pf-34 actually
    #: produced; a generic "never a framework exception" would have lost that. Empty
    #: when the stack has no such attractor — the clause is then omitted rather than
    #: invented.
    framework_exception: str = ""

    #: The envelope's one top-level key: a failing request's body is ``{"error": {...}}``.
    ENVELOPE_ROOT = "error"

    @property
    def envelope_fields(self) -> tuple[str, ...]:
        """The fields inside ``error``: what a fill may read off a failing request's body
        (SIP-0104 §13f — the slot-subject gate's "absent there" for the envelope)."""
        return ("code", self.body_field)

    def envelope_example(self, code: str) -> str:
        """The literal JSON body a failing request returns, for a real declared code."""
        code_field, body_field = self.envelope_fields
        return f'{{"{self.ENVELOPE_ROOT}": {{"{code_field}": "{code}", "{body_field}": "..."}}}}'


ERROR_SEAM_FASTAPI = ErrorSeam(
    module="errors.py",
    import_form="from .errors import ApiError",
    raise_form="ApiError(code, message)",
    body_field="message",
    framework_exception="HTTPException",
)

ERROR_SEAM_NEXTJS_TS = ErrorSeam(
    module="lib/errors.ts",
    import_form="import { ApiError, errorResponse } from '@/lib/errors'",
    raise_form="ApiError(code, message)",
    body_field="message",
)


def served_asset_paths_for(stack: str) -> tuple[str, ...]:
    """``ScaffoldStack.served_asset_paths``, or none for a stack with no expander."""
    known = _STACKS.get(stack)
    return known.served_asset_paths if known else ()


def error_seam_for(stack: str) -> ErrorSeam | None:
    """The error seam for a stack, or ``None`` when it declares none."""
    known = _STACKS.get(stack)
    return known.error_seam if known else None


def declared_error_messages(manifest: InterfaceManifest | None) -> dict[str, str]:
    """Each error code's declared message, by code (#2205 gap 3): what the frozen error module
    renders and the derived probes assert. Empty when the contract declares none."""
    contract = manifest.api.error_contract if manifest is not None else None
    return {
        c.code: c.message for c in (contract.codes if contract else ()) if c.message is not None
    }


class ConventionKind(StrEnum):
    """A rule a stack's frozen bytes decide, told to a campaign proposal (#1962). Each kind names
    its prose asset, ``request.proposal_convention_<kind>``: the data is the stack's, the words are
    the asset's (#448)."""

    #: An optional field a request left out comes back as one JSON value (#1948).
    UNSET_OPTIONAL_VALUE = "unset_optional_value"
    #: An optional field a request left out comes back as the build chooses (#1950).
    UNSET_OPTIONAL_UNFIXED = "unset_optional_unfixed"
    #: A required request string is trimmed, and refused when blank (#593).
    REQUIRED_STRING_TRIMMED = "required_string_trimmed"
    #: A declared ``success_status`` is pinned in the frozen route (pf-39).
    SUCCESS_STATUS_PINNED = "success_status_pinned"
    #: Every contract error comes back as the frozen envelope (#795, #911).
    ERROR_ENVELOPE = "error_envelope"
    #: A request field the manifest does not declare is ignored by the frozen request models
    #: (#2114).
    UNDECLARED_FIELD_IGNORED = "undeclared_field_ignored"
    #: What happens to a request field the manifest does not declare is the build's (#2114).
    UNDECLARED_FIELD_UNFIXED = "undeclared_field_unfixed"


@dataclass(frozen=True)
class FrozenConvention:
    """One frozen convention and the values its asset renders."""

    kind: ConventionKind
    values: tuple[tuple[str, str], ...] = ()


def frozen_conventions_for(stack: str) -> tuple[FrozenConvention, ...]:
    """What ``stack``'s frozen bytes decide, for a campaign proposal (#1962), or ``()`` for a
    stack not registered.

    Two kinds derive from declarations the stack already makes, so neither fact has a second
    author: ``skeleton_pins_success_status`` (pf-39) and ``error_seam`` (#911). The rest are the
    stack's own ``frozen_conventions``, each held to the generated bytes by a test."""
    known = _STACKS.get(stack)
    if known is None:
        return ()
    derived: list[FrozenConvention] = []
    if known.skeleton_pins_success_status:
        derived.append(FrozenConvention(ConventionKind.SUCCESS_STATUS_PINNED))
    if known.error_seam is not None:
        derived.append(
            FrozenConvention(
                ConventionKind.ERROR_ENVELOPE,
                (
                    ("envelope", known.error_seam.envelope_example("<code>")),
                    ("module", known.error_seam.module),
                ),
            )
        )
    return known.frozen_conventions + tuple(derived)


def error_envelope_lines(stack: str, codes: Sequence[ErrorCode] = ()) -> list[str]:
    """What a failing request's JSON body looks like — for the qa fill author (#911).

    Half the fill slots in a typical build are error behaviors, and nothing the author
    was shown stated this: the fill brief's only example was a success field, the frozen
    surface rendered ``errorResponse(err: unknown): Response`` (a return type that
    reveals nothing), and ``ERROR_STATUS`` rendered as a bare name. So the author
    invented the path — ``body.error_code`` — on two consecutive window rolls, and no
    downstream layer could tell the invention from an application defect, because an
    assertion failure inside a fill is exactly what "the app is wrong" looks like.
    """
    seam = error_seam_for(stack)
    if seam is None:
        return []
    sample = codes[0].code if codes else "validation_error"
    lines = [
        f"A failing request's JSON body is `{seam.envelope_example(sample)}`. The code is "
        f"**nested under `error`** — read it as `body.error.code`. There is no top-level "
        f"`error_code` field; asserting one reads `undefined` and fails.",
        f"The frozen `{seam.module}` renders this envelope for every contract error; a "
        f"route cannot vary it.",
    ]
    if codes:
        lines.append(
            "Declared codes → status: " + ", ".join(f"`{c.code}` → {c.http}" for c in codes) + "."
        )
    return lines


def error_seam_instructions(manifest: InterfaceManifest | None) -> list[str]:
    """Authoritative error-contract lines for correction/repair prompts (pf-34).

    The ``ApiError(code, message)`` raise convention and the code→status map are
    scaffold-owned interface knowledge; they live in the manifest's
    ``error_contract`` and in the fill-slot STUB's docstring — which dies the
    moment the first fill replaces the stub. Repairs then guess the seam:
    ``ApiError(status_code=..., detail=...)`` appeared in dev repairs on two
    consecutive rolls (pf-33 corr-01, pf-34 corr-00 — every error path
    TypeError→500 at runtime, failing the behavioral retest AFTER passing all
    typed checks, which cannot see call signatures). These lines travel the
    same failure_evidence → authoritative-block transport as interface drift
    and frozen-ownership instructions. Empty when the manifest declares no
    error contract (author mode, non-scaffold stacks).
    """
    ec = manifest.api.error_contract if manifest is not None else None
    seam = error_seam_for(manifest.stack) if manifest is not None else None
    if ec is None or not ec.codes or seam is None:
        return []
    code_map = ", ".join(f"`{c.code}` → {c.http}" for c in ec.codes)
    return [
        (
            f"on failure raise `{seam.raise_form}` (`{seam.import_form}`): the FIRST "
            f"argument is the error-code STRING, the second a human-readable string — "
            f"never `ApiError(status_code=..., detail=...)`"
            + (f" and never `{seam.framework_exception}`" if seam.framework_exception else "")
            + f" for contract errors; the frozen `{seam.module}` maps the code to the "
            f"HTTP status and renders the pinned envelope"
        ),
        f"valid error codes (code → HTTP status, mapped by frozen `{seam.module}`): {code_map}",
    ] + _declared_message_instructions(manifest, seam)


def _declared_message_instructions(
    manifest: InterfaceManifest | None, seam: ErrorSeam
) -> list[str]:
    """#2205 gap 3: a declared message is the contract's, so a repair never rewords it."""
    messages = declared_error_messages(manifest)
    if not messages:
        return []
    shown = ", ".join(f"`{code}` → {text!r}" for code, text in messages.items())
    return [
        f"declared error messages, rendered word for word by frozen `{seam.module}` whatever "
        f"message the raise passes: {shown}"
    ]


def model_surface_instructions(manifest: InterfaceManifest | None) -> list[str]:
    """What the stack's frozen data modules hold, for the developer and the failure analysis.

    The models module is scaffold-frozen and its contents are fully determined by the
    manifest's entities and request shapes — yet nothing put those names in front of a
    repair. So repairs guessed them, and the guesses compounded: on pf-41 three consecutive
    repairs replaced the right names with inventions, and working code became unimportable.
    ``emission_integrity.unresolved_imports`` rejects such a patch, but never says what the
    right names ARE. These lines do: same ``failure_evidence`` → authoritative-block
    transport as the error seam and frozen ownership.

    Field-level since pf-45: its dev wrote ``pace=data.pace`` against a model declaring
    ``pace_target``, and every POST /runs raised into a 500.

    Every line is the stack's own declaration (#1131, #3722): which module, what it holds,
    what a name it lacks does. Until #3722 the models lines were written here, and told a
    Next.js developer about ``backend/models.py``. They also listed four names that "do not
    exist", from pf-41's product, on products that declare them: 445 of the 458 calls of
    2026-10-19 to 2026-12-23 that carried the brief.

    Empty when there is no manifest (author mode, non-scaffold stacks) — additive, like
    every other entry on that transport.
    """
    if manifest is None:
        return []
    known = _STACKS.get(manifest.stack)
    if known is None or known.model_brief_lines is None:
        return []
    lines = known.model_brief_lines(manifest)
    if lines and known.store_brief_lines is not None:
        lines = [*lines, *known.store_brief_lines(manifest)]
    return lines


def testid_surface_instructions(manifest: InterfaceManifest | None) -> list[str]:
    """The manifest-pinned DOM anchor inventory, one line per view (#659).

    Frontend suites never converge because nothing arbitrates the DOM: qa
    asserts invented render details (roles, text, structure), dev patches the
    view toward the last suite, and the re-dispatched suite re-rolls its
    expectations — two models chasing a moving target (fay-6, fay-12: five
    correction rounds, all on the frontend suite, backend green throughout).
    The backend converges because the contract is injected into BOTH prompts;
    these lines are that move applied to the DOM.

    Data only, per the same transport as ``model_surface_instructions`` — the
    dev-side "attach and preserve" and qa-side "query only these" prose lives
    in the managed appendix assets (CLAUDE.md #448). Empty when no manifest or
    no route declares testids — additive.
    """
    if manifest is None:
        return []
    return [
        f"`{r.view}` (route `{r.path}`): root container `{r.testids[0]}`; "
        f"anchors: {', '.join(f'`{t}`' for t in r.testids)}"
        for r in manifest.frontend.routes
        if r.testids
    ]


def client_surface_instructions(manifest: InterfaceManifest | None) -> list[str]:
    """The frozen client's call surface for ``manifest``'s stack, or ``[]`` (#668).

    Companion to ``testid_surface_instructions``: anchors say WHERE a suite looks, the
    client says WHAT its mock must honour. Data only; the stack declares the lines
    (``ScaffoldStack.client_surface_lines``) and the qa appendix asset carries the prose.
    """
    if manifest is None:
        return []
    known = _STACKS.get(manifest.stack)
    if known is None or known.client_surface_lines is None:
        return []
    return list(known.client_surface_lines(manifest))


def _class_field_names(node: ast.ClassDef) -> list[str]:
    """Annotated attribute names declared directly on a class body."""
    return [
        stmt.target.id
        for stmt in node.body
        if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name)
    ]


def _imported_modules(tree: ast.AST) -> list[str]:
    """Module strings as the source actually writes them — ``.routes`` stays relative.

    The relative form is the point: pf-42's plan asserted ``import_present`` for
    ``backend.routes`` against a frozen ``main.py`` that says ``from .routes import
    router``. Rendering the *written* form is what makes that mismatch visible.
    """
    modules: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            modules.append("." * node.level + (node.module or ""))
    # __future__ is on every emitted module and tells the author nothing.
    return [m for m in modules if m != "__future__"]


def _python_surface(source: str, name: str = "") -> str:
    """One line describing what a frozen Python module declares, or "" if nothing useful.

    ``name`` is the workspace-relative path; when given, the line opens with the module
    path a consumer imports the file BY (#787). The index always rendered the file's
    *own* imports — accurate for the plan author writing ``import_present`` checks, but
    the one available reading for an author reaching for a symbol was usage guidance,
    and the modeled form is relative (``.models``): V2's qa suite wrote
    ``from .store import reset`` twice and the chain terminated as plan_defect. The
    reachable form is derivable from the path alone, so the line now states it instead
    of leaving it to be guessed from a field that means something else.
    """
    try:
        tree = ast.parse(source)
    except SyntaxError:  # pragma: no cover - the expander emits valid Python
        return ""

    classes = [
        f"{node.name}({', '.join(fields)})" if (fields := _class_field_names(node)) else node.name
        for node in tree.body
        if isinstance(node, ast.ClassDef)
    ]
    # Module-level state is the whole public API of some frozen modules, and omitting it
    # is how pf-43 died: `store.py` is two annotated dicts plus `reset()`, so an index
    # listing only functions read as "an empty stub", and the plan author wrote a task to
    # build the store it already had — five typed checks against a file no agent may
    # change. A name the author cannot see is a name it will invent.
    state = [
        f"{stmt.target.id}: {ast.unparse(stmt.annotation)}"
        for stmt in tree.body
        if isinstance(stmt, ast.AnnAssign)
        and isinstance(stmt.target, ast.Name)
        and not stmt.target.id.startswith("_")
    ]
    # #863: parameters, not just names. pf-42 gave classes their fields
    # (`User(id, email)`) and left functions as bare names, so the index published a
    # symbol's existence and withheld how to call it. Roll 8 imported the right function
    # from the right module and wrote `all()` against `all(table)`; tsc rejected it and the
    # correction chain terminated. Same sentence as pf-42, one level down — a signature the
    # author cannot see is a signature it will guess. Names only, not annotations: the index
    # is prose for an author, and `insert(table, row)` carries the arity and the meaning
    # while the full type costs a line's readability for something the caller never restates.
    # #871 revised that trade for the ECMAScript reader only (roll 12: `find(table, id)`
    # concealed `id: string`, the repair invented numeric ids, the tree stopped compiling).
    # This reader stays names-only until a Python roll fails on a concealed type — its
    # frozen sources annotate optionally, so rendered types would be intermittent anyway.
    functions = [
        f"{node.name}({', '.join(a.arg for a in node.args.args if a.arg != 'self')})"
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and not node.name.startswith("_")
    ]
    modules = sorted(set(_imported_modules(tree)))

    parts = []
    # conftest.py is pytest plumbing loaded by discovery, never imported — an
    # "import as `conftest`" line would teach exactly the anti-pattern its own
    # header forbids.
    if name and name.rsplit("/", 1)[-1] != "conftest.py":
        dotted = name.removesuffix(".py").replace("/", ".").removesuffix(".__init__")
        parts.append(f"import as `{dotted}`")
    if classes:
        parts.append("defines " + ", ".join(classes))
    if state:
        parts.append("module state " + ", ".join(state))
    if functions:
        parts.append("functions " + ", ".join(functions))
    if modules:
        parts.append("its own imports " + ", ".join(f"`{m}`" for m in modules))
    return "; ".join(parts)


_TS_INTERFACE = re.compile(r"^export\s+(?:interface|type)\s+(\w+)", re.M)
#: Name, then an optional generic list, the arguments, then an optional return type up to
#: the body brace. The generic clause is not optional in practice — `lib/api.ts` declares
#: `export async function api<T>(...)`, and a pattern without it silently rendered that
#: file as a bare name (caught before commit). The return-type clause stops at `{` or
#: newline, so an object-literal return type would truncate — no emitted file declares
#: one, and this reader is scoped to the expanders' known shapes by design.
_TS_FUNCTION = re.compile(
    r"^export\s+(?:async\s+)?function\s+(\w+)\s*(?:<[^>]*>)?\s*\(([^)]*)\)\s*(?::\s*([^{\n]+?))?\s*\{",
    re.M,
)
#: #871: `export class` had no clause at all, so frozen `lib/errors.ts` rendered as
#: "exports ERROR_STATUS; functions errorResponse(err)" — `ApiError`, the one seam the
#: error contract expects every route to use, was never named. Roll 12's original defect
#: is the invention that predicts: m001 passed a bare string to `errorResponse()`
#: (TypeScript-legal, the param is `unknown`) and every error path returned 500.
_TS_CLASS = re.compile(r"^export\s+(?:abstract\s+)?class\s+(\w+)", re.M)
_TS_CONSTRUCTOR = re.compile(r"constructor\s*\(([^)]*)\)", re.S)
#: Constructor parameter-property modifiers (`public code: string`) — stripped so the
#: rendered signature is the call form, not the declaration form.
_TS_PARAM_MODIFIERS = re.compile(r"^(?:(?:public|private|protected|readonly)\s+)+")
_TS_CONST = re.compile(r"^export\s+const\s+(\w+)", re.M)
#: #875: a const's TYPE and VALUES are facts no author was shown — `exports
#: ERROR_STATUS` alone let roll 13's qa author call `.get()` on a Record (a
#: TypeError inside the tests) and invent the status values it maps. Captures the
#: annotation and an inline object literal so both can be rendered.
_TS_CONST_DECL = re.compile(
    r"^export\s+const\s+(?P<name>\w+)(?:\s*:\s*(?P<type>[^=\n]+?))?\s*=\s*"
    r"(?P<body>\{[^}]*\})?",
    re.M,
)
_TS_FIELD = re.compile(r"^\s{2}(\w+\??: *[^\n;,]+)", re.M)
_TS_IMPORT = re.compile(r"""^import\s+[^'"]*from\s+['"]([^'"]+)['"]""", re.M)


def _ts_param_list(params: str) -> list[str]:
    """``table: string,\n  row: Record<string, unknown> = {}`` → the params, one string each.

    Splits on top-level commas only: a generic or object type carries its own commas
    (``Record<string, unknown>``), and splitting naively would invent parameters.
    Whitespace is collapsed; types and defaults are KEPT (#871) — see the revision note
    on the rendering site below.
    """
    segments: list[str] = []
    depth = 0
    current = ""
    for ch in params:
        if ch in "<([{":
            depth += 1
        elif ch in ">)]}":
            depth -= 1
        if ch == "," and depth == 0:
            segments.append(current)
            current = ""
        else:
            current += ch
    segments.append(current)
    return [" ".join(seg.split()) for seg in segments if seg.strip()]


def _ts_const_surface(source: str, names: list[str]) -> list[str]:
    """Each exported const as ``NAME: type = {k: v, ...}`` where the source declares it.

    #875: rendering the bare name told an author that ``ERROR_STATUS`` exists and nothing
    more — not that it is a ``Record`` rather than a ``Map``, and not which statuses it
    maps. Roll 13's qa suite called ``.get()`` on it (a runtime TypeError inside the
    tests) and asserted a status the map does not contain. Both facts are right there in
    the frozen source.

    Values are rendered only for an inline object literal, and only when short: the
    surface index is a reminder of declarations, not a second copy of the file. A const
    with a computed or long body degrades to name-and-type, which is still strictly more
    than the name alone.
    """
    declared: dict[str, str] = {}
    for match in _TS_CONST_DECL.finditer(source):
        name = match.group("name")
        type_hint = (match.group("type") or "").strip()
        body = (match.group("body") or "").strip()
        rendered = name
        if type_hint:
            rendered = f"{rendered}: {type_hint}"
        if body:
            compact = " ".join(body.split())
            if len(compact) <= 120:
                rendered = f"{rendered} = {compact}"
        declared[name] = rendered
    return [declared.get(name, name) for name in names]


def _ecmascript_surface(source: str) -> str:
    """One line describing what a frozen JS/TS module declares, or ``""``.

    The ``_python_surface`` counterpart, and the same reason for existing: pf-43 died
    because ``store.py``'s module state was omitted and the author wrote a task to build a
    store it already had. **A name the author cannot see is a name it will invent** — that
    holds regardless of language, and stack #2 had no reader at all.

    Regex rather than a parser, which is safe *here specifically*: these files are emitted
    by the stacks' own expander templates, so the shapes are known and fixed. This is not a
    general JS/TS reader and must not be reused as one — teaching the typed CHECKS to parse
    TS is S4's work and needs a real parser, because those read code the squad wrote.

    Named for ECMAScript rather than TypeScript because it covers both, and it covers both
    because the first version did not. It was written for stack #2 and read `.ts`/`.tsx`
    only, which left **stack #1's entire frontend still bare** — `App.jsx`, `main.jsx`,
    `api.js` — after a commit whose own message said the gap was on both stacks. The
    TypeScript-only constructs simply do not match in a `.js` file; nothing else needed to
    change.
    """
    interfaces: list[str] = []
    for match in _TS_INTERFACE.finditer(source):
        body = source[match.end() :].split("}", 1)[0]
        fields = [" ".join(f.split()).rstrip(",;") for f in _TS_FIELD.findall(body)]
        interfaces.append(
            f"`{match.group(1)}({', '.join(fields)})`" if fields else f"`{match.group(1)}`"
        )
    # #871 revises the #863 names-only ruling FOR THIS READER: types and defaults are
    # kept, and the return type is rendered. Roll 12's repair invented a numeric-id
    # scheme in exactly the blind spot names-only leaves — `find(table, id)` concealed
    # `id: string` and `nextId()` concealed its `string` return, so the repair wrote
    # `find('runs', Number(run_id))` and the tree stopped compiling. The types are
    # literal in the frozen source; concealing them traded a line's readability for a
    # terminal run. `_python_surface` deliberately stays names-only — no Python roll
    # has failed on a concealed type, and its frozen sources annotate optionally.
    # Signatures are backtick-wrapped so commas inside types (`Record<string, unknown>`)
    # never read as list separators.
    functions = []
    for name, params, ret in _TS_FUNCTION.findall(source):
        signature = f"{name}({', '.join(_ts_param_list(params))})"
        if ret.strip():
            signature += f": {ret.strip()}"
        functions.append(f"`{signature}`")
    # #871: a class's call surface is its constructor. Bounded at the next top-level
    # `export` so one class's constructor is never attributed to the class before it.
    classes: list[str] = []
    for match in _TS_CLASS.finditer(source):
        body = source[match.end() :]
        next_export = re.search(r"^export\s", body, re.M)
        if next_export:
            body = body[: next_export.start()]
        ctor = _TS_CONSTRUCTOR.search(body)
        ctor_params = [
            _TS_PARAM_MODIFIERS.sub("", p) for p in _ts_param_list(ctor.group(1) if ctor else "")
        ]
        classes.append(f"`{match.group(1)}({', '.join(ctor_params)})`")
    consts = _TS_CONST.findall(source)
    modules = sorted(set(_TS_IMPORT.findall(source)))

    parts = []
    if interfaces:
        parts.append("defines " + ", ".join(interfaces))
    if classes:
        parts.append("classes " + ", ".join(classes))
    if consts:
        parts.append("exports " + ", ".join(_ts_const_surface(source, consts)))
    if functions:
        parts.append("functions " + ", ".join(functions))
    if modules:
        # Labelled as the file's OWN imports for the same reason as the Python
        # reader (#787) — though here mimicry is usually correct, since sibling
        # files model the alias form (`@/lib/store`) the consumer should use.
        parts.append("its own imports " + ", ".join(f"`{m}`" for m in modules))
    return "; ".join(parts)


def _package_json_surface(source: str) -> str:
    """One line naming the dependency surface a ``package.json`` declares, or ``""``.

    A dependency list is a declaration surface exactly as a module's exports are: roll 9's
    qa suite opened with ``import request from 'supertest'`` against a manifest declaring
    no such package, and the suite could never collect. The index rendered the file as a
    bare name, so the closed set of importable packages was a fact no author was shown.
    Versions are dropped — the author needs the names, and pinning prose to versions
    would churn the index on every template bump.
    """
    try:
        data = json.loads(source)
    except ValueError:
        return ""
    if not isinstance(data, dict):
        return ""
    parts = []
    for key, label in (("dependencies", "dependencies"), ("devDependencies", "devDependencies")):
        section = data.get(key)
        if isinstance(section, dict) and section:
            parts.append(f"{label} " + ", ".join(sorted(section)))
    return "; ".join(parts)


#: File suffixes whose *interior* ``frozen_surface_index_lines`` can describe. Everything
#: else is listed by name alone.
#:
#: Declared rather than left implicit in an ``endswith(".py")`` (2a). The limit was read as
#: a stack-#2 gap when #849 found a Next.js author guessing at a frozen file it had no
#: declarations for — but the inventory shows **stack #1 renders 10 of its 15 frozen entries
#: bare too**, including the whole of `frontend/` (`App.jsx`, `api.js`, `main.jsx`). pf-42's
#: index has only ever described the Python half, on both stacks, and nobody noticed because
#: the checks that would trip on a frontend guess are bundler-level rather than
#: declaration-level.
#:
#: Naming it makes the gap countable and gives the appendix's "may not be checked at all"
#: rule a mechanical referent, and a test asserts the declaration and the renderers stay in
#: step. ``.ts``/``.tsx`` were added when 2a's inventory showed stack #2 rendering **every**
#: entry bare — the appendix's escape hatch had no line anywhere on that stack, so no frozen
#: file could be checked at all. ``.js``/``.jsx``/``.mjs`` followed in the same PR (this
#: comment previously still listed them as undescribed — stale the moment it merged).
#: Still short of complete: `.html` and `.json`-other-than-``package.json`` remain
#: undescribed on both stacks.
DESCRIBED_FROZEN_SUFFIXES: tuple[str, ...] = (".py", ".ts", ".tsx", ".js", ".jsx", ".mjs")

#: Basenames described regardless of suffix. ``package.json`` earned its entry at roll 9:
#: its dependency list is the closed set of packages a suite may import, the qa author was
#: never shown it, and the emitted suite opened with a package the manifest does not
#: declare. The prior reading — "``.json`` has no declarations to give" — was wrong in
#: exactly the way this index exists to prevent.
DESCRIBED_FROZEN_BASENAMES: tuple[str, ...] = ("package.json",)


def frozen_paths(manifest: InterfaceManifest | None) -> frozenset[str]:
    """The files a manifest's skeleton freezes: every file it expands that is not a fill slot.
    Scaffold-owned — regenerated from the manifest, never claimed by a task (#658), and never
    carried over from another tree (#1876): an increment's frozen files are its candidate
    manifest's, not the accepted tree's. Empty without a manifest."""
    if manifest is None:
        return frozenset()
    fills = set(fill_slot_paths(manifest))
    return frozenset(f["name"] for f in expand(manifest) if f["name"] not in fills)


def frozen_surface_index_lines(manifest: InterfaceManifest | None) -> list[str]:
    """One line per scaffold-frozen file, naming exactly what it declares (pf-42).

    The plan author is shown a criteria index covering the *fill slots* and nothing else
    — four files out of seventeen. The other thirteen are frozen, and the author has
    never been told they exist, let alone what is in them. So when it wants a check on
    one it invents the contents: pf-42 asserted a ``RunEvent`` field called
    ``meeting_location`` (the manifest says ``location``) and an ``import_present`` for
    ``backend.routes`` against a file that writes ``from .routes``. Neither could ever
    pass, and neither could be repaired — a frozen emission is restored before the check
    re-runs — so the plan was dead on arrival and cost a roll to discover.

    Derived by parsing the *expanded skeleton itself* rather than describing it by hand,
    so this index cannot drift from what the expander emits: change a template and the
    lines change with it.

    The companion to the plan-validation net (``cycles.frozen_check_validation``), and
    the same pairing as the repair path's model surface + unresolved-import gate: supply
    the authoritative fact so nothing has to guess, and verify deterministically so a
    guess can never cost a roll.

    Empty when there is no manifest (author mode, non-scaffold stacks) — additive.
    """
    if manifest is None:
        return []
    fills = set(fill_slot_paths(manifest))
    lines = []
    for f in expand(manifest):
        name = f["name"]
        if name in fills:
            continue
        if name.rsplit("/", 1)[-1] in DESCRIBED_FROZEN_BASENAMES:
            detail = _package_json_surface(f["content"])
        elif name.endswith(".py"):
            detail = _python_surface(f["content"], name)
        elif name.endswith((".ts", ".tsx", ".js", ".jsx", ".mjs")):
            detail = _ecmascript_surface(f["content"])
        else:
            detail = ""
        lines.append(f"- `{name}` — {detail}" if detail else f"- `{name}`")
    return lines


def qa_test_namespace(manifest: InterfaceManifest) -> tuple[str, ...]:
    """Workspace-relative directory prefixes that own QA test files for ``manifest.stack``.

    Deterministic for a given stack (no dependence on the manifest contents), so plan
    validation and Phase-2 write authorization derive the same surface. Raises for an unknown
    stack (parity with ``expand`` / ``fill_slot_paths``)."""
    return _stack(manifest.stack).qa_test_namespace


def within_namespace(norm: str, entry: str) -> bool:
    """Whether a normalized path lies in one namespace entry.

    The entry's own shape says how it is read, so a stack declares its convention rather
    than approximating it:

    - **A bare directory name** (``__tests__/``) is a *convention* — matched as a path
      segment at any depth, which is how a co-located test layout is expressed.
    - **A multi-segment entry** (``backend/tests/``) is a *location* — matched at the
      tree root, unchanged.

    #1292 is what the missing first case cost: ``nextjs_ts``'s convention is co-located
    ``__tests__/``, a root prefix cannot say that, so the declaration widened to ``app/``
    and ``lib/`` to reach under them — and thereby claimed all twelve application files
    its own expander seeds, including every API route.
    """
    bare = entry.strip("/")
    if "/" not in bare:
        return f"/{bare}/" in f"/{norm}"
    return norm.startswith(entry)


def is_qa_test_path_for_stack(path: str, stack: str) -> bool:
    """True when a workspace-relative ``path`` falls within ``stack``'s QA test namespace.

    Membership is by normalized directory entry (``./`` and ``//`` collapsed), read per
    ``within_namespace``; it does not resolve traversal — Phase-2 authorization owns
    canonical-target identity (D7). Stack-keyed (tolerant: unknown stack → no namespace) so
    bind-mode dispatch, which has the stack from the contract, can use it without a
    manifest."""
    norm = str(path).strip().lstrip("./").replace("//", "/")
    known = _STACKS.get(stack)
    return bool(known) and any(within_namespace(norm, ns) for ns in known.qa_test_namespace)


def is_qa_test_path(path: str, manifest: InterfaceManifest) -> bool:
    """Manifest-keyed convenience over ``is_qa_test_path_for_stack``."""
    return is_qa_test_path_for_stack(path, manifest.stack)


def harness_entry_modules(stack: str) -> tuple[str, ...]:
    """App entry modules a QA test must not import for ``stack`` (SIP-0100 harness boundary).

    Empty for a stack without a declared boundary — dispatch then binds no ``harness_boundary``
    check (author-mode / non-scaffolded parity)."""
    known = _STACKS.get(stack)
    return known.harness_entry_modules if known else ()


def names_entry_module(module: str, entry_modules: Iterable[str]) -> bool:
    """Whether ``module`` is one of ``entry_modules`` or a module inside one: an import the harness
    boundary refuses (SIP-0100). Read by the boundary itself and by dispatch, which drops an
    authored row requiring that import (#2572)."""
    return any(module == m or module.startswith(m + ".") for m in entry_modules)


def test_config_files_for_stack(stack: str) -> tuple[str, ...]:
    """The stack's test-runner configuration files outside its qa namespace (SIP-0109 §7.4)."""
    return _stack(stack).test_config_files


def qa_test_namespace_for_stack(stack: str) -> tuple[str, ...]:
    """The directory prefixes that own qa test files on ``stack`` (SIP-0100 D1).

    The stack-name twin of :func:`qa_test_namespace`, which takes a manifest. Empty for
    an unregistered stack, so a caller rendering the declaration gets nothing rather
    than a refusal — the same shape as :func:`harness_entry_modules` above.
    """
    known = _STACKS.get(stack)
    return known.qa_test_namespace if known else ()


def is_scaffoldable_stack(stack: str) -> bool:
    """True when ``stack`` has a registered walking-skeleton expander — i.e. a cycle on
    this stack can be scaffolded. Half of the authored-mode predicate
    (``cycles.manifest_authoring.authors_interface_manifest``): only scaffoldable cycles
    dispatch an authoring stage, so a non-scaffoldable stack never produces a manifest
    describing a skeleton nothing can build."""
    return bool(stack) and stack in _STACKS


def scaffoldable_stacks() -> tuple[str, ...]:
    """The stacks with a walking-skeleton expander, by name: SIP-0105's blueprints."""
    return tuple(sorted(_STACKS))


@dataclass(frozen=True)
class ScaffoldStack:
    """Everything the scaffold knows about one stack, in one place (#S1).

    These five facts were four module-level dicts and one function with the answer written
    inline. Spread out, each new stack had to remember to appear in five places, and
    forgetting produced a *plausible* wrong answer rather than an error — ``fill_slot_paths``
    guarded on whether a stack was registered and then returned FastAPI's slot map to
    whoever asked, so a second stack would have inherited ``backend/routes.py`` silently.

    Deliberately **today's fields and nothing more**. Naming it ``ScaffoldStack`` rather than
    a blueprint is also deliberate: the Stack Blueprint SIP is not accepted, its schema is
    meant to be written against two real stacks, and a consolidation that quietly minted its
    vocabulary would prejudge exactly the question that SIP exists to answer.
    """

    name: str
    #: Manifest → the walking skeleton, as ``{"name", "content"}`` files.
    expand: Callable[[InterfaceManifest], list[dict[str, str]]]
    #: Manifest → the files a dev fills bodies into. Everything else ``expand`` emits is
    #: frozen; the verification contract pins those by hash and hangs criteria only on these.
    fill_slots: Callable[[InterfaceManifest], tuple[str, ...]]
    #: SIP-0100 D1: workspace-relative directory prefixes that own QA test files. A QA file
    #: outside this surface is an unauthorized write.
    qa_test_namespace: tuple[str, ...] = ()
    #: SIP-0109 §7.4: the files outside ``qa_test_namespace`` that configure the test runner
    #: and nothing else. The baseline-evaluator overlay takes them from the candidate with its
    #: tests; the candidate-verifier overlay takes them from a criterion's frozen bundle. A file
    #: that configures the build too (a vite config) is product code, and is not listed.
    test_config_files: tuple[str, ...] = ()
    #: SIP-0100 harness boundary: app entry modules a QA test must NOT import — it consumes
    #: the scaffold-owned ``client`` fixture instead. ``app.main``/``main`` are the recurring
    #: wrong guesses that killed pf-25/26.
    harness_entry_modules: tuple[str, ...] = ()
    #: #503: the stack name the typed-check evaluators are keyed on, which is the CHECK
    #: implementation's vocabulary rather than the scaffold's — "fastapi", not the profile
    #: name. Empty means the checks skip, which is the conservative default #503 chose.
    check_stack: str = ""
    #: #3935: where the packaged app serves a file as it is written, so that a link to it is a
    #: right one. A path ending in "/" is a directory whose files are served from the app's root;
    #: any other is one file, served under its own name. Only what the rendered packaging ships.
    served_asset_paths: tuple[str, ...] = ()
    #: #818: the verification-criteria pack ``scaffold_contract`` emits for this stack —
    #: which kinds of fill slot it has, what evidence proves each kind, and what proves the
    #: deliverable builds and its suite ran. A *name*, not a callable, so the check
    #: vocabulary stays in the emitter layer; same indirection as ``check_stack``.
    #:
    #: **The default is deliberately asymmetric with ``check_stack``.** An unset
    #: ``check_stack`` means the typed checks *skip*, and a skip is safe because
    #: ``CheckOutcome.skipped`` is not executed-and-passed under SIP-0096 — it surfaces as
    #: unverified. An unset ``criteria_pack`` means the emitter **refuses**, because the
    #: failure it prevents is not a missing check but a *wrong* contract: before #818 a
    #: stack with no pack fell through to the FastAPI view branch and derived a contract
    #: that every gate accepted. Visible-and-unverified has a safe default; silently-wrong
    #: does not.
    criteria_pack: str = ""
    #: #1126: how a suite on this stack invokes the application, for the self-mocking
    #: detector — the import that proves the app is invoked, the mock that replaces the
    #: subject, the mock that replaces the network seam. ``None`` means the detector cannot
    #: judge this stack and its check is recorded as skipped, never as clean.
    app_invocation: AppInvocation | None = None
    #: #822: the probe-boot profile ``handlers.probe_runner`` uses to stand this stack's app
    #: up for behavioral probes — the launcher and entry point (``uvicorn backend.main:app``
    #: vs ``node dist/server.js``) and the readiness path. A *name*, like ``criteria_pack``,
    #: so the boot vocabulary stays in the runner layer.
    #:
    #: **Not derived from the sandbox ``EnvironmentContract``**, which also carries a
    #: ``START_APPLICATION`` command: that argv runs *inside the sandbox container*, where
    #: ``INSTALL_DEPENDENCIES`` built ``.sandbox-venv``. Probes run in the qa container
    #: against a fresh temp dir with no venv, on ``sys.executable``. Two execution contexts,
    #: not one fact duplicated — the interpreter is context-specific, only the launcher and
    #: entry point are stack-specific.
    probe_profile: str = ""
    #: #832: the ``DEVELOPMENT_PROFILES`` entry this stack requires — the prompt text,
    #: ``source_filter`` and ``test_framework`` a dev agent is given.
    #: A *name*, like the two fields above, so the capability vocabulary stays in its layer.
    #:
    #: Exists because a cycle declared its stack **twice**: ``build_profile`` selecting this
    #: registry and ``development_profile`` selecting that one, the same literal on adjacent CRP
    #: lines, bound by convention alone. Nothing stopped a cycle from expanding one stack's
    #: skeleton while instructing the dev agent to write another stack's files — every
    #: emission landing outside the fill slots, surfacing only as a plan that claims nothing.
    #:
    #: Not a collapse of the two registries: ``python_cli``, ``python_api`` and ``react_app``
    #: are free-form capabilities for cycles with no scaffold stack at all. Not every dev
    #: capability is a stack; every stack needs one.
    development_profile: str = ""
    #: SIP-0104: the test-scaffold emitter this stack opts into — deterministic behavior
    #: shells with fill slots, emitted beside the skeleton at seed time. A *name* pointing
    #: at ``verification_scaffold_emission._EMITTERS``, like the three fields above.
    #:
    #: The default sides with ``check_stack``, not ``criteria_pack``: an unset field means
    #: the stack has NOT opted in (SIP-0104 §8 — opt-in is explicit and all-or-nothing) and
    #: emission is skipped, which is today's behavior — the qa author writes the whole
    #: suite, visibly. A partial or guessed scaffold is the silently-wrong class, which is
    #: why a stack whose facts cannot support every derivation must refuse to declare this
    #: rather than declare it approximately. Set-but-unregistered refuses at emission
    #: (the #838 two-registries-disagree class).
    verification_scaffold: str = ""
    #: #911/#912: how this stack renders the error contract — the frozen module, the
    #: import and raise forms, and the envelope's second field. A *value*, not a name:
    #: unlike the registries the fields above index, this is four short strings with no
    #: other layer that owns them, and the two prompt surfaces that need it (repair
    #: instructions and the qa fill brief) must render from ONE declaration or they
    #: drift apart — which is exactly how a Python `errors.py` came to be described to
    #: a TypeScript author. Unset means the stack states no seam and both surfaces stay
    #: silent rather than guessing.
    error_seam: ErrorSeam | None = None
    #: #1013: whether this stack's skeleton pins a declared ``success_status`` in
    #: FROZEN structure the fill cannot change. FastAPI does — ``status_code=`` lands
    #: in the route decorator (the pf-39 fix), so an implementer inherits the status
    #: mechanically and prose silence is harmless. The Next.js skeleton only writes it
    #: as a TODO comment INSIDE the fill body, which the fill replaces — V38 slot 6
    #: proved the comment does not survive (manifest declared 201, dev shipped 200).
    #: The framing-consistency omission check fires only for stacks where this is
    #: False: there, plan prose is the sole channel that carries the status to the
    #: implementer. Default False — silently-wrong has no safe default, and an
    #: unregistered/unknown stack has no skeleton at all.
    skeleton_pins_success_status: bool = False
    #: #3722: the lines the developer's model-surface brief says about this stack's frozen models
    #: module: its path, each name it defines with its fields, which of them may hold no value, and
    #: what a name it lacks does here. Held to the generated bytes by a test. Unset means the brief
    #: is empty: a stack without lines of its own is told nothing, rather than another stack's.
    model_brief_lines: Callable[[InterfaceManifest], list[str]] | None = None
    #: #1131: the lines the developer's model-surface brief adds about this stack's frozen
    #: store — the names it defines, how to import them, why not to shadow them (pf-45).
    #: A callable over the manifest because the names derive from the entities. Until the
    #: move this paragraph was written inline in ``model_surface_instructions`` and told
    #: EVERY stack that ``backend/store.py`` defines its stores and to
    #: ``from .store import`` them — including the one whose store is ``lib/store.ts``
    #: (measured 2026-09-01 on the Next.js fixture manifest). Unset means the brief says
    #: nothing about the store: a stack without a paragraph of its own declares none
    #: rather than inheriting another stack's.
    store_brief_lines: Callable[[InterfaceManifest], list[str]] | None = None
    #: #668: the frozen API client's call surface, one line per export, for the suite
    #: author who mocks beneath it — data derived from the bytes the stack freezes; the
    #: prose is the appendix asset's. Unset means the stack freezes no client the suite
    #: author needs shown (Next.js suites call route handlers directly).
    client_surface_lines: Callable[[InterfaceManifest], list[str]] | None = None
    #: #668: the same client as a declaration — path, module specifier, exports, the
    #: prefix it adds and the envelope key it unwraps — for the suite-side
    #: ``client_mock_surface`` check, bound at plan time as self-contained params. Unset
    #: means the stack freezes no client a suite could mock, and the planner binds nothing
    #: (Next.js suites call route handlers directly).
    client_surface: ClientSurface | None = None
    #: SIP-0109 §8.1: where a campaign criterion's own test file lives, by the criterion's
    #: surface kind (``endpoint``, ``client_route``), as a template on ``{criterion}``. The file
    #: is the criterion's alone: its verifier bundle is frozen from it, and a later increment's
    #: test changes never touch it. Inside ``qa_test_namespace`` (held by the stack inventory).
    #: Empty means the stack cannot host a campaign increment's criteria, and asking refuses.
    criterion_test_files: tuple[tuple[str, str], ...] = ()
    #: #2577: the request asset that tells an endpoint criterion's test author how to call a
    #: route so the test fails on the application before the change as an assertion, not at
    #: collection (SIP-0109 §8.2). Empty for a stack whose test client already answers a missing
    #: route (stack #1's ``client`` fixture answers 404).
    criterion_route_harness: str = ""
    #: How a criterion test imports the stack's frozen route caller (#2577), which the stack
    #: declares among its ``test_config_files`` so every criterion's bundle carries it.
    route_caller_import: str = ""
    #: #2602: the request asset that tells a page criterion's (``client_route``) test author how
    #: to load its page and answer its fetches so the test fails on the application before the
    #: change at its anchor's assertion, not at collection (SIP-0109 §8.2). Empty for a stack
    #: whose page tests reach a page through a frozen entry: stack #1's render the frozen ``App``
    #: under a ``MemoryRouter`` at the page's path, and on the accepted tree a path its ``App``
    #: doesn't route renders the shell without the view's test ids.
    criterion_page_harness: str = ""
    #: How a criterion test imports the stack's frozen page loader (#2602), declared among its
    #: ``test_config_files`` beside the route caller.
    page_loader_import: str = ""
    #: SIP-0109 §8.3: how this stack's app is stood up so its pages can be read — a *name*
    #: in ``handlers.route_rendering``, like ``probe_profile``. Empty means its pages cannot
    #: be read, and every declared route is ``blocked_unverified``, never passed.
    render_profile: str = ""
    #: #1962: the rules this stack's frozen bytes decide that a campaign proposal must be told,
    #: beyond the two ``frozen_conventions_for`` derives from other fields. Shakeout 9's first
    #: proposal asserted "no capacity key" against FastAPI's frozen null (#1948); the 2.0 set's
    #: asserted name trimming the frozen ``NonBlankStr`` already did. Each entry is held to the
    #: generated bytes by a test in ``test_scaffold.py``. Empty means the stack declares none, and
    #: the proposal is told nothing rather than another stack's convention.
    frozen_conventions: tuple[FrozenConvention, ...] = ()


_STACKS: dict[str, ScaffoldStack] = {
    _FASTAPI_REACT_NAME: ScaffoldStack(
        name=_FASTAPI_REACT_NAME,
        expand=_expand_fullstack_fastapi_react,
        fill_slots=_fill_slots_fullstack_fastapi_react,
        test_config_files=("conftest.py", "frontend/src/test-setup.js"),
        # ``frontend/src/__tests__/`` is where this stack seeds its own harness
        # (``stack_fastapi_react.py``, ``_HARNESS_TEST_JSX``) and therefore where the qa
        # role emits beside it. The declaration named only ``frontend/src/tests/``, a
        # directory the stack never writes — so no React frontend suite was inside its
        # own stack's qa namespace, and every ownership decision keyed on it (#1130's
        # own-frame attribution among them) read the suite as nobody's (#1270).
        # ``test_qa_namespace_covers_what_the_stack_seeds`` holds this to the expander.
        qa_test_namespace=("backend/tests/", "frontend/src/__tests__/", "frontend/src/tests/"),
        harness_entry_modules=("backend.main", "app.main", "main"),
        check_stack="fastapi",
        # Vite copies `public/` into `dist`, which nginx serves from the root.
        served_asset_paths=("frontend/public/",),
        # Today a pack is named for the stack that needs it; the indirection exists so a
        # later stack can share one (a FastAPI+Vue stack wants these same backend criteria)
        # without minting a fourth stack vocabulary to express it.
        criteria_pack=_FASTAPI_REACT_NAME,
        error_seam=ERROR_SEAM_FASTAPI,
        probe_profile="fastapi_uvicorn",
        app_invocation=_APP_INVOCATION_FASTAPI_REACT,
        # A declared success_status lands in the frozen route decorator
        # (``status_code=``, the pf-39 fix) — structural, fill-proof.
        skeleton_pins_success_status=True,
        development_profile=_FASTAPI_REACT_NAME,
        model_brief_lines=_model_brief_lines_fastapi_react,
        store_brief_lines=_store_brief_lines_fastapi_react,
        client_surface_lines=_client_surface_lines_fastapi_react,
        client_surface=_CLIENT_SURFACE_FASTAPI_REACT,
        criterion_test_files=(
            ("endpoint", "backend/tests/criteria/test_{criterion}.py"),
            ("client_route", "frontend/src/__tests__/criteria/{criterion}.test.jsx"),
        ),
        render_profile="vite_dev_proxy",
        frozen_conventions=(
            # #1125: ``_model_source`` freezes each optional no-default field ``<type> | None =
            # None``; pydantic returns it as null.
            FrozenConvention(ConventionKind.UNSET_OPTIONAL_VALUE, (("unset_value", "null"),)),
            # #593: every required request string is ``NonBlankStr``, and the frozen validation
            # handler refuses a blank one with the contract's ``validation_error``.
            FrozenConvention(
                ConventionKind.REQUIRED_STRING_TRIMMED, (("code", "validation_error"),)
            ),
            # #2114: ``_model_source`` emits each request shape as a plain ``BaseModel``, and
            # pydantic ignores a field it does not declare. Shakeout 7's "a capacity-2 run takes a
            # second join" held on the accepted tree for that reason alone.
            FrozenConvention(ConventionKind.UNDECLARED_FIELD_IGNORED),
        ),
    ),
    # #822 stack #2, a module from the start; stack #1 joined it in #1131 (the reference
    # contract's frozen digests are the proof that the move changed no template byte).
    _NEXTJS_TS_NAME: ScaffoldStack(
        name=_NEXTJS_TS_NAME,
        expand=_expand_nextjs_ts,
        fill_slots=_fill_slots_nextjs_ts,
        # #2577, #2602: the frozen route caller and page loader ride every criterion's bundle,
        # as the setup does.
        test_config_files=(
            "vitest.config.ts",
            "vitest.setup.ts",
            _ROUTE_CALLER_PATH_NEXTJS_TS,
            _PAGE_LOADER_PATH_NEXTJS_TS,
        ),
        # Co-located `__tests__/` beside source, not a directory prefix at the tree root —
        # one of the three FastAPI-shaped assumptions S2 selected this stack to break. The
        # bare name is the declaration of that convention; `within_namespace` reads it as a
        # segment at any depth. #1292: it previously carried `app/` and `lib/` beside it, to
        # reach co-located tests through a root-prefix match, and those two entries claimed
        # every application file the expander seeds — which is what defeated the emission
        # guard in `verification_scaffold_emission`.
        qa_test_namespace=("__tests__/",),
        # Node module resolution has no import boundary between tests and app, so there is
        # no equivalent of `backend.main` to forbid. Declared empty as a fact, not an omission.
        harness_entry_modules=(),
        # Empty: the typed-check evaluators are Python AST implementations and were never
        # verified against this stack, so they skip rather than being fed a guess (#503's
        # conservative default, and #822 bend 6).
        check_stack="",
        # Next builds these into `.next`. The rendered image doesn't copy `public/`, so a file
        # there isn't served.
        served_asset_paths=(
            "app/favicon.ico",
            "app/robots.txt",
            "app/sitemap.xml",
            "app/manifest.json",
            "app/manifest.webmanifest",
        ),
        criteria_pack=_NEXTJS_TS_NAME,
        error_seam=ERROR_SEAM_NEXTJS_TS,
        probe_profile="nextjs_next_start",
        # #1973 (SIP-0109 §24p): its pages are read from the app ``next start`` serves.
        render_profile="next_start",
        app_invocation=_APP_INVOCATION_NEXTJS_TS,
        model_brief_lines=_model_brief_lines_nextjs_ts,
        # #2534's page suites mock or stub beneath the frozen client, so its author is shown it.
        client_surface_lines=_client_surface_lines_nextjs_ts,
        client_surface=_CLIENT_SURFACE_NEXTJS_TS,
        development_profile=_NEXTJS_TS_NAME,
        # SIP-0104: the first (and so far only) stack with a deterministic test scaffold.
        # Stack #1 deliberately does not declare one — opt-in is explicit, never inherited.
        verification_scaffold=_NEXTJS_TS_NAME,
        # #2511: both files are ones this stack's runner collects (``VITEST_SUITE_GLOBS``, #1534).
        # A page criterion's is ``.test.tsx`` again, now that the runner collects it (#2531) and
        # runs it in a DOM (#2534): its test renders the page, which loads its data in the browser.
        criterion_test_files=(
            ("endpoint", "__tests__/criteria/{criterion}.test.ts"),
            ("client_route", "__tests__/criteria/{criterion}.test.tsx"),
        ),
        # #2577: an endpoint criterion's test calls its route through the frozen route caller.
        criterion_route_harness="request.increment_route_harness_appendix_nextjs_ts",
        route_caller_import=_ROUTE_CALLER_IMPORT_NEXTJS_TS,
        # #2602: a page criterion's test loads its page through the frozen page loader, and
        # answers the page's fetches through the route caller.
        criterion_page_harness="request.increment_page_harness_appendix_nextjs_ts",
        page_loader_import=_PAGE_LOADER_IMPORT_NEXTJS_TS,
        # #1950: the frozen types write an optional field ``field?: type`` and the frozen store
        # adds no default, so what a create without it returns is each build's handler's choice.
        # 225 stored handlers return it left out, null and "" (#1950's comment of 2026-10-05).
        # #2114: the route handlers that parse a request body are fill slots, so what a build
        # does with a field the manifest does not declare is its own.
        frozen_conventions=(
            FrozenConvention(ConventionKind.UNSET_OPTIONAL_UNFIXED),
            FrozenConvention(ConventionKind.UNDECLARED_FIELD_UNFIXED),
        ),
    ),
}


def _stack(stack: str) -> ScaffoldStack:
    """The registered stack, or the same refusal every accessor used to raise separately."""
    known = _STACKS.get(stack)
    if known is None:
        raise ValueError(f"no scaffold expander for stack {stack!r}; available: {sorted(_STACKS)}")
    return known


def hosts_campaign_increments(stack: str) -> bool:
    """True when a campaign can run on ``stack`` (#2443): it is scaffoldable, and it declares
    where a campaign criterion's own test file lives (SIP-0109 §8.1), without which an
    increment's criteria have nowhere to go."""
    known = _STACKS.get(stack) if stack else None
    return known is not None and bool(known.criterion_test_files)


def render_profile_name_for(stack: str) -> str:
    """The render profile ``stack`` declares (SIP-0109 §8.3), or ``""`` for a stack whose pages
    cannot be read — or one not registered."""
    known = _STACKS.get(stack)
    return known.render_profile if known else ""


def criterion_route_harness_for(stack: str) -> str:
    """The request asset telling ``stack``'s endpoint criterion tests how to call a route (#2577),
    or ``""`` when the stack needs none, or isn't registered."""
    known = _STACKS.get(stack) if stack else None
    return known.criterion_route_harness if known else ""


def route_caller_import_for(stack: str) -> str:
    """How ``stack``'s criterion tests import its frozen route caller (#2577), or ``""``."""
    known = _STACKS.get(stack) if stack else None
    return known.route_caller_import if known else ""


def criterion_page_harness_for(stack: str) -> str:
    """The request asset telling ``stack``'s page criterion tests how to load a page (#2602), or
    ``""`` when the stack needs none, or isn't registered."""
    known = _STACKS.get(stack) if stack else None
    return known.criterion_page_harness if known else ""


def page_loader_import_for(stack: str) -> str:
    """How ``stack``'s criterion tests import its frozen page loader (#2602), or ``""``."""
    known = _STACKS.get(stack) if stack else None
    return known.page_loader_import if known else ""


def criterion_test_path(stack: str, criterion_id: str, surface_kind: str) -> str:
    """A campaign criterion's own test file on ``stack`` (SIP-0109 §8.1): where the qa role
    writes the test that discriminates it, and the file its verifier bundle is frozen from.

    The id is kept to letters, digits and ``_`` so it is a valid module name on every runner.
    Raises ``ValueError`` for a stack, or a surface kind, that declares no such file: a
    criterion with nowhere to live is refused, never placed by guess."""
    templates = dict(_stack(stack).criterion_test_files)
    template = templates.get(str(surface_kind))
    if template is None:
        raise ValueError(
            f"stack {stack!r} declares no criterion test file for a {surface_kind!r} criterion "
            f"(declared: {sorted(templates)})"
        )
    return template.format(criterion=criterion_module_name(criterion_id))


def criterion_module_name(criterion_id: str) -> str:
    """A criterion's id as its test file names it: kept to letters, digits and ``_``, so the file
    is a valid module name on every runner. Two ids can name one file (``T-1``, ``T_1``), so a
    proposal's ids must name distinct ones (SIP-0109 §24cj)."""
    return re.sub(r"[^A-Za-z0-9_]", "_", criterion_id)


def skeleton_pins_success_status_for(stack: str) -> bool:
    """Whether *stack*'s skeleton pins declared success statuses in frozen structure (#1013).

    ``False`` for unknown stacks — no registration means no skeleton, so prose is the
    only channel and the conservative answer is "not pinned". Lives here for the same
    reason ``check_stack_for`` does: one answer to "which stacks does this system know."
    """
    known = _STACKS.get(stack)
    return bool(known and known.skeleton_pins_success_status)


def brief_carries_success_status_for(stack: str) -> bool:
    """Whether *stack*'s DEVELOPER BRIEF states declared success statuses (#1049).

    The second deterministic channel, and the sibling of
    ``skeleton_pins_success_status_for`` above — they are the two ways the fact can
    reach an implementer without a human remembering to write it down, so they belong
    side by side and are read together by the framing gate.

    #1042 threads the declared status onto the dev brief's response surface, but only
    where that surface renders: a scaffoldable stack whose development profile declares a
    fill-only template. A stack with no such template gets no appendix, so prose
    remains its sole channel and the omission check must still block there.

    ``False`` for unknown stacks and unresolvable capabilities — the conservative answer
    when we cannot prove the fact travels is that it does not.
    """
    # deferred (cycle): stacks.development_profiles loads this module
    from squadops.stacks.development_profiles import get_development_profile

    known = _STACKS.get(stack)
    if known is None or not is_scaffoldable_stack(stack):
        return False
    try:
        capability = get_development_profile(known.development_profile)
    except ValueError:
        return False
    return bool(capability.fill_only_template)


def check_stack_for(stack: str) -> str | None:
    """The typed-check evaluator vocabulary for ``stack``, or ``None`` (#503).

    Lives here so "which stacks does this system know?" has one answer. The mapping is
    conservative by design: an unmapped stack yields ``None`` and its checks skip, rather
    than being fed a guess the evaluators were never verified against.
    """
    known = _STACKS.get(stack)
    return (known.check_stack or None) if known else None


def app_invocation_for(stack: str) -> AppInvocation | None:
    """How a suite on ``stack`` invokes the application, or ``None`` (#1126).

    Companion to :func:`check_stack_for`, for the same reason: "what does this stack count
    as invoking the app" has one answer, and it is the stack's. ``None`` for an unknown or
    undeclaring stack — the self-mocking detector then judges nothing and its row is
    recorded as skipped, never as clean.
    """
    known = _STACKS.get(stack)
    return known.app_invocation if known else None


def client_surface_for(stack: str) -> ClientSurface | None:
    """The frozen API client a suite on ``stack`` mocks beneath, or ``None`` (#668).

    Companion to :func:`app_invocation_for`, for the same reason: what a suite's mock of
    the client must honour has one answer, and it is the stack's. ``None`` for an unknown
    or undeclaring stack — the planner then binds no ``client_mock_surface`` row, and a
    hand-authored row without the declaration skips rather than judging.
    """
    known = _STACKS.get(stack)
    return known.client_surface if known else None


def criteria_pack_for(stack: str) -> str:
    """The verification-criteria pack ``stack`` declares, or ``""`` (#818).

    Companion to :func:`check_stack_for`, and the same reason for existing: the stack
    registry is the one place that answers "what does this stack use". Returning the empty
    string for an unknown or undeclaring stack keeps this accessor total; the *refusal*
    belongs to the emitter, which is the layer that knows a missing pack means it cannot
    produce a correct contract.
    """
    known = _STACKS.get(stack)
    return known.criteria_pack if known else ""


def probe_profile_for(stack: str) -> str:
    """The probe-boot profile ``stack`` declares, or ``""`` (#822).

    Total, like :func:`criteria_pack_for`: what to *do* about an undeclared profile belongs
    to the probe runner, whose caller treats probes as additive evidence that may report
    not-executed but must never raise.
    """
    known = _STACKS.get(stack)
    return known.probe_profile if known else ""


def development_profile_for(stack: str) -> str:
    """The ``DEVELOPMENT_PROFILES`` entry ``stack`` requires, or ``""`` (#832)."""
    known = _STACKS.get(stack)
    return known.development_profile if known else ""


def verification_scaffold_for(stack: str) -> str:
    """The test-scaffold emitter ``stack`` opts into, or ``""`` (SIP-0104).

    Total, like its three siblings: ``""`` means the stack has not opted in and callers
    skip emission (today's authored-suite path). The refusal for a *declared but
    unregistered* emitter belongs to ``verification_scaffold_emission``, the layer that
    knows the registries disagree.
    """
    known = _STACKS.get(stack)
    return known.verification_scaffold if known else ""


def resolve_development_profile(resolved_config: Mapping[str, Any] | None) -> str | None:
    """The development profile a cycle actually runs, or ``None`` if its config contradicts itself.

    One rule (#832): **the stack declares it; the config may restate it but not contradict
    it.** A ``build_profile`` naming a scaffoldable stack is the authority, so an absent
    ``development_profile`` is derived rather than defaulted to ``python_cli`` — which is how a
    fullstack cycle could otherwise be handed CLI prompts.

    ``None`` means *contradiction*, and is deliberately distinguished from ``""``: the caller
    is preflight, which must reject rather than silently pick a side. Overriding an explicit
    config value would hide the drift instead of ending it.

    A cycle with no scaffoldable ``build_profile`` is a free-form generation cycle
    (``python_cli``, ``react_app``); its ``development_profile`` is returned untouched.
    """
    config = resolved_config or {}
    declared = str(config.get("development_profile") or "")
    required = development_profile_for(str(config.get("build_profile") or ""))
    if not required:
        return declared
    if declared and declared != required:
        return None
    return required


def scaffold_stack_for(resolved_config: Mapping[str, Any] | None) -> str:
    """The scaffold stack a cycle's config names, or ``""`` (#822).

    Sibling of ``cycles.acceptance_evaluation.resolve_check_stack``, and deliberately not the
    same function: that one maps ``build_profile`` through to the *evaluator* vocabulary
    (``"fastapi"``), while boot profiles are keyed on the scaffold stack itself
    (``"fullstack_fastapi_react"``). Collapsing them would reintroduce the vocabulary
    confusion S3 still owes a reconciliation for.
    """
    config = resolved_config or {}
    profile = config.get("build_profile")
    return str(profile) if profile and str(profile) in _STACKS else ""
