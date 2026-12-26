#!/bin/bash
# Rebuild and deploy SquadOps containers with updated code
# Ensures all infrastructure (including Ollama) is running first
# Can be run in background - logs to rebuild_deploy.log
#
# Usage:
#   ./scripts/dev/ops/rebuild_and_deploy.sh                           # Rebuild everything (default)
#   ./scripts/dev/ops/rebuild_and_deploy.sh all                       # Rebuild everything
#   ./scripts/dev/ops/rebuild_and_deploy.sh console                   # Rebuild only console service
#   ./scripts/dev/ops/rebuild_and_deploy.sh agents                    # Rebuild every agent service the compose file defines
#   ./scripts/dev/ops/rebuild_and_deploy.sh agents max neo            # Rebuild only specified agents
#   ./scripts/dev/ops/rebuild_and_deploy.sh agents max nat neo eve data glyph  # Rebuild specified agents
#   ./scripts/dev/ops/rebuild_and_deploy.sh runtime-api agents        # Rebuild runtime-api and default agents
#   ./scripts/dev/ops/rebuild_and_deploy.sh runtime-api               # Rebuild only runtime-api
#   ./scripts/dev/ops/rebuild_and_deploy.sh sandbox                   # Rebuild and start the sandbox service
#
# The sandbox service is opt-in (`profiles: ["sandbox"]`, SIP-0102): `all` rebuilds it only when
# this deploy already runs it, and `sandbox` rebuilds and starts it (#2193).
#
# Environment variables:
#   FORCE_REBUILD=1                             # Use --no-cache for full rebuild
#
# Exit: 0 only when every step passed and everything it started is healthy by its end, with no crash
# since; 1 otherwise, with the reason (#370, #3642, #3653).

set -e

# Enable BuildKit for cache mount support in Dockerfiles
export DOCKER_BUILDKIT=1

# Get repository root directory (parent of scripts/)
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
cd "$REPO_ROOT"

# Derive source hash for Docker cache busting (invalidates source layers on new commits).
# #80: the runtime-api image also records it on every cycle, so a build from uncommitted
# changes to what the images copy is marked -dirty rather than claiming a clean commit.
SOURCE_HASH=$("$REPO_ROOT/scripts/dev/ops/source_hash.sh")
export SOURCE_HASH

# #1720: what the deploy record names as its writer.
DEPLOY_INVOCATION="rebuild_and_deploy.sh ${*:-all}"

# Shared secret-provisioning helpers (agent client secret, #326/#371).
source "$REPO_ROOT/scripts/dev/ops/secrets.sh"

# Parse command-line arguments
REBUILD_CONSOLE=false
REBUILD_AGENTS=false
REBUILD_RUNTIME_API=false
# #2193: true (named), auto (`all`: only when the deploy runs it) or false.
REBUILD_SANDBOX=auto
REBUILD_ALL=true
AGENT_LIST=()

if [ $# -gt 0 ]; then
    REBUILD_ALL=false
    REBUILD_SANDBOX=false
    i=0
    while [ $i -lt $# ]; do
        i=$((i + 1))
        arg="${!i}"
        case "$arg" in
            console)
                REBUILD_CONSOLE=true
                ;;
            agents)
                REBUILD_AGENTS=true
                # Collect agent names after "agents" until next service keyword
                i=$((i + 1))
                while [ $i -le $# ]; do
                    next_arg="${!i}"
                    case "$next_arg" in
                        console|runtime-api|runtime_api|sandbox|all)
                            # Hit another service keyword, back up and break
                            i=$((i - 1))
                            break
                            ;;
                        *)
                            # Add agent name to list
                            AGENT_LIST+=("$next_arg")
                            ;;
                    esac
                    i=$((i + 1))
                done
                i=$((i - 1))  # Adjust for loop increment
                ;;
            runtime-api|runtime_api)
                REBUILD_RUNTIME_API=true
                ;;
            sandbox)
                REBUILD_SANDBOX=true
                ;;
            all)
                REBUILD_ALL=true
                REBUILD_CONSOLE=true
                REBUILD_AGENTS=true
                REBUILD_RUNTIME_API=true
                [ "$REBUILD_SANDBOX" = true ] || REBUILD_SANDBOX=auto
                ;;
            *)
                echo "Unknown argument: $arg"
                echo "Usage: $0 [console] [agents [agent1 agent2 ...]] [runtime-api] [sandbox] [all]"
                echo "  Examples:"
                echo "    $0 console                   # Build only console"
                echo "    $0 agents                    # Build every agent service the compose file defines"
                echo "    $0 agents max neo            # Build only max and neo"
                echo "    $0 runtime-api console       # Build runtime-api and console"
                exit 1
                ;;
        esac
    done
else
    # Default: rebuild everything
    REBUILD_CONSOLE=true
    REBUILD_AGENTS=true
    REBUILD_RUNTIME_API=true
fi

# Log file for background execution (in repo root)
LOG_FILE="$REPO_ROOT/rebuild_deploy.log"
exec > >(tee -a "$LOG_FILE") 2>&1

echo "======================================"
echo "Logging to: $LOG_FILE"
echo "Monitor with: tail -f $LOG_FILE"
echo "======================================"
echo ""
echo -e "${BLUE}💡 Tip: Monitor progress in another terminal with:${NC}"
echo -e "${YELLOW}   tail -f $LOG_FILE${NC}"
echo ""

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

echo -e "${BLUE}🚀 SquadOps Rebuild & Deploy${NC}"
echo "================================"
echo -e "${BLUE}Target services:${NC}"
if [ "$REBUILD_ALL" = true ]; then
    echo -e "  ${YELLOW}✓${NC} All services (runtime-api, console, agents)"
