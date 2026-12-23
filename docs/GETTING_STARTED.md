# Getting Started with SquadOps

This guide walks you through bootstrapping a fresh machine from `git clone` to a fully operational SquadOps environment.

## Quick Start

### macOS (dev-mac)

```bash
git clone https://github.com/backspring-labs/squad-ops.git
cd squad-ops
./scripts/bootstrap/bootstrap.sh dev-mac
```

A Docker Desktop that is already on the Mac is used as it is. Without one, bootstrap asks before it
installs it. Answer no, and it sets up the Python environment and says that `.env`, the services
and the models wait for a run that has Docker.

### Windows / WSL2 (dev-pc)

```bash
git clone https://github.com/backspring-labs/squad-ops.git
cd squad-ops
./scripts/bootstrap/bootstrap.sh dev-pc
```

### DGX Spark (local-spark)

```bash
git clone https://github.com/backspring-labs/squad-ops.git
cd squad-ops
./scripts/bootstrap/bootstrap.sh local-spark
```

## What Bootstrap Sets Up

Start a fresh checkout with bootstrap. A bare `docker-compose up -d` stops and names the first
value it is missing, because compose requires values that bootstrap writes.

- **Tools and Python.** The profile's system tools, Python 3.12, a `.venv` with the project
  installed in editable mode, and the test requirements.
- **Credentials.** `scripts/dev/ops/deploy_credentials.py ensure` writes this deploy's own values
  to `.env` and derives the files under `secrets/` that compose mounts. Nothing is written by
  hand, and `.env.example` holds placeholders only.
- **Services.** The compose services, then the Keycloak realm sync, which sets each client's secret
  and the admin user's password from `.env`.
- **Models.** The Ollama models the profile lists.
- **The doctor.** `squadops doctor <profile>` runs at the end, and bootstrap prints the sign-in
  line.

On `dev-mac` and `dev-pc`, a tool, Python or credentials step that fails stops the bootstrap, and
its name is the last line printed. Fix what it printed above and run the same command again. A
service or a model that fails is named by the doctor at the end.

## Verify Your Environment

After bootstrap completes, verify everything is working:

```bash
squadops doctor <profile>
```

For example: `squadops doctor dev-mac`

Doctor checks Python version, venv, system tools, Docker services, the integration-test database's isolation from the deployment database, Ollama models, and auth token. Fix any failures using the guidance it provides.

### Targeted checks

```bash
squadops doctor dev-mac --check python    # Python + venv only
squadops doctor dev-mac --check tools     # System dependencies only
squadops doctor dev-mac --check docker    # Docker services only
squadops doctor dev-mac --check models    # Ollama models only
squadops doctor dev-mac --check database  # The integration-test role is refused by the deployment DB
squadops doctor dev-mac --json            # Machine-readable output
```

## What's Next

1. **Login** (Keycloak auth required for API access). The admin user's password is this deploy's
   own, in `.env`:
   ```bash
   source .venv/bin/activate && set -a && source .env && set +a
   SQUADOPS_PASSWORD="$SQUADOPS_ADMIN_PASSWORD" squadops login -u squadops-admin
   ```

2. **Run a cycle**:
   ```bash
   squadops cycles create play_game --squad-profile smoke --request-profile smoke
   squadops cycles show play_game <cycle-id>
   ```
   The `smoke` squad runs on `qwen2.5:3b-instruct`, which every profile pulls, and checks the
   plumbing. `lite` needs `qwen2.5:7b`. `full` needs `qwen3.6:27b`, which only `local-spark` pulls.

3. **Monitor**: Check Prefect UI at `http://localhost:4200` and LangFuse at `http://localhost:3001`. Prefect asks for a user name and a password: any user name works, and the password is `SQUADOPS_PREFECT_API_KEY` in `.env`. From another machine, open Prefect only over a VPN or an SSH tunnel, because it doesn't encrypt its traffic (`docs/ops/credential_lifetimes.md` §5).

## Where the Services Answer

```bash
curl http://localhost:8001/health/infra    # the services the runtime API depends on
curl http://localhost:8001/health/agents   # each agent's heartbeat
```

| What | Where |
|------|-------|
| Runtime API | `http://localhost:8001` |
| Console | `http://localhost:4040` |
| Keycloak | `http://localhost:8180` |
| Prefect | `http://localhost:4200` |
| LangFuse | `http://localhost:3001` |
| Grafana | `http://localhost:3000` |

`docker-compose.yml` is the source for every port.

## Rebuild After a Change

```bash
./scripts/dev/ops/rebuild_and_deploy.sh runtime-api agents   # after a change under src/squadops/
./scripts/dev/ops/rebuild_and_deploy.sh console              # the console alone
./scripts/dev/ops/rebuild_and_deploy.sh all                  # everything
python scripts/dev/verify_loaded.py                          # after a rebuild: the loaded checks
```

The agents and the runtime API are built from the same source, so a change under `src/squadops/`
rebuilds both.

## Profiles

| Profile | Target | Python | Models | Notes |
|---------|--------|--------|--------|-------|
| `dev-mac` | macOS workstation | pyenv 3.12 | qwen2.5:7b, llama3.1:8b, qwen2.5:3b-instruct | Homebrew, Docker Desktop |
| `dev-pc` | WSL2 / Ubuntu | pyenv 3.12 | qwen2.5:7b, llama3.1:8b, qwen2.5:3b-instruct | APT, Docker Engine |
| `local-spark` | NVIDIA DGX Spark | system 3.12 | qwen2.5:3b-instruct, qwen2.5:7b, qwen3.6:27b | GPU required, large models |

Each profile's file is the source: `config/profiles/bootstrap/<profile>.yaml` for the tools and the
models, and `scripts/bootstrap/profiles/<profile>.sh` for the steps.

## Bootstrap Options

```bash
./scripts/bootstrap/bootstrap.sh <profile> [options]

Options:
  --skip-docker   Skip Docker service startup
  --skip-models   Skip Ollama model pulls
  --dry-run       Print commands without executing
  --yes / -y      Skip confirmation prompts
```

Or via the CLI wrapper (validates profile schema first):

```bash
squadops bootstrap <profile> [--skip-docker] [--skip-models] [--dry-run] [--yes]
```

## Troubleshooting

### Doctor shows failures

Run `squadops doctor <profile> --json` to get machine-readable output. Each failed check includes a `fix_command` you can run directly.

### Docker services not starting

```bash
docker-compose up -d          # Start all services
docker-compose ps             # Check service status
docker-compose logs postgres  # Check specific service logs
```

### An agent reads offline

Give it a minute for its first heartbeat, then read its log. The agents' containers are named for
them: `squadops-max`, `squadops-neo`, and so on.

```bash
docker logs squadops-max      # One agent's log
```

### A port is in use

```bash
lsof -i :8001                 # What holds the port
```

### Ollama models missing

```bash
ollama list                   # See what's installed
ollama pull qwen2.5:7b        # Pull a specific model
```

### Python environment issues

```bash
python --version              # Check Python version
ls .venv/                     # Check venv exists
pip install -e .              # Re-install in editable mode
```

### Bootstrap script not found (CLI)

If `squadops bootstrap` reports the script is missing, you're likely running from an installed package without the repo checkout. Use `./scripts/bootstrap/bootstrap.sh` directly instead.
