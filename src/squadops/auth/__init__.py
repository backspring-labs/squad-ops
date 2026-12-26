"""
Auth domain models for SquadOps (SIP-0062).

Identity, TokenClaims, AuthContext, Role, Scope, and auth exceptions.
"""

from squadops.auth.models import (
    AuthContext,
    AuthUnavailableError,
    Identity,
    IdentityResolutionError,
    IdentityType,
    Role,
    Scope,
    TokenClaims,
    TokenExpiredError,
    TokenValidationError,
)

__all__ = [
    "AuthContext",
    "Identity",
    "AuthUnavailableError",
    "IdentityResolutionError",
    "IdentityType",
    "Role",
    "Scope",
    "TokenClaims",
    "TokenExpiredError",
    "TokenValidationError",
]