else
    [ "$REBUILD_RUNTIME_API" = true ] && echo -e "  ${YELLOW}✓${NC} runtime-api"
    [ "$REBUILD_CONSOLE" = true ] && echo -e "  ${YELLOW}✓${NC} console"
    [ "$REBUILD_AGENTS" = true ] && echo -e "  ${YELLOW}✓${NC} agents"
fi
echo ""

# Function to check if Ollama is running
check_ollama() {
    # #2249: where the deploy runs Ollama in a container (the Spark's overlay), it is
    # infrastructure: started here, before anything that calls it. Compose refusing the question
    # isn't a "no" (#3654): its reason is printed above.
    local services
    if ! services=$(docker compose config --services); then
        echo -e "${RED}❌ Compose can't read this deploy's files (see above). Nothing was started.${NC}"
        exit 1
    fi
    if grep -qx ollama <<< "$services"; then
        echo -e "${BLUE}🔍 Starting Ollama's container...${NC}"
        docker compose up -d --wait ollama || return 1
    fi
    echo -e "${BLUE}🔍 Checking Ollama (localhost:11434)...${NC}"
    
    if curl -s --connect-timeout 2 http://localhost:11434/api/version > /dev/null 2>&1; then
        echo -e "${GREEN}✅ Ollama is running on localhost:11434${NC}"
        return 0
    elif curl -s --connect-timeout 2 http://host.docker.internal:11434/api/version > /dev/null 2>&1; then
        echo -e "${GREEN}✅ Ollama is accessible at host.docker.internal:11434${NC}"
        return 0
    else
        echo -e "${RED}❌ Ollama is not running or not accessible${NC}"
        echo -e "${YELLOW}   Please start Ollama first:${NC}"
        echo -e "${YELLOW}   - macOS: ollama serve${NC}"
        echo -e "${YELLOW}   - Or ensure it's running on port 11434${NC}"
        return 1
    fi
}

# Function to check database connectivity

# SIP-0111 §5.6: the deploy runs one engine, the one its .env records (engine_switch.py writes it at
# every switch). On TensorFold, step 1 must not start Ollama beside it, and the restarts below keep
# the clients on it through docker-compose.tensorfold.yml in COMPOSE_FILE. A TensorFold serving a
# deploy whose .env says Ollama is a switch left half-done: refused, never guessed at.
DEPLOY_ENGINE="$(.venv/bin/python scripts/dev/ops/engine_switch.py deploy-engine 2>/dev/null || echo unknown)"
TENSORFOLD_SERVING=false
if docker inspect -f '{{.State.Running}}' squadops-tensorfold 2>/dev/null | grep -qx true; then
    TENSORFOLD_SERVING=true
fi
if [ "$DEPLOY_ENGINE" = "tensorfold" ] && [ "$TENSORFOLD_SERVING" != true ]; then
    echo -e "${RED}❌ The deploy's engine is TensorFold (COMPOSE_FILE in .env), but it is not serving.${NC}"
    echo -e "${YELLOW}   Start it: python scripts/dev/ops/engine_switch.py to-tensorfold infra/tensorfold/recipes/<recipe>.yaml${NC}"
    echo -e "${YELLOW}   or move the deploy back: python scripts/dev/ops/engine_switch.py to-ollama${NC}"
    exit 1
fi
if [ "$DEPLOY_ENGINE" != "tensorfold" ] && [ "$TENSORFOLD_SERVING" = true ]; then
    echo -e "${RED}❌ TensorFold is serving (squadops-tensorfold), but the deploy's .env records ${DEPLOY_ENGINE}: a deploy would start Ollama beside it.${NC}"
    echo -e "${YELLOW}   Finish the switch first: python scripts/dev/ops/engine_switch.py to-ollama (or to-tensorfold <recipe>)${NC}"
    exit 1
fi

# #2006: every credential compose reads is the deploy's own, held in .env, and compose refuses
# to resolve without one, so this runs before the first compose call, which is step 1's (#3654).
# A deploy that predates #2006 adopts the values it already runs with
# (docs/ops/credential_rotation.md rotates them).
if ! ensure_deploy_credentials; then
    echo -e "${RED}❌ Could not ensure the deploy's credentials (scripts/dev/ops/deploy_credentials.py)${NC}"
    exit 1
fi

# #3536: the runtime API mounts this one read-only. Docker makes a missing mount's directory as
# root, and the host's log archive then can't write to it.
mkdir -p var/campaign_logs

# Step 1: Check the engine (external service)
echo ""
echo -e "${BLUE}📊 Step 1: Checking infrastructure prerequisites...${NC}"
if [ "$DEPLOY_ENGINE" = "tensorfold" ]; then
    echo -e "${GREEN}✅ TensorFold serves this deploy (engine_switch.py); Ollama stays stopped${NC}"
elif ! check_ollama; then
    echo -e "${RED}⚠️  Ollama check failed - agents that use LLM may not work${NC}"
    echo -e "${YELLOW}   Continue anyway? (y/n)${NC}"
    read -t 10 -n 1 answer || answer="n"
    if [ "$answer" != "y" ]; then
        echo -e "${RED}Exiting - please start Ollama first${NC}"
        exit 1
    fi
fi

# When a service's container last started, or nothing when it isn't running. `ps` is asked without --all,
# which also lists the one-off containers `docker compose run` made of a service.
started_at() {
    local container
    container=$(docker compose --profile sandbox ps -q "$1") || container=""
    [ -z "$container" ] || docker inspect --format '{{.State.StartedAt}}' "$container" || true
}

