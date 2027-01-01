"""
Auth domain models (SIP-0062 Section 6.3).

Frozen dataclasses for identity, token claims, authorization context, and audit events.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime


class TokenValidationError(Exception):
    """Raised when a JWT token fails validation."""


class TokenExpiredError(TokenValidationError):
    """The token was signed by the identity provider and its lifetime has passed (#3546). The one
    failure a client recovers from by itself: it takes a new token and sends the request again."""


class AuthUnavailableError(Exception):
    """The token wasn't judged: the identity provider's keys couldn't be read (#3804). No word on
    the token, so it isn't a ``TokenValidationError``. The same request may pass a moment later."""


class IdentityResolutionError(Exception):
    """Raised when token claims cannot be mapped to a domain Identity."""


class Role:
    """Canonical role constants."""

    ADMIN = "admin"
    OPERATOR = "operator"
    VIEWER = "viewer"
    # Service role held by the squadops-agent service account (#326): lets agent
    # containers report their own status via the authed lane, and ask for a remote
    # operation, read it and cancel it (SIP-0117 R5.6). Nothing else.
    AGENT = "agent"
    # Service role held by the squadops-worker service account (SIP-0117 R5.3): lets a
    # remote-execution worker register, claim an operation and report on it, nothing else.
    WORKER = "worker"
    # SIP-0109 §13 (#1799): the operator's two seats. The supervisor supervises a campaign —
    # reads it, rules at its increment gate, takes and releases the box lease, and pauses
    # it — and manages it (#1940, §24az): creates, starts and aborts it, materializes its
    # package, and resumes its own pause. Resuming an escalation, a limit's pause or the
    # owner's pause stays the owner's (``admin``). Triage reads, and nothing else (#1719).
    CAMPAIGN_SUPERVISOR = "campaign-supervisor"
    CAMPAIGN_TRIAGE = "campaign-triage"
    # SIP-0113 §10ag, §10ah (#3534): whoever evaluates held out. It reads the held-out steps and
    # evidence, and builds, rules on, approves and purges nothing. ``scenarios.separation`` refuses
    # it beside a role that implements, and in a Campaign it acted in.
    OUTCOME_REVIEWER = "outcome-reviewer"
    # SIP-0119 §3.3 (#3532): the deploy route's three. Whoever asks for a deploy, whoever verifies
    # it, and the deploy service's own service account (squadops-deploy-service), which tells the
    # runtime that a deploy holds the box and what a verifier read. One client never holds the first
    # two together.
    DEPLOYER = "deployer"
    DEPLOY_VERIFIER = "deploy-verifier"
    DEPLOY_SERVICE = "deploy-service"
    # SIP-0119 §6.5 (#3547): whoever prepares a release. It hands the release's records file to the
    # deploy service to be scanned, and fetches the file that was. It reads what the records are made
    # from as a viewer, and can't publish.
    RELEASE_PREPARER = "release-preparer"
    # SIP-0120 §3.6, SIP-0109 §24fx (#3913): the host's side of an engineering session, which tells the
    # runtime that one opens or closes, and does nothing else there.
    ENGINEERING_HOST = "engineering-host"


class Scope:
    """Canonical scope constants."""

    CYCLES_READ = "cycles:read"
    CYCLES_WRITE = "cycles:write"
    AGENTS_READ = "agents:read"
    AGENTS_WRITE = "agents:write"
    TASKS_READ = "tasks:read"
    TASKS_WRITE = "tasks:write"
    ADMIN_WRITE = "admin:write"
    # SIP-0109 §13: read a campaign and its control log; supervise it (rule, lease, pause);
    # manage it (create, start, abort, package, resume the supervisor's pause; #1940, §24az; and
    # the draft's integration check, SIP-0112 H.30, which may sync a Project and re-validate it only
    # within its bounded delegation: READY, after its own sync, at that sync's commit, fenced. It
    # implies no other validation: POST …/syncs and …/validate stay admin:write);
    # control it (resume an escalation, a limit's pause or the owner's pause; grant the operator a
    # Campaign's goal-set curation, SIP-0115 Q41) — the last is the owner's alone.
    CAMPAIGNS_READ = "campaigns:read"
    CAMPAIGNS_SUPERVISE = "campaigns:supervise"
    CAMPAIGNS_MANAGE = "campaigns:manage"
    CAMPAIGNS_CONTROL = "campaigns:control"
    # SIP-0110 §0.6 (slice 3d): read Cross-Cycle Memory's lessons; draft a revision (the auditor,
    # the outer loop's seat, D15); approve or revoke one, which is the owner's alone.
    MEMORY_READ = "memory:read"
    MEMORY_DRAFT = "memory:draft"
    MEMORY_APPROVE = "memory:approve"
    # SIP-0110 §5aw (#3205): start a lesson's replay on the deploy's agents, and read its record.
    # It spends the deploy's model time and writes no lesson: drafting is memory:draft, and
    # promoting one stays memory:approve, the owner's alone.
    MEMORY_REPLAY = "memory:replay"
    # SIP-0110 Appendix A §A.3.3 (#2177): write a project note; write and confirm a project
    # instruction. Held by the admins who hold memory:approve until a project membership model
    # exists (Q27). A user-private note or preference needs neither: its owner writes it.
    MEMORY_NOTE = "memory:note"
    MEMORY_INSTRUCT = "memory:instruct"
    # SIP-0113 §4.1 (#2413): Outcome Evaluation's held-out scenario suites. Read a suite's goals and
    # state; draft one (the supervisor, the 2.4 plan's D2); approve one, and purge what evaluations
    # kept, which are the owner's alone; read the held-out steps and evidence, the reviewer's and
    # the owner's (§10ah). No squad agent's role holds any of them.
    SCENARIOS_READ = "scenarios:read"
    SCENARIOS_DRAFT = "scenarios:draft"
    SCENARIOS_APPROVE = "scenarios:approve"
    SCENARIOS_REVIEW = "scenarios:review"
    # SIP-0117 R3.3, R5.3: the workers API, as a worker uses it: register a session, heartbeat,
    # claim an operation and submit its result. Held by the worker role alone; no person's role
    # and no squad agent's holds it.
    WORKERS_SERVE = "workers:serve"
    # #3047: read the worker registry: each live session's health, what it serves and holds,
    # and its worker's recent refused results. A person's read; a worker's role doesn't hold it.
    WORKERS_READ = "workers:read"
    # SIP-0117 R5.6 (ruled 2026-11-11): ask for a remote operation, read it and cancel it. Held
    # by the agent role alone: the handler of ``qa.run_remote_operation`` runs in an agent, and
    # this is how its request reaches the queue. A worker's role doesn't hold it, so a worker
    # can't queue work for itself, and no person's role does.
    OPERATIONS_REQUEST = "operations:request"
    # SIP-0109 §24dw (#2287): take and give back the box's lease outside every campaign, for the
    # operator's own inference. Not campaigns:supervise, which is a campaign's: this lease is held
    # by none. Held by admin; grantable to a dedicated operator role.
    BOX_OPERATE = "box:operate"
    # SIP-0109 §24fu, SIP-0119 §3.5 (#3532): take, move and give back a deploy's hold on the box,
    # and record a deploy record's verification (SIP-0119 §6.2). The deploy service's; and admin's,
    # so that the owner can release a hold that nothing else will.
    BOX_DEPLOY = "box:deploy"
    # SIP-0109 §24fx, SIP-0120 §3.6 (#3913): say that an engineering session opens and closes. The host's
    # side alone, and not admin's: only the host knows whether its machine is gone, a session closed by
    # anybody else lets a counted Campaign launch beside one that runs, and one that nobody closes ends
    # by its own time.
    BOX_ENGINEERING = "box:engineering"
    # SIP-0119 §3.2, §3.3: read the deploys; ask for one; verify one; authorize one. **No route of
    # the runtime asks for any of the four.** They are the deploy service's own, which is a process
    # of its own, and they are declared here because every role and scope of the realm is. The admin
    # authorizes, and neither deploys nor verifies.
    DEPLOYS_READ = "deploys:read"
    DEPLOYS_EXECUTE = "deploys:execute"
    DEPLOYS_VERIFY = "deploys:verify"
    DEPLOYS_AUTHORIZE = "deploys:authorize"
    # SIP-0119 §6.5 (#3547), the deploy service's too: have a release's records file scanned for the
    # deploy's secrets; read what a scanned file is, and fetch it. Neither reads anything of a deploy.
    RELEASE_FILES_SUBMIT = "release-files:submit"
    RELEASE_FILES_READ = "release-files:read"


# Role → implied scopes (#270). Keycloak is role-centric — it issues realm roles
# (admin/operator/viewer), not fine-grained OAuth scopes — so holding a role
# grants its scopes. The effective scope set (token scopes ∪ role-implied) is
# what `require_scopes` evaluates, which lets #150's scope-gated cycle routes
# honor the realm's documented role model ("operator = start/stop cycles")
# without a Keycloak change. Single-sourced here so route guards and the realm
# stay reconcilable.
ROLE_SCOPES: dict[str, frozenset[str]] = {
    Role.ADMIN: frozenset(
        {
            Scope.CYCLES_READ,
            Scope.CYCLES_WRITE,
            Scope.AGENTS_READ,
            Scope.AGENTS_WRITE,
            Scope.TASKS_READ,
            Scope.TASKS_WRITE,
            Scope.ADMIN_WRITE,
            Scope.CAMPAIGNS_READ,
            Scope.CAMPAIGNS_SUPERVISE,
            Scope.CAMPAIGNS_MANAGE,
            Scope.CAMPAIGNS_CONTROL,
            Scope.MEMORY_READ,
            Scope.MEMORY_DRAFT,
            Scope.MEMORY_APPROVE,
            Scope.MEMORY_REPLAY,
            Scope.MEMORY_NOTE,
            Scope.MEMORY_INSTRUCT,
            Scope.SCENARIOS_READ,
            Scope.SCENARIOS_DRAFT,
            Scope.SCENARIOS_APPROVE,
            Scope.SCENARIOS_REVIEW,
            Scope.WORKERS_READ,
            Scope.BOX_OPERATE,
            Scope.BOX_DEPLOY,
            Scope.DEPLOYS_READ,
            Scope.DEPLOYS_AUTHORIZE,
            Scope.RELEASE_FILES_READ,
        }
    ),
    Role.OPERATOR: frozenset(
        {
            Scope.CYCLES_READ,
            Scope.CYCLES_WRITE,
            Scope.AGENTS_READ,
            Scope.TASKS_READ,
            Scope.TASKS_WRITE,
            Scope.CAMPAIGNS_READ,
            Scope.MEMORY_READ,
            Scope.WORKERS_READ,
        }
    ),
    Role.VIEWER: frozenset(
        {
            Scope.CYCLES_READ,
            Scope.AGENTS_READ,
            Scope.TASKS_READ,
            Scope.CAMPAIGNS_READ,
            Scope.MEMORY_READ,
            Scope.WORKERS_READ,
        }
    ),
    Role.AGENT: frozenset(
        {
            Scope.AGENTS_WRITE,
            Scope.OPERATIONS_REQUEST,
        }
    ),
    Role.WORKER: frozenset(
        {
            Scope.WORKERS_SERVE,
        }
    ),
    Role.CAMPAIGN_SUPERVISOR: frozenset(
        {
            Scope.CYCLES_READ,
            Scope.CAMPAIGNS_READ,
            Scope.CAMPAIGNS_SUPERVISE,
            Scope.CAMPAIGNS_MANAGE,
            Scope.MEMORY_READ,
            # SIP-0110 §5aw: the supervisor tests a lesson it can't promote.
            Scope.MEMORY_REPLAY,
            Scope.SCENARIOS_READ,
            Scope.SCENARIOS_DRAFT,
            Scope.WORKERS_READ,
        }
    ),
    Role.CAMPAIGN_TRIAGE: frozenset(
        {
            Scope.CYCLES_READ,
            Scope.CAMPAIGNS_READ,
            Scope.MEMORY_READ,
            Scope.SCENARIOS_READ,
            Scope.WORKERS_READ,
        }
    ),
    Role.OUTCOME_REVIEWER: frozenset(
        {
            Scope.SCENARIOS_READ,
            Scope.SCENARIOS_REVIEW,
            Scope.RELEASE_FILES_READ,
        }
    ),
    Role.DEPLOYER: frozenset(
        {
            Scope.DEPLOYS_READ,
            Scope.DEPLOYS_EXECUTE,
        }
    ),
    Role.DEPLOY_VERIFIER: frozenset(
        {
            Scope.DEPLOYS_READ,
            Scope.DEPLOYS_VERIFY,
        }
    ),
    Role.DEPLOY_SERVICE: frozenset(
        {
            Scope.BOX_DEPLOY,
        }
    ),
    Role.RELEASE_PREPARER: frozenset(
        {
            Scope.RELEASE_FILES_SUBMIT,
            Scope.RELEASE_FILES_READ,
        }
    ),
    Role.ENGINEERING_HOST: frozenset(
        {
            Scope.BOX_ENGINEERING,
        }
    ),
}


def scopes_for_roles(roles: tuple[str, ...]) -> frozenset[str]:
    """Union of the scopes implied by ``roles`` (#270). Unknown roles contribute
    nothing — a token with no mapped role gets no implied scopes."""
    implied: set[str] = set()
    for role in roles:
        implied |= ROLE_SCOPES.get(role, frozenset())
    return frozenset(implied)


class IdentityType:
    """Identity type constants."""

    HUMAN = "human"
    SERVICE = "service"


@dataclass(frozen=True)
class TokenClaims:
    """Parsed JWT claims."""

    subject: str
    issuer: str
    audience: str | tuple[str, ...]
    expires_at: datetime
    issued_at: datetime
    roles: tuple[str, ...] = field(default_factory=tuple)
    scopes: tuple[str, ...] = field(default_factory=tuple)
    raw_claims: dict = field(default_factory=dict, repr=False)


@dataclass(frozen=True)
class Identity:
    """Resolved domain identity."""

    user_id: str
    display_name: str
    roles: tuple[str, ...] = field(default_factory=tuple)
    scopes: tuple[str, ...] = field(default_factory=tuple)
    identity_type: str = IdentityType.HUMAN


@dataclass(frozen=True)
class AuthContext:
    """Authorization check result."""

    granted: bool
    identity: Identity | None = None
    denial_reason: str | None = None


@dataclass(frozen=True)
class AuditEvent:
    """Structured security audit event (SIP-0062 Phase 3b)."""

    action: str  # e.g. "auth.token_validated", "auth.token_rejected"
    actor_id: str  # Identity.user_id or "anonymous"
    actor_type: str  # "human" | "service" | "unknown"
    resource_type: str  # e.g. "api"
    event_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    timestamp: datetime = field(default_factory=lambda: datetime.now(UTC))
    resource_id: str | None = None  # e.g. request path
    result: str = "success"  # "success" | "denied" | "error"
    denial_reason: str | None = None
    metadata: tuple[tuple[str, str], ...] = field(default_factory=tuple)
    request_id: str | None = None  # From X-Request-ID
    ip_address: str | None = None
