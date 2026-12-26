"""The deploy service's entrypoint (SIP-0119 §3.1).

Composition root: reads its own ``SQUADOPS__DEPLOY__*`` section, binds the host, the journal's file
and the realm's keys through their factories, and wraps the service in its HTTP interface.

Config note: as the sandbox service and the remote worker do, it reads only its own section and
never ``load_config()``, which resolves every ``secret://`` reference of the platform. The one
secret it holds is its client's, and that is read from the deploy's own environment file each time
it is used, so there is one copy of it.

It runs on the host, as a unit of its own (``infra/systemd/squadops-deployer.service``), from a clone
of its own. Run with:  uvicorn --factory squadops.deploy.main:build_app --port 8010
"""

from __future__ import annotations

from fastapi import FastAPI

from squadops.config.env_section import section_from_env
from squadops.config.schema import DeployServiceConfig
from squadops.deploy.api import create_app
from squadops.deploy.release_files import ReleaseFiles
from squadops.deploy.service import DeployService

_ENV_PREFIX = "SQUADOPS__DEPLOY__"

#: What ``GET /api/v1/deploys/procedure`` serves, from the service's own clone.
PROCEDURE = "docs/ops/deploy_recovery.md"


def deploy_config_from_env() -> DeployServiceConfig:
    return DeployServiceConfig.model_validate(
        section_from_env(_ENV_PREFIX, DeployServiceConfig.model_fields)
    )


def build_app() -> FastAPI:
    from adapters.auth.factory import create_auth_provider
    from adapters.deploy.factory import (
        create_deploy_host,
        create_deploy_journal,
        create_release_files,
        own_directory,
    )

    config = deploy_config_from_env()
    # Before anything is read or written there: nobody else on the box may enter it (§3.1).
    own_directory(config.state_dir)
    service = DeployService(create_deploy_host(config), create_deploy_journal(config))
    auth = create_auth_provider(
        "keycloak",
        issuer_url=config.issuer_url,
        issuer_public_url=config.issuer_public_url,
        audience=config.audience,
        jwks_file=config.state_dir / "realm-keys.json",
    )
    return create_app(
        service,
        auth=auth,
        procedure=lambda: (config.clone_dir / PROCEDURE).read_text(encoding="utf-8"),
        release_files=ReleaseFiles(create_release_files(config)),
    )