# Prints a service's state and, unless it is healthy, the end of its log: whatever replaces its container
# takes the log with it. Returns 1 unless it is healthy.
#
# Given when the deploy started it, a later start is a crash. It can read as healthy again by now, and its
# reason is in the log above that start.
show_service() {
    local state now crashed=""
    state=$(docker compose --profile sandbox ps --format '{{.State}} {{.Health}}' "$1") || state=""
    now=$(started_at "$1")
    if [ $# -gt 1 ] && [ -n "$now" ] && [ "$now" != "$2" ]; then
        crashed=", and it restarted after this deploy started it"
    fi
    state="${state% }" # a service with no health yet reads as "restarting "
    echo "   $1: ${state:-not running}$crashed"
    [ "$state$crashed" != "running healthy" ] || return 0
    # A password isn't copied into the deploy's log: Redis prints the configuration line it can't read,
    # and an address holds its password before the @.
    if [ -n "$crashed" ]; then
        docker compose --profile sandbox logs --no-color --no-log-prefix --until "$now" "$1" | tail -20
    else
        docker compose --profile sandbox logs --no-color --no-log-prefix --tail 20 "$1"
    fi 2>&1 | sed -e 's/requirepass.*/requirepass (not shown)/' \
        -e "s#[^[:space:]'\"]\{1,\}@#(not shown)@#g" -e 's/^/      /'
    return 1
}

# #3642: the runtime API, the console and the agents all call what step 2 starts. When any of it
# isn't up, or Prefect isn't shown to run the checkout's credential check, the deploy stops there:
# none of them is started or recreated. It prints the reason, each service's state and the last lines
# of one that isn't healthy.
#
# A stopped deploy writes no deploy record (#1720). Nothing has been built from this checkout yet, and
# a record taken now would leave out a service that is down, so it would be wrong once that one is
# back. The latest record stands, and the deploy says whether it still describes what runs.
stop_at_step_2() {
    local service said
    echo ""
    echo -e "${RED}❌ $1${NC}"
    for service in rabbitmq postgres redis prefect-server; do
        show_service "$service" || true
    done
    echo ""
    echo -e "${BLUE}🧾 This deploy writes no record (#1720). A new cycle references the latest one until a deploy completes:${NC}"
    said=$("$REPO_ROOT/scripts/dev/ops/record_deploy.sh" --check 2>&1) || true
    printf '%s\n' "$said" | grep -v '^[[:space:]]*$' | tail -1 | sed 's/^/   /'
    echo ""
    echo -e "${RED}⚠️  Deploy STOPPED at step 2. The runtime API, the console and the agents were not started or recreated.${NC}"
    echo -e "${YELLOW}   One that doesn't hold this deploy's credentials is refused by Redis and Prefect until a deploy completes.${NC}"
    echo -e "${YELLOW}   Fix the reason above, then run it again: ./scripts/dev/ops/${DEPLOY_INVOCATION}${NC}"
    exit 1
}

# Step 2: Ensure Docker Compose infrastructure is running
echo ""
echo -e "${BLUE}📊 Step 2: Ensuring Docker Compose infrastructure is running...${NC}"

# Always start infrastructure services (they're dependencies)
echo "Starting infrastructure services (rabbitmq, postgres, redis, prefect)..."
# #581: `--wait` blocks until every started service reports healthy (compose
# healthchecks on the infra services), so the fixed sleeps and the hand-rolled
# pg_isready / rabbitmq-diagnostics / redis-cli polling below them are gone.
docker compose up -d --wait rabbitmq postgres redis prefect-server \
    || stop_at_step_2 "The infrastructure services didn't all become healthy (see above)"

# #3642: Prefect's check for the deploy's key is mounted as a single file, which compose never
# compares, so a pulled change to it would leave the older check running. Before anything that
# calls Prefect starts, and `--wait` again because a restarted server is not yet answering.
echo "Checking that Prefect runs the checkout's credential check (#3642)..."
python3 "$REPO_ROOT/scripts/dev/ops/mounted_file.py" prefect-server \
    || stop_at_step_2 "Prefect isn't shown to run the checkout's credential check (see above)"
docker compose up -d --wait prefect-server \
    || stop_at_step_2 "Prefect didn't become ready with the checkout's credential check (see above)"

# #2433: the host's exporters, which the host dashboards and the Spark's board-thermal alert read.
# Nothing started them: a `docker compose down` and a deploy left them stopped, and the MacBook
# never ran them. node-exporter reads a Linux host's /proc and /sys, so it runs where the deploy
# runs on Linux (Docker Desktop on macOS refuses its rslave root mount). dcgm-exporter runs where
# the local-spark bootstrap wrote the GPU's CDI spec, which its compose service needs. A failure
# warns rather than failing the deploy: an exporter is monitoring, not the product, and one that
# stops later is Grafana's `host-exporter-down` alert.
if [ "$(uname -s)" = "Linux" ]; then
    echo "Starting the host's exporter (node-exporter)..."
    docker compose up -d --wait node-exporter \
        || echo -e "${YELLOW}⚠️  node-exporter did not start: the host dashboards and the board-thermal alert have no data${NC}"
    if [ -f /etc/cdi/nvidia.yaml ]; then
        echo "Starting the GPU's exporter (dcgm-exporter)..."
        docker compose --profile gpu up -d --wait dcgm-exporter \
            || echo -e "${YELLOW}⚠️  dcgm-exporter did not start: the GPU dashboards have no data${NC}"
    fi
fi

# #372: Keycloak imports a realm only when it does not exist, so a change to the realm
# exports never reaches an environment whose realm is already there. Re-sync the mounted
# exports into existing realms (partialImport, ifResourceExists=SKIP — idempotent,
# non-destructive); a realm that does not exist yet is left to --import-realm.
# #2006: the sync also sets each client's secret from .env (sync_keycloak_realms, secrets.sh).
# #2426: a failed sync fails the deploy, like every other deferred step (#370). It was a yellow
# line the success banner followed, so realms went without the exports' new clients and roles.
if docker compose config --services | grep -q '^squadops-keycloak$'; then
    if ! sync_keycloak_realms; then
        REALM_SYNC_FAILED=1
        echo -e "${RED}❌ Keycloak realm sync failed — existing realms may lack new clients/roles (#372) or the deploy's client secrets (#2006)${NC}"
    fi
fi

# Back up the database before anything else touches it (#1181). Cheap insurance at the
# moment the risk is highest: this script rebuilds images and restarts services, and
# migrations are applied at runtime-api startup. Non-fatal — a backup problem must not
# block a deploy, but it must be loud.
if [ -x "$REPO_ROOT/scripts/dev/ops/backup_db.sh" ]; then
    echo "Backing up the database before deploying..."
    bash "$REPO_ROOT/scripts/dev/ops/backup_db.sh" || echo -e "${YELLOW}⚠️  Backup failed — deploying anyway, but you have no fresh restore point${NC}"
fi

# #1180: the integration-test role and database, and the grant that keeps the test role
# out of the deployment database. The compose init script only runs on a fresh volume, so
# an existing deployment gets it here — idempotent, the #372 realm-sync shape, and the
# same script bootstrap runs (#371: single-sourced so the two paths cannot drift). It also
# adds POSTGRES_TEST_PASSWORD to a .env that predates it. Non-fatal but loud.
echo "Provisioning the integration-test database role (#1180)..."
bash "$REPO_ROOT/scripts/dev/ops/ensure_test_database.sh" \
    || echo -e "${YELLOW}⚠️  Test-database provisioning failed — 'squadops doctor <profile> --check database' will say what is missing (#1180)${NC}"

# Conditionally start runtime-api and console if they're being rebuilt. They run the image they had, so
# one that isn't healthy here is only said: the rebuild may be its fix, and step 6 decides (#3653).
if [ "$REBUILD_RUNTIME_API" = true ] || [ "$REBUILD_ALL" = true ]; then
    echo "Starting runtime-api..."
    docker compose up -d --wait runtime-api \
        || echo -e "${YELLOW}⚠️  runtime-api isn't healthy before its rebuild (see above)${NC}"
fi

if [ "$REBUILD_CONSOLE" = true ] || [ "$REBUILD_ALL" = true ]; then
    echo "Starting console..."
    docker compose up -d --wait squadops-console \
        || echo -e "${YELLOW}⚠️  The console, or the runtime API it needs, isn't healthy before its rebuild (see above)${NC}"
fi

echo ""
echo -e "${BLUE}🔍 Infrastructure is healthy (compose --wait, #581):${NC}"
docker compose ps rabbitmq postgres redis prefect-server --format '  {{.Name}}\t{{.Status}}'

# Step 3: Rebuild services that changed
echo ""
echo -e "${BLUE}🔨 Step 3: Rebuilding containers with updated code...${NC}"

# Track build/restart failures for non-blocking services so the completion
# banner and exit code stay honest (#370).
RUNTIME_API_FAILED=0
CONSOLE_FAILED=0
SANDBOX_FAILED=0
AGENTS_RESTART_FAILED=0
FAILED_AGENTS=""

# #3653: every service this deploy starts on its new image, as service=<when it started>. Step 6 reads each
# once more, and the deploy fails when one has crashed since or isn't healthy.
STARTED=""

# Starts a rebuilt service on its new image and waits for its health check. With --no-deps it answers for
# itself: the wait covers what a service needs too, so an unhealthy runtime API also failed the console.
start_rebuilt() {
    if docker compose up -d --wait --no-deps "$1"; then
        echo -e "${GREEN}✅ $1 rebuilt and healthy${NC}"
    else
        echo -e "${RED}  ⚠️  $1 didn't become healthy on its new image${NC}"
    fi
    STARTED="$STARTED $1=$(started_at "$1")"
}

# Rebuild Runtime API if requested
if [ "$REBUILD_RUNTIME_API" = true ] || [ "$REBUILD_ALL" = true ]; then
    echo -e "${YELLOW}📦 Rebuilding runtime-api...${NC}"
    if [ "${FORCE_REBUILD:-0}" = "1" ]; then
        BUILD_OK=true; docker compose build --no-cache runtime-api || BUILD_OK=false
    else
        BUILD_OK=true; docker compose build runtime-api || BUILD_OK=false
    fi
    if [ "$BUILD_OK" = true ]; then
        start_rebuilt runtime-api
    else
        RUNTIME_API_FAILED=1
        echo -e "${RED}  ⚠️  runtime-api build failed — skipping restart${NC}"
    fi
fi

# Rebuild Console if requested
if [ "$REBUILD_CONSOLE" = true ] || [ "$REBUILD_ALL" = true ]; then
    echo -e "${YELLOW}📦 Rebuilding console...${NC}"

    # Generate .env.console from console/continuum.lock (required for Docker build args)
    echo -e "${BLUE}   Generating .env.console from console/continuum.lock...${NC}"
    if ! "$REPO_ROOT/scripts/dev/gen_console_env.sh"; then
        CONSOLE_FAILED=1
        echo -e "${RED}  ⚠️  gen_console_env.sh failed — skipping console build${NC}"
    fi

    # Export .env.console vars so docker compose can interpolate build args
    if [ "$CONSOLE_FAILED" != "1" ] && [ -f "$REPO_ROOT/.env.console" ]; then
        set -a
        source "$REPO_ROOT/.env.console"
        set +a
        echo -e "${BLUE}   CONTINUUM_REF=${CONTINUUM_REF}${NC}"
    fi

    if [ "$CONSOLE_FAILED" != "1" ]; then
        # The image's revision label (#3532). Compose passes the others theirs from the file.
        if [ "${FORCE_REBUILD:-0}" = "1" ]; then
            BUILD_OK=true
            docker compose build --no-cache --build-arg "SOURCE_HASH=$SOURCE_HASH" squadops-console || BUILD_OK=false
        else
            BUILD_OK=true
            docker compose build --build-arg "SOURCE_HASH=$SOURCE_HASH" squadops-console || BUILD_OK=false
        fi
        if [ "$BUILD_OK" = true ]; then
            start_rebuilt squadops-console
        else
            CONSOLE_FAILED=1
            echo -e "${RED}  ⚠️  Console build failed — skipping restart, continuing with agents${NC}"
        fi
    fi
fi

# Function to get agent role from agent ID
get_agent_role() {
    local agent_id=$1
    # Map agent IDs to roles (from instances.yaml or docker compose)
    case "$agent_id" in
        max) echo "lead" ;;
        neo) echo "dev" ;;
        nat) echo "strat" ;;
        eve) echo "qa" ;;
        bob) echo "builder" ;;
        data) echo "data" ;;
        quark) echo "finance" ;;
        joi) echo "comms" ;;
        og) echo "creative" ;;
        hal) echo "audit" ;;
        han) echo "generalist" ;;
        *) echo "unknown" ;;
    esac
}

