"""The deploy service's adapters, by its own configuration (SIP-0119 §3.1)."""

from __future__ import annotations

import os
from pathlib import Path

from adapters.deploy.compose_host import ComposeHost
from adapters.deploy.containers import Containers
from adapters.deploy.database import Database
from adapters.deploy.environment import CLIENT_SECRET, Environment
from adapters.deploy.journal_file import FileJournal
from adapters.deploy.rehearsal import Rehearsal
from adapters.deploy.release_files import KeptReleaseFiles
from adapters.deploy.revisions import Revisions
from adapters.deploy.runtime import RuntimeClient
from adapters.deploy.shell import Shell
from squadops.config.schema import DeployServiceConfig
from squadops.ports.deploy import DeployHostPort, DeployJournalPort, ReleaseFilesPort


def own_directory(path: Path) -> None:
    """Make the service's directory, for its account alone, or refuse to start on one that another
    account owns or may enter: whoever can write the journal decides what the service believes."""
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    held = path.stat()
    if path.is_symlink() or held.st_uid != os.getuid() or held.st_mode & 0o077:
        raise PermissionError(f"{path} isn't this account's alone")


def create_deploy_journal(config: DeployServiceConfig) -> DeployJournalPort:
    return FileJournal(config.state_dir / "journal.jsonl")


def create_release_files(config: DeployServiceConfig) -> ReleaseFilesPort:
    shell = Shell(Environment(config.deploy_dir).secrets)
    return KeptReleaseFiles(
        Containers(shell, deploy=config.deploy_dir, project=config.compose_project),
        Revisions(shell, clone=config.clone_dir, deploy=config.deploy_dir),
        deploy=config.deploy_dir,
        state=config.state_dir,
    )


def create_deploy_host(config: DeployServiceConfig) -> DeployHostPort:
    if config.provider != "compose":
        raise ValueError(f"Unknown deploy provider: {config.provider}")
    environment = Environment(config.deploy_dir)
    shell = Shell(environment.secrets)
    revisions = Revisions(shell, clone=config.clone_dir, deploy=config.deploy_dir)
    containers = Containers(shell, deploy=config.deploy_dir, project=config.compose_project)
    database = Database(shell, containers, backups=config.state_dir / "backups")
    return ComposeHost(
        shell=shell,
        revisions=revisions,
        containers=containers,
        database=database,
        runtime=RuntimeClient(
            base_url=config.runtime_url,
            token_url=f"{config.issuer_url.rstrip('/')}/protocol/openid-connect/token",
            client_id=config.client_id,
            client_secret=lambda: environment.value(CLIENT_SECRET),
        ),
        environment=environment,
        rehearsal=Rehearsal(
            shell, revisions, environment, state=config.state_dir, database=database
        ),
        deploy=config.deploy_dir,
        clone=config.clone_dir,
        logs=config.state_dir / "logs",
        bootstrap_profile=config.bootstrap_profile,
    )
