"""What each realm role's description says in the identity provider's console (#3525).

An operator deciding what a principal may do reads the role's description there. It used to be
prose written beside the role, and it drifted from the scopes the code gives the role: the
supervisor's said it couldn't create or abort a Campaign after ``campaigns:manage`` let it do
both. So the description is built here from ``ROLE_SCOPES``: one sentence saying whose role it is,
then the role's scopes, or every scope it lacks when that is the shorter list (the admin's). ``tests/unit/auth/test_realm_parity.py`` holds every realm export to it,
and the realm sync brings a realm that already exists to the export's text.
"""

from __future__ import annotations

from squadops.auth.models import ROLE_SCOPES, Role, Scope

#: The identity provider stores a role's description in 255 characters.
DESCRIPTION_LIMIT = 255

#: Whose role it is. It says nothing of what the role may do: the scopes after it say that.
ROLE_PURPOSE: dict[str, str] = {
    Role.ADMIN: "The administrator's role.",
    Role.OPERATOR: "An operator who runs cycles.",
    Role.VIEWER: "A reader of dashboards and status.",
    Role.AGENT: "The squad agents' service identity.",
    Role.WORKER: "A remote-execution worker's service identity.",
    Role.CAMPAIGN_SUPERVISOR: "A Campaign's supervisor (SIP-0109 §13).",
    Role.CAMPAIGN_TRIAGE: "A Campaign's triage reader (#1719).",
    Role.OUTCOME_REVIEWER: "A held-out evaluation's reviewer (SIP-0113 §10ag).",
    Role.DEPLOYER: "Whoever asks the deploy service for a deploy (SIP-0119 §3.3).",
    Role.DEPLOY_VERIFIER: "Whoever verifies a deploy, never its deployer (SIP-0119 §3.3).",
    Role.DEPLOY_SERVICE: "The deploy service's own service identity (SIP-0119 §3.5).",
    Role.RELEASE_PREPARER: "Whoever prepares a release, and can't publish it (SIP-0119 §6.5).",
    Role.ENGINEERING_HOST: "The host's side of an engineering session (SIP-0120 §3.6).",
}


def compact_scopes(scopes: frozenset[str]) -> str:
    """``scopes`` grouped by resource, each group's actions sorted:
    ``campaigns: manage, read; cycles: read``."""
    by_resource: dict[str, list[str]] = {}
    for scope in sorted(scopes):
        resource, _, action = scope.partition(":")
        by_resource.setdefault(resource, []).append(action)
    return "; ".join(
        f"{resource}: {', '.join(actions)}" for resource, actions in by_resource.items()
    )


def every_scope() -> frozenset[str]:
    """Every scope the code defines (``Scope``'s constants)."""
    return frozenset(
        value for name, value in vars(Scope).items() if name.isupper() and isinstance(value, str)
    )


def role_description(role: str) -> str:
    """The description a realm export carries for ``role``: its purpose, then its scopes, or
    ``all but`` the ones it lacks when those are fewer. Raises ``KeyError`` for a role the code
    doesn't define, and ``ValueError`` when the text no longer fits the provider's column: a cut
    description would name some of a role's scopes as if they were all of them."""
    held = ROLE_SCOPES[role]
    lacked = every_scope() - held
    scopes = (
        compact_scopes(held) if len(held) <= len(lacked) else f"all but {compact_scopes(lacked)}"
    )
    text = f"{ROLE_PURPOSE[role]} Scopes: {scopes}"
    if len(text) > DESCRIPTION_LIMIT:
        raise ValueError(
            f"role {role!r}'s description is {len(text)} characters, over the identity provider's "
            f"{DESCRIPTION_LIMIT}: shorten its purpose, or say how a role with this many scopes "
            "is to be described"
        )
    return text