# Rebuild Agents if requested
if [ "$REBUILD_AGENTS" = true ] || [ "$REBUILD_ALL" = true ]; then
    # Determine which agents to build
    if [ ${#AGENT_LIST[@]} -eq 0 ]; then
        # No agents specified: every service the compose file builds from the agent image. The
        # literal list this replaced named seven agents and left han (the Solo arm, 1.8.1) on
        # whatever image it last had after every `all` — found by the 1.9 deploy's record (#1720).
        AGENTS=$(docker compose config --format json | python3 -c 'import json, sys
services = json.load(sys.stdin)["services"]
print(" ".join(sorted(n for n, v in services.items() if (v.get("build") or {}).get("dockerfile") == "agents/Dockerfile")))')
        if [ -z "$AGENTS" ]; then
            echo -e "${RED}❌ No agent services found in the compose file${NC}"
            AGENTS_RESTART_FAILED=1
        fi
        echo -e "${BLUE}   No agents specified, using every agent service in the compose file: ${AGENTS}${NC}"
    else
        # Use specified agents, validate they exist in docker compose
        AGENTS=""
        AVAILABLE_SERVICES=$(docker compose config --services)
        for agent in "${AGENT_LIST[@]}"; do
            if echo "$AVAILABLE_SERVICES" | grep -q "^${agent}$"; then
                AGENTS="${AGENTS} ${agent}"
            else
                echo -e "${YELLOW}  ⚠️  Agent '${agent}' not found in docker compose, skipping${NC}"
            fi
        done
        AGENTS=$(echo $AGENTS | xargs)  # Trim whitespace
        if [ -z "$AGENTS" ]; then
            echo -e "${RED}  ❌ No valid agents specified${NC}"
            exit 1
        fi
        echo -e "${BLUE}   Building specified agents: ${AGENTS}${NC}"
    fi

    echo -e "${YELLOW}📦 Rebuilding agent containers...${NC}"
    echo -e "${BLUE}   Using Docker layer cache for faster rebuilds (use FORCE_REBUILD=1 for --no-cache)${NC}"
    
    # Auto-activate virtual environment if it exists and not already activated
    if [ -d "$REPO_ROOT/.venv" ] && [ -z "$VIRTUAL_ENV" ]; then
        echo -e "${BLUE}   Activating virtual environment...${NC}"
        source "$REPO_ROOT/.venv/bin/activate"
    fi
    
    # Validate agent packages
    echo -e "${BLUE}   Validating agent packages...${NC}"
    for agent in $AGENTS; do
        if docker compose config --services | grep -q "^${agent}$"; then
            role=$(get_agent_role "$agent")
            if [ "$role" != "unknown" ]; then
                echo -e "  📦 Validating ${agent} (role: ${role})..."
                if ! python3 "$REPO_ROOT/scripts/dev/build_agent.py" "$role"; then
                    echo -e "${RED}  ❌ Validation failed for ${agent}${NC}"
                    exit 1
                fi
            fi
        fi
    done

    # Build Docker images
    TOTAL_AGENTS=$(echo $AGENTS | wc -w | xargs)
    CURRENT_AGENT=0

    for agent in $AGENTS; do
        CURRENT_AGENT=$((CURRENT_AGENT + 1))
        if docker compose config --services | grep -q "^${agent}$"; then
            echo -e "  🔨 Rebuilding ${agent} [${CURRENT_AGENT}/${TOTAL_AGENTS}]..."
            if [ "${FORCE_REBUILD:-0}" = "1" ]; then
                docker compose build --no-cache $agent || {
                    echo -e "${RED}  ⚠️  Build failed for ${agent}${NC}"
                    exit 1
                }
            else
                docker compose build $agent || {
                    echo -e "${RED}  ⚠️  Build failed for ${agent}${NC}"
                    exit 1
                }
            fi
            echo -e "     ${GREEN}✅ ${agent} built successfully${NC}"
        fi
    done

    # Step 4 (#327, #1691): sync the governed prompt assets to LangFuse BEFORE the agents
    # restart. Agents resolve prompts from the registry when
    # SQUADOPS__PROMPTS__ASSET_SOURCE_PROVIDER=langfuse, and since #352 an agent refuses to boot
    # against a registry missing an asset its image ships. The sync used to run after the
    # restart, so a release that added an asset restart-looped every agent until it landed —
    # and a skipped or failed sync left them looping, reported healthy. Deploy = sync, first.
    PROMPT_SYNC_FAILED=0
    if grep -q "^SQUADOPS__PROMPTS__ASSET_SOURCE_PROVIDER=langfuse" .env 2>/dev/null; then
        echo ""
        echo -e "${BLUE}📤 Step 4: Syncing prompt assets to LangFuse before the agents restart (#327, #1691)...${NC}"
        LF_PUBLIC=$(grep "^SQUADOPS__LANGFUSE__PUBLIC_KEY=" .env | cut -d= -f2-)
        LF_SECRET=$(grep "^SQUADOPS__LANGFUSE__SECRET_KEY=" .env | cut -d= -f2-)
        # .env's SQUADOPS__LANGFUSE__HOST is the container-side address
        # (host.docker.internal) and doesn't resolve from the host shell.
        # The host-side address+port are derived from the compose port
        # binding — the single source of truth this script already depends
        # on — so a port/interface change in docker-compose.yml can't
        # silently strand the sync. Parsing rules (wildcard→loopback,
        # multi-line IPv4+IPv6 output, pinned interfaces) live in the
        # unit-tested helper.
        source "$REPO_ROOT/scripts/dev/ops/derive_binding.sh"
        PROMPT_SYNC_PY="$REPO_ROOT/.venv/bin/python3"
        [ -x "$PROMPT_SYNC_PY" ] || PROMPT_SYNC_PY=python3
        LF_HOSTPORT=""
        # In the checkout, not /tmp, where another account can take the name first (#3770).
        PROMPT_SYNC_LOG="$REPO_ROOT/prompt_sync.log"
        if docker compose up -d --wait langfuse > "$PROMPT_SYNC_LOG" 2>&1; then
            LF_HOSTPORT=$(derive_binding "$(docker compose port langfuse 3000 2>/dev/null)") || LF_HOSTPORT=""
        fi
        LF_ADDR="${LF_HOSTPORT% *}"
        LF_PORT="${LF_HOSTPORT#* }"
        # Agents request assets with the "production" label (adapter default) —
        # the upload label must match or resolution misses.
        if [ -z "$LF_HOSTPORT" ]; then
            echo -e "${RED}  ❌ Prompt sync SKIPPED — LangFuse is not up or has no derivable port binding (see ${PROMPT_SYNC_LOG})${NC}"
            PROMPT_SYNC_FAILED=1
        # The keys travel in the uploader's environment, where `ps` doesn't show them (#3770).
        elif SQUADOPS_MAINTAINER=1 LANGFUSE_PUBLIC_KEY="$LF_PUBLIC" LANGFUSE_SECRET_KEY="$LF_SECRET" \
            "$PROMPT_SYNC_PY" scripts/maintainer/upload_prompts_to_langfuse.py \
            --environment production \
            --host "http://${LF_ADDR}:${LF_PORT}" \
            > "$PROMPT_SYNC_LOG" 2>&1; then
            echo -e "     ${GREEN}✅ Prompt assets synced${NC} ($(grep -c '^  OK' "$PROMPT_SYNC_LOG") assets)"
        else
            echo -e "${RED}  ❌ Prompt sync FAILED (see ${PROMPT_SYNC_LOG})${NC}"
            PROMPT_SYNC_FAILED=1
        fi
    fi

    # Step 5: Restart the agents — only against a synced registry. Each `--wait` returns on the
    # agent's own readiness mark (squadops.agents.readiness, #1691), not on a module import.
    echo ""
    if [ "$PROMPT_SYNC_FAILED" = "1" ]; then
        echo -e "${RED}⏭  Step 5: Agents NOT restarted — they would refuse to boot against an unsynced registry (#352) and restart-loop; they keep their previous image${NC}"
    else
        echo -e "${BLUE}🔄 Step 5: Restarting agent containers...${NC}"
        for agent in $AGENTS; do
            if docker compose config --services | grep -q "^${agent}$"; then
                echo -e "  🔄 Restarting ${agent}..."
                if ! docker compose up -d --wait $agent; then
                    echo -e "${RED}  ⚠️  Restart failed for ${agent}${NC}"
                    AGENTS_RESTART_FAILED=1
                    FAILED_AGENTS="${FAILED_AGENTS} ${agent}"
                fi
                STARTED="$STARTED $agent=$(started_at "$agent")"
            fi
        done
        if [ "$AGENTS_RESTART_FAILED" = "0" ]; then
            echo -e "  ${GREEN}✅ Agents ready (compose --wait on each agent's readiness mark, #581, #1691)${NC}"
        fi
    fi
fi

# Step 5b: the sandbox service (#2193). It is opt-in (`profiles: ["sandbox"]`), so no plain
# compose call touches it: `sandbox` rebuilds and starts it, and `all` rebuilds it when this deploy
# runs it. It runs before the record, which reads every running service: a sandbox rebuilt after
# the record left the record naming the previous image, and every cycle on the deploy with it.
if [ "$REBUILD_SANDBOX" = auto ]; then
    if [ -n "$(docker compose --profile sandbox ps -q --status running sandbox-service 2>/dev/null)" ]; then
        REBUILD_SANDBOX=true
    else
        echo -e "${BLUE}ℹ️  sandbox-service does not run on this deploy; \`sandbox\` starts it${NC}"
    fi
fi
if [ "$REBUILD_SANDBOX" = true ]; then
    echo -e "${YELLOW}📦 Rebuilding sandbox-service...${NC}"
    if [ "${FORCE_REBUILD:-0}" = "1" ]; then
        BUILD_OK=true; docker compose --profile sandbox build --no-cache sandbox-service || BUILD_OK=false
    else
        BUILD_OK=true; docker compose --profile sandbox build sandbox-service || BUILD_OK=false
    fi
    if [ "$BUILD_OK" = true ] && docker compose --profile sandbox up -d --wait sandbox-service; then
        echo -e "${GREEN}✅ sandbox-service rebuilt and restarted${NC}"
    else
        SANDBOX_FAILED=1
        echo -e "${RED}  ⚠️  sandbox-service build or restart failed${NC}"
    fi
    STARTED="$STARTED sandbox-service=$(started_at sandbox-service)"
    # #2580: the evaluator image the sandbox's scenario runner launches (SIP-0113 A2). It was built
    # only by hand, so a deploy could run the sandbox with no evaluator and loaded check 2416 red.
    # - Built when its pinned tag is absent, never rebuilt under it, FORCE_REBUILD included: the tag
    #   is each quality reading's evaluator version, and its base and Chromium aren't pinned by
    #   digest, so a rebuild under one tag could change what Lighthouse measures with nothing said
    #   (#2581's second read). A new evaluator is a new tag.
    # - A failed build fails the deploy without holding the sandbox, which runs without it and says
    #   so (not measured: evaluator_absent).
    "$REPO_ROOT/scripts/dev/build_evaluator_image.sh" --if-absent || EVALUATOR_FAILED=1
    # #2582: the sandbox environment image (SIP-0102), which cycle-create preflight requires on the
    # sandbox host, so a fresh box created no cycle until someone built it by hand. Built when its
    # pinned tag is absent and never rebuilt under it, as the evaluator is. A failed build fails the
    # deploy, since preflight then refuses every cycle.
    "$REPO_ROOT/scripts/dev/build_sandbox_env_image.sh" --if-absent || SANDBOX_ENV_FAILED=1
fi

# #2960: Caddy mounts console/Caddyfile as a single file, so a pulled change never reached it and a
# reload re-read the old file. Every deploy, whatever it rebuilt, compares the file Caddy reads with
# the checkout's and restarts Caddy when they differ.
echo ""
echo -e "${BLUE}🔀 Caddy's Caddyfile (#2960)...${NC}"
if python3 "$REPO_ROOT/scripts/dev/ops/mounted_file.py" caddy; then
    CADDY_FAILED=0
else
    CADDY_FAILED=1
    echo -e "${RED}❌ Caddy doesn't run the checkout's Caddyfile (see above)${NC}"
fi

# Step 6: Verify deployment
echo ""
echo -e "${BLUE}✅ Step 6: Verifying deployment...${NC}"
docker compose ps

# #3653: a service can pass its first health check and crash after it, so what this deploy started is
# read once more here. This reading decides whether the deploy says it is complete.
echo ""
echo -e "${BLUE}🔍 What this deploy started:${NC}"
NOT_HEALTHY=""
for started in $STARTED; do
    show_service "${started%%=*}" "${started#*=}" || NOT_HEALTHY="$NOT_HEALTHY ${started%%=*}"
done

# #1720: record what this deploy put in service — every service's image and revision label, and
# the models' digests — so each cycle created from now on references it. Last, so it describes
# the images the steps above left running, including a partial deploy's.
echo ""
echo -e "${BLUE}🧾 Recording the deploy (#1720)...${NC}"
if "$REPO_ROOT/scripts/dev/ops/record_deploy.sh" "$DEPLOY_INVOCATION"; then
    DEPLOY_RECORD_FAILED=0
else
    DEPLOY_RECORD_FAILED=1
fi

echo ""
# Honest completion banner + exit code (#370): a swallowed agent restart
# failure used to print the success banner and exit 0, leaving stale agents.
DEPLOY_FAILED=0
[ -n "$NOT_HEALTHY" ] && DEPLOY_FAILED=1
[ "${RUNTIME_API_FAILED:-0}" = "1" ] && DEPLOY_FAILED=1
[ "${CONSOLE_FAILED:-0}" = "1" ] && DEPLOY_FAILED=1
[ "${SANDBOX_FAILED:-0}" = "1" ] && DEPLOY_FAILED=1
[ "${EVALUATOR_FAILED:-0}" = "1" ] && DEPLOY_FAILED=1
[ "${SANDBOX_ENV_FAILED:-0}" = "1" ] && DEPLOY_FAILED=1
[ "${AGENTS_RESTART_FAILED:-0}" = "1" ] && DEPLOY_FAILED=1
[ "${PROMPT_SYNC_FAILED:-0}" = "1" ] && DEPLOY_FAILED=1
[ "${REALM_SYNC_FAILED:-0}" = "1" ] && DEPLOY_FAILED=1
[ "${DEPLOY_RECORD_FAILED:-0}" = "1" ] && DEPLOY_FAILED=1
[ "${CADDY_FAILED:-0}" = "1" ] && DEPLOY_FAILED=1
if [ "$DEPLOY_FAILED" = "1" ]; then
    echo -e "${RED}⚠️  Rebuild and deploy completed WITH FAILURES (details below).${NC}"
else
    echo -e "${GREEN}🎉 Rebuild and deploy complete!${NC}"
fi
echo ""
echo -e "${BLUE}Next steps:${NC}"
if [ "$REBUILD_AGENTS" = true ] || [ "$REBUILD_ALL" = true ]; then
    echo -e "  1. Verify agent logs: ${YELLOW}docker compose logs --tail=50 max neo${NC}"
fi
if [ "$REBUILD_RUNTIME_API" = true ] || [ "$REBUILD_ALL" = true ]; then
    echo -e "  2. Check Runtime API health: ${YELLOW}curl http://localhost:8001/health${NC}"
    echo -e "  3. Check infra probes: ${YELLOW}curl http://localhost:8001/health/infra${NC}"
fi
if [ "$REBUILD_CONSOLE" = true ] || [ "$REBUILD_ALL" = true ]; then
    echo -e "  4. Open Console: ${YELLOW}http://localhost:4040${NC}"
fi
if [ "$REBUILD_AGENTS" = true ] || [ "$REBUILD_ALL" = true ]; then
    echo -e "  5. Run smoke tests: ${YELLOW}python3 -m pytest tests/smoke/ -v${NC}"
fi

# Report any failures that were deferred so the run could continue. DEPLOY_FAILED
# (computed with the banner above) drives the non-zero exit so callers and CI can
# trust the result instead of a blanket exit 0 (#370).
if [ -n "$NOT_HEALTHY" ]; then
    echo ""
    echo -e "${RED}❌ Crashed or unhealthy by the end of this deploy (#3653):${NOT_HEALTHY}${NC}"
    echo -e "${RED}   Step 6 above shows each one's state and the end of its log.${NC}"
fi
if [ "${RUNTIME_API_FAILED:-0}" = "1" ]; then
    echo ""
    echo -e "${RED}❌ runtime-api build failed. Fix the error and rebuild:${NC}"
    echo -e "${YELLOW}   ./scripts/dev/ops/rebuild_and_deploy.sh runtime-api${NC}"
fi
if [ "${CONSOLE_FAILED:-0}" = "1" ]; then
    echo ""
    echo -e "${RED}❌ Console build failed. Fix the Svelte error and rebuild:${NC}"
    echo -e "${YELLOW}   ./scripts/dev/ops/rebuild_and_deploy.sh console${NC}"
fi
if [ "${SANDBOX_FAILED:-0}" = "1" ]; then
    echo ""
    echo -e "${RED}❌ sandbox-service build or restart failed (#2193). Fix it and rebuild:${NC}"
    echo -e "${YELLOW}   ./scripts/dev/ops/rebuild_and_deploy.sh sandbox${NC}"
fi
if [ "${EVALUATOR_FAILED:-0}" = "1" ]; then
    echo ""
    echo -e "${RED}❌ the evaluator image didn't build (#2580); the sandbox runs without it, and every quality reading is not measured (evaluator_absent). Build it:${NC}"
    echo -e "${YELLOW}   ./scripts/dev/build_evaluator_image.sh${NC}"
fi
if [ "${SANDBOX_ENV_FAILED:-0}" = "1" ]; then
    echo ""
    echo -e "${RED}❌ the sandbox environment image didn't build (#2582); cycle-create preflight refuses every cycle without it. Build it:${NC}"
    echo -e "${YELLOW}   ./scripts/dev/build_sandbox_env_image.sh${NC}"
fi
if [ "${PROMPT_SYNC_FAILED:-0}" = "1" ]; then
    echo ""
    echo -e "${RED}❌ Prompt sync to LangFuse failed, so the agents were not restarted (#1691).${NC}"
    echo -e "${RED}   They keep running their previous image. Bring LangFuse up, then rebuild:${NC}"
    echo -e "${YELLOW}   ./scripts/dev/ops/rebuild_and_deploy.sh agents${NC}"
fi
if [ "${AGENTS_RESTART_FAILED:-0}" = "1" ]; then
    echo ""
    echo -e "${RED}❌ Agent restart failed for:${FAILED_AGENTS}${NC}"
    echo -e "${RED}   They didn't become ready on their new image.${NC}"
    echo -e "${YELLOW}   Retry: ./scripts/dev/ops/rebuild_and_deploy.sh agents${FAILED_AGENTS}${NC}"
fi
if [ "${REALM_SYNC_FAILED:-0}" = "1" ]; then
    echo ""
    echo -e "${RED}❌ The Keycloak realm sync failed (#2426): the realms may lack the exports' new clients${NC}"
    echo -e "${RED}   and roles, or the deploy's client secrets. Its reason is above. Once Keycloak answers:${NC}"
    echo -e "${YELLOW}   python3 scripts/dev/ops/keycloak_realm_sync.py --password-file secrets/keycloak_admin_password.txt infra/auth/squadops-realm*.json${NC}"
fi
if [ "${DEPLOY_RECORD_FAILED:-0}" = "1" ]; then
    echo ""
    echo -e "${RED}❌ The deploy was not recorded (#1720): cycles created now reference the previous${NC}"
    echo -e "${RED}   deploy record, which does not describe what is running. Record it once fixed:${NC}"
    echo -e "${YELLOW}   ./scripts/dev/ops/record_deploy.sh${NC}"
fi
if [ "$DEPLOY_FAILED" = "1" ]; then
    exit 1
fi
