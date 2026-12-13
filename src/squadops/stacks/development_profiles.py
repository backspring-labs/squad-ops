"""Development profile registry (SIP-0072).

Typed development profiles that control handler behavior: prompt
supplements, file structure guidance, source filtering, and test framework
selection.  V1 capabilities are code-defined frozen dataclass instances.

Mirrors the BuildProfile registry pattern in build_profiles.py.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from squadops.stacks.npm_resolution import NPMRC
from squadops.stacks.requirements import (
    ContractNeed,
    PlatformTarget,
    ResponsibilityRequirement,
    SkillsetRequirement,
)
from squadops.stacks.scaffold import development_profile_for, resolve_development_profile
from squadops.stacks.stack_nextjs_ts import VITEST_SUITE_GLOBS

# ---------------------------------------------------------------------------
# Test framework constants (D5)
# ---------------------------------------------------------------------------

TEST_FRAMEWORK_PYTEST = "pytest"
TEST_FRAMEWORK_VITEST = "vitest"
TEST_FRAMEWORK_BOTH = "both"
#: The suite isn't run in the qa image at all: only the product's own runner, in the sandbox after
#: its configured setup, can read it (SIP-0112 H.26). A profile with this value is for a product.
TEST_FRAMEWORK_PRODUCT_RUNNER = "product_runner"


#: vitest's default ``include`` — what a vitest harness collects when its config names no
#: ``include`` of its own (vitest 1.x: ``**/*.{test,spec}.?(c|m)[jt]s?(x)``), in the basename
#: form ``matches_test_file_patterns`` reads. The React scaffold's config names none (#1534).
VITEST_DEFAULT_TEST_FILE_PATTERNS: tuple[str, ...] = tuple(
    f"*.{kind}.{ext}" for kind in ("test", "spec") for ext in ("js", "jsx", "ts", "tsx")
)


def test_file_patterns_from_glob(glob: str) -> tuple[str, ...]:
    """A runner's ``**`` include glob, in the path form ``matches_test_file_patterns`` reads.

    ``fnmatch``'s ``*`` already crosses directories, so an interior ``/**/`` is one ``/`` and a
    leading ``**/`` is either nothing (a top-level directory) or ``*/`` (a nested one):
    ``**/__tests__/**/*.test.ts`` → ``__tests__/*.test.ts`` and ``*/__tests__/*.test.ts``.
    Derived rather than restated beside the glob, because a restated collection rule is how
    #1534 happened.
    """
    body = glob.replace("/**/", "/")
    if body.startswith("**/"):
        body = body[len("**/") :]
        return (body, f"*/{body}")
    return (body,)


# ---------------------------------------------------------------------------
# DevelopmentProfile dataclass (D1)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class DevelopmentProfile:
    """Typed development profile definition (SIP-0072 §5.1).

    Handlers must not mutate capability fields; treat get_development_profile() return
    as read-only.
    """

    name: str
    system_prompt_supplement: str
    file_structure_guidance: str
    example_structure: str
    test_framework: str
    test_prompt_supplement: str
    source_filter: tuple[str, ...]
    #: What LOOKS like a test file on this stack — the vocabulary the exclusions read: the qa
    #: source set leaves these out, and a foreign-role repair may not land one (#1014), where
    #: over-matching is the safe direction.
    test_file_patterns: tuple[str, ...]
    #: What this stack's test runner COLLECTS — what plan validation and patch acceptance read
    #: (#1534). Distinct from ``test_file_patterns`` because the two answers differ where a
    #: scaffold narrows the runner: Next.js's vitest config collects ``.test.ts`` and ``.test.tsx``
    #: only under ``__tests__/``, while a dev repair's ``extra.test.ts`` or a ``.spec.ts`` suite
    #: still looks like a test file. Required on every profile, so no stack inherits another's answer.
    collected_test_patterns: tuple[str, ...]
    max_completion_tokens: int = 4000
    test_timeout_seconds: int = 60
    # Config/entry files (by basename) needed to *build/test* the deliverable but
    # excluded by ``source_filter`` (e.g. package.json, vite.config.js, index.html).
    # Materialized into the QA build/test workspace so the frontend build check
    # (#290) and vitest actually run instead of skipping on "no package.json" (#296).
    build_support_files: tuple[str, ...] = ()
    #: The managed asset carrying this stack's fill-only instruction — which files hold
    #: the slots, and what the scaffold-owned seams mean. Per stack because the answer
    #: IS the stack: one asset served both, so a `nextjs_ts` author was told to fill
    #: `backend/routes.py` and `frontend/src/views/*.jsx` and that `apiFetch` "prefixes
    #: `/api`" — none of which exist here. It wrote `api('/runs')` against a helper that
    #: prefixes nothing, and every UI call 404'd in a deliverable that passed every gate
    #: (SIP-0104 window roll 1, cyc_04d36309d793, measured 2026-08-15).
    #:
    #: Empty means NO fill-only appendix rather than another stack's — wrong guidance is
    #: worse than none (#818's asymmetric-default rule; this defect is the proof).
    fill_only_template: str = ""
    #: The managed asset carrying this stack's conventions for a product made from its
    #: blueprint (SIP-0112 H.13): what its languages, frameworks and tests expect of a change,
    #: and never where a file or a test goes. A product made from a blueprint is its owner's
    #: tree from its first commit, so its layout is its own, and its runners say where a test is
    #: found (H.11). The prose above is another audience's: it describes the skeleton a sample
    #: application fills ("Place tests in backend/tests/"), where a product's tests can be
    #: anywhere (``z_shelfnote`` keeps its backend tests in ``tests/``).
    #:
    #: Empty means a product's cycle is never pinned to this profile from its blueprint, and a
    #: source-backed run under it is shown the prose above, as before.
    product_conventions_template: str = ""
    #: The platform and variant this profile's work targets (SIP-0116 §5.1). ``None`` for a
    #: profile whose work requires nothing of the squad beyond the base set.
    platform: PlatformTarget | None = None
    #: For each responsibility, the skillsets the work requires (SIP-0116 §5.1). Empty means
    #: nothing beyond the base set. Selecting a profile equips no one: these are compared with
    #: what the selected squad's agents carry, and nothing here reaches an agent.
    requires: tuple[ResponsibilityRequirement, ...] = ()

    @property
    def runs_pytest(self) -> bool:
        """Whether this stack's suite, or its backend's, is pytest's (#3147): what a scaffold's
        pytest harness block, a root ``conftest.py`` and its ``client`` fixture, is true of."""
        return self.test_framework in (TEST_FRAMEWORK_PYTEST, TEST_FRAMEWORK_BOTH)


#: What a product's source and tests look like when no blueprint says (SIP-0112 H.26). The product's
#: runners decide what is collected. These are the vocabulary a profile must still state.
_NODE_SOURCE_EXTENSIONS = (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx")
_ANY_SOURCE_EXTENSIONS = (
    *_NODE_SOURCE_EXTENSIONS,
    ".py",
    ".go",
    ".rs",
    ".java",
    ".rb",
    ".luau",
    ".lua",
)
_NODE_TEST_PATTERNS = tuple(
    f"*.{kind}.{ext}"
    for kind in ("test", "spec")
    for ext in ("js", "jsx", "mjs", "cjs", "ts", "tsx")
)
_PYTHON_TEST_PATTERNS = ("test_*.py", "*_test.py")

# ---------------------------------------------------------------------------
# What each stack's suite author is shown of its runner (#3147)
# ---------------------------------------------------------------------------
# The shared ``qa.test`` fragment states the rules that hold on every stack; a stack's idioms,
# discovery and examples are its own, here. Single-sourced, since several stacks share a runner.

#: pytest's discovery, where a stack's suite (or its backend's) is pytest.
_PYTEST_DISCOVERY = (
    "pytest collects only files named `test_*.py` (e.g. `tests/test_api.py`), and the suite is "
    "run with `pytest .` from the workspace root: a file named any other way, or written in "
    "another language, is invisible to it, and the run collects zero tests."
)

#: A criterion's test checks the collection is there before it loops over it (#2933), in pytest.
_NON_EMPTY_BEFORE_LOOP_PYTEST = (
    "A criterion's test asserts the collection holds what the case needs before it loops over "
    "it, reading the fixture the suite provides:\n"
    "```python\n"
    'orders = handle(load_fixture("orders.json"))["orders"]\n'
    'assert orders, "the fixture yields orders"  # a loop over none asserts nothing\n'
    'assert all(order["status"] == "held" for order in orders)\n'
    "```"
)

#: The same, in vitest's terms.
_NON_EMPTY_BEFORE_LOOP_VITEST = (
    "A criterion's test asserts the collection holds what the case needs before it loops over "
    "it, reading the fixture the suite provides:\n"
    "```javascript\n"
    "const { orders } = handle(readFixture('orders.json'))\n"
    "expect(orders.length).toBeGreaterThan(0)  // a loop over none asserts nothing\n"
    "for (const order of orders) expect(order.status).toBe('held')\n"
    "```"
)

#: The React (Vite) frontend's tests in the full-stack scaffold, which seeds their harness.
_SCAFFOLDED_REACT_FRONTEND_TESTS = (
    "Frontend tests, when `frontend/package.json` declares a `test` script, are `*.test.jsx` "
    "files under `frontend/src/__tests__/`, run with `vitest run` in jsdom. The workspace seeds "
    "a frozen harness proof (`harness.test.jsx`) and setup file (`src/test-setup.js`, which "
    "registers the jest-dom matchers): follow the harness, rendering components inside a "
    "`MemoryRouter`, and write NEW test files beside it, never editing those two. jsdom has no "
    "server, so mock the workspace's `apiFetch` (from `frontend/src/api.js`) rather than calling "
    "`fetch`. A view that reads a route parameter (`useParams`) is rendered at a URL that carries "
    "it, through a route that declares it; rendered bare, the parameter is `undefined` and the "
    "view fetches `/runs/undefined`:\n"
    "```jsx\n"
    "render(\n"
    "  <MemoryRouter initialEntries={['/runs/r1']}>\n"
    "    <Routes>\n"
    '      <Route path="/runs/:run_id" element={<RunDetail />} />\n'
    "    </Routes>\n"
    "  </MemoryRouter>,\n"
    ")\n"
    "```"
)


# ---------------------------------------------------------------------------
# V1 capability registry
# ---------------------------------------------------------------------------

DEVELOPMENT_PROFILES: dict[str, DevelopmentProfile] = {
    # ── python_cli ────────────────────────────────────────────────────────
    # Reproduces current hardcoded behavior exactly (D2).
    "python_cli": DevelopmentProfile(
        name="python_cli",
        system_prompt_supplement=(
            "You are generating source code as a Python package. "
            "Emit each file as a fenced code block: ```<lang>:<path>\n"
            "Use relative imports within the package (from .module import X). "
            "Paths must be clean relative paths with no colons or spaces."
        ),
        file_structure_guidance=(
            "\n\nGenerate complete, runnable source files as a Python package. "
            "Use tagged fenced code blocks with the language and path "
            "separated by a colon, for example:\n"
            "```python:my_project/main.py\n<content>\n```\n\n"
            "IMPORTANT rules for file paths and imports:\n"
            "- Use the project name as the top-level package directory "
            "(e.g., play_game/main.py, play_game/board.py).\n"
            "- Always include a __init__.py for the package.\n"
            "- Use RELATIVE imports within the package "
            "(e.g., `from .board import Board`, NOT `from board import Board`).\n"
            "- File paths must use forward slashes, no colons, no spaces.\n"
            "- Include a requirements.txt at the project root if external "
            "dependencies are needed.\n"
            "- The main entry point should be runnable via "
            "`python -m <package_name>` (use __main__.py) or as a script.\n\n"
            "Example of a correctly structured package:\n"
            "```python:my_app/__init__.py\n```\n"
            "```python:my_app/__main__.py\n"
            "from .main import main\n"
            "if __name__ == '__main__':\n"
            "    main()\n```\n"
            "```python:my_app/main.py\n"
            "import random\n"
            "from .board import Board\n```\n\n"
            "Before emitting each file, verify:\n"
            "- All stdlib and third-party imports are present (import random, etc.)\n"
            "- All intra-package imports use relative form (from .module import X)\n"
            "- __main__.py uses relative imports, not absolute"
        ),
        example_structure=(
            "<package_name>/\n"
            "  __init__.py\n"
            "  __main__.py\n"
            "  main.py\n"
            "  <module>.py\n"
            "requirements.txt"
        ),
        test_framework=TEST_FRAMEWORK_PYTEST,
        test_prompt_supplement=(
            "You are generating pytest test files. "
            "Emit each file as a fenced code block: ```python:<path>\n"
            "Paths must be clean relative paths like tests/test_module.py — "
            "no colons, no spaces, no extra metadata after the path.\n\n"
            f"{_PYTEST_DISCOVERY}\n\n{_NON_EMPTY_BEFORE_LOOP_PYTEST}"
        ),
        source_filter=(".py",),
        test_file_patterns=("test_*.py", "*_test.py"),
        collected_test_patterns=("test_*.py", "*_test.py"),
        # max_completion_tokens=4000 (default)
        # test_timeout_seconds=60 (default)
    ),
    # ── python_api ────────────────────────────────────────────────────────
    # FastAPI-specific guidance replacing CLI packaging conventions.
    "python_api": DevelopmentProfile(
        name="python_api",
        system_prompt_supplement=(
            "You are generating source code for a FastAPI web application. "
            "Emit each file as a fenced code block: ```<lang>:<path>\n"
            "Paths must be clean relative paths with no colons or spaces."
        ),
        file_structure_guidance=(
            "\n\nGenerate complete, runnable source files for a FastAPI application. "
            "Use tagged fenced code blocks with the language and path "
            "separated by a colon, for example:\n"
            "```python:my_api/main.py\n<content>\n```\n\n"
            "IMPORTANT rules for file paths and imports:\n"
            "- Use a flat or shallow directory structure rooted at the project name "
            "(e.g., my_api/main.py, my_api/models.py, my_api/routes.py).\n"
            "- The main entry point should be in main.py with `app = FastAPI()`.\n"
            "- Start the server with `uvicorn main:app` or "
            "`uvicorn <package>.main:app`.\n"
            "- File paths must use forward slashes, no colons, no spaces.\n"
            "- Include a requirements.txt listing fastapi, uvicorn, and any "
            "other dependencies.\n"
            "- Use standard Python imports (absolute or relative as appropriate).\n\n"
            "Before emitting each file, verify:\n"
            "- All stdlib and third-party imports are present\n"
            "- FastAPI route decorators use correct HTTP methods\n"
            "- requirements.txt includes all dependencies"
        ),
        example_structure=(
            "<project_name>/\n  main.py\n  models.py\n  routes.py\nrequirements.txt"
        ),
        test_framework=TEST_FRAMEWORK_PYTEST,
        test_prompt_supplement=(
            "You are generating pytest test files for a FastAPI application. "
            "Use httpx.AsyncClient or fastapi.testclient.TestClient for endpoint tests: they "
            "call the app object in-process, with no server. "
            "Emit each file as a fenced code block: ```python:<path>\n"
            "Paths must be clean relative paths like tests/test_api.py — "
            "no colons, no spaces, no extra metadata after the path.\n\n"
            f"{_PYTEST_DISCOVERY}\n\n{_NON_EMPTY_BEFORE_LOOP_PYTEST}"
        ),
        source_filter=(".py",),
        test_file_patterns=("test_*.py", "*_test.py"),
        collected_test_patterns=("test_*.py", "*_test.py"),
        max_completion_tokens=6000,
    ),
    # ── react_app ─────────────────────────────────────────────────────────
    "react_app": DevelopmentProfile(
        name="react_app",
        system_prompt_supplement=(
            "You are generating source code for a React application using Vite. "
            "Emit each file as a fenced code block: ```<lang>:<path>\n"
            "Paths must be clean relative paths with no colons or spaces."
        ),
        file_structure_guidance=(
            "\n\nGenerate complete, runnable source files for a React (Vite) application. "
            "Use tagged fenced code blocks with the language and path "
            "separated by a colon, for example:\n"
            "```javascript:src/App.jsx\n<content>\n```\n\n"
            "IMPORTANT rules for file paths and imports:\n"
            "- Use ES module imports (import/export), not CommonJS (require).\n"
            "- Include package.json with react, react-dom, vite, and "
            "@vitejs/plugin-react as dependencies.\n"
            "- Include vite.config.js with the React plugin.\n"
            "- Include index.html as the Vite entry HTML.\n"
            "- Place source files under src/ (e.g., src/main.jsx, src/App.jsx).\n"
            "- File paths must use forward slashes, no colons, no spaces.\n"
            "- Use .jsx extension for files containing JSX.\n\n"
            "Before emitting each file, verify:\n"
            "- All imports reference correct relative paths\n"
            "- package.json includes all required dependencies\n"
            "- vite.config.js imports and uses @vitejs/plugin-react"
        ),
        example_structure=("index.html\npackage.json\nvite.config.js\nsrc/\n  main.jsx\n  App.jsx"),
        test_framework=TEST_FRAMEWORK_VITEST,
        test_prompt_supplement=(
            "You are generating vitest test files for a React application. "
            "Use @testing-library/react for component tests. "
            "Emit each file as a fenced code block: ```javascript:<path>\n"
            "Paths must be clean relative paths like src/__tests__/App.test.jsx — "
            "no colons, no spaces, no extra metadata after the path.\n\n"
            f"{_NON_EMPTY_BEFORE_LOOP_VITEST}"
        ),
        source_filter=(".js", ".jsx"),
        test_file_patterns=(
            "*.test.js",
            "*.test.jsx",
            "*.spec.js",
            "*.spec.jsx",
        ),
        # Not a scaffolded stack: no rendered runner config to read, so collection is stated
        # as the conventions it has always used rather than claimed from a config (#1534).
        collected_test_patterns=(
            "*.test.js",
            "*.test.jsx",
            "*.spec.js",
            "*.spec.jsx",
        ),
        build_support_files=(
            "package.json",
            # #3377: the scaffold's install date; without it the run tree's install floats.
            NPMRC,
            "vite.config.js",
            "vite.config.ts",
            "index.html",
            "tsconfig.json",
            "tsconfig.node.json",
        ),
        max_completion_tokens=8000,
        test_timeout_seconds=120,
    ),
    # ── fullstack_fastapi_react ───────────────────────────────────────────
    "fullstack_fastapi_react": DevelopmentProfile(
        name="fullstack_fastapi_react",
        system_prompt_supplement=(
            "You are generating source code for a fullstack application with a "
            "FastAPI backend and a React (Vite) frontend. "
            "Emit each file as a fenced code block with the language and path "
            "separated by a colon. Examples:\n"
            "```python:backend/main.py\n"
            "```javascript:frontend/src/App.jsx\n\n"
            "All backend files go under backend/, all frontend files under frontend/. "
            "Paths must be clean relative paths with no colons in the path or spaces."
        ),
        file_structure_guidance=(
            "\n\nGenerate complete, runnable source files for a fullstack application "
            "with a FastAPI backend and a React (Vite) frontend. "
            "Use tagged fenced code blocks with the language and path "
            "separated by a colon, for example:\n"
            "```python:backend/main.py\n<content>\n```\n"
            "```javascript:frontend/src/App.jsx\n<content>\n```\n\n"
            "IMPORTANT rules for file paths and imports:\n\n"
            "### Backend (backend/)\n"
            "- The FastAPI app lives in backend/main.py with `app = FastAPI()`.\n"
            "- Start with `cd backend && uvicorn main:app --port 8000`.\n"
            "- Include backend/requirements.txt listing fastapi, uvicorn, and any "
            "other dependencies.\n"
            "- Configure CORS origins from configuration, NOT hardcoded: read an "
            "env var (e.g. `CORS_ORIGINS`, comma-separated) with a dev default of "
            "`http://localhost:5173`. Never bake a single origin as the only allowed "
            "one — that breaks the moment the app is served over LAN/tailnet.\n\n"
            "### Frontend (frontend/)\n"
            "- Use ES module imports (import/export), not CommonJS (require).\n"
            "- Include frontend/package.json with react, react-dom, vite, and "
            "@vitejs/plugin-react as dependencies.\n"
            "- Include frontend/vite.config.js with the React plugin.\n"
            "- Include frontend/index.html as the Vite entry HTML.\n"
            "- Do NOT hardcode the backend URL. Read the API base from "
            "`import.meta.env.VITE_API_BASE` with a RELATIVE default of `/api` "
            "(e.g. `const API_BASE = import.meta.env.VITE_API_BASE ?? '/api'`).\n"
            "- In frontend/vite.config.js add a dev `server.proxy` mapping `/api` "
            "to the backend, e.g. `server: { proxy: { '/api': 'http://localhost:8000' } }`, "
            "so the relative `/api` base is same-origin in dev (no CORS needed).\n"
            "- Place source files under frontend/src/ "
            "(e.g., frontend/src/main.jsx, frontend/src/App.jsx).\n"
            "- Use .jsx extension for files containing JSX.\n\n"
            "### General\n"
            "- File paths must use forward slashes, no colons, no spaces.\n"
            "- All paths are relative to the project root.\n\n"
            "### Portable integration (NON-NEGOTIABLE)\n"
            "The app must run unchanged on localhost AND when served from another "
            "host (LAN/tailnet) with no source edits. Achieve this with: a relative "
            "`/api` API base (env-overridable via `VITE_API_BASE`), a Vite dev proxy "
            "for `/api`, and config-driven backend CORS. Never hardcode "
            "`http://localhost:8000` in the frontend or a single CORS origin in the backend.\n\n"
            "Before emitting each file, verify:\n"
            "- Backend: all imports present, CORS origins config-driven (not a single "
            "hardcoded origin), requirements.txt complete\n"
            "- Frontend: API base is relative/env-driven (no hardcoded "
            "http://localhost:8000), vite.config.js has the `/api` dev proxy, all "
            "imports reference correct paths, package.json complete\n"
            "- No cross-stack imports (frontend does not import from backend or vice versa)"
        ),
        example_structure=(
            "backend/\n"
            "  main.py\n"
            "  requirements.txt\n"
            "frontend/\n"
            "  index.html\n"
            "  package.json\n"
            "  vite.config.js\n"
            "  src/\n"
            "    main.jsx\n"
            "    App.jsx"
        ),
        test_framework=TEST_FRAMEWORK_BOTH,
        test_prompt_supplement=(
            "You are generating test files for a fullstack application.\n\n"
            "For backend (Python/FastAPI): generate pytest test files. "
            "Use httpx.AsyncClient or fastapi.testclient.TestClient for endpoint tests: they "
            "call the app object in-process, with no server. "
            "Place tests in backend/tests/ (e.g., backend/tests/test_api.py). "
            f"{_PYTEST_DISCOVERY} Never write the backend's tests in JavaScript.\n\n"
            "For frontend (React/Vite): generate vitest test files ONLY if "
            "`vitest` appears in the frontend package.json devDependencies. "
            "Use component-test libraries (e.g. @testing-library/react) ONLY "
            "if they are already declared there — NEVER import a package the "
            "manifest does not ship (#448: suites that fail to load fail the "
            "whole tests_pass check). If no frontend test runner is declared, "
            "generate no frontend test files — the frontend build check covers "
            "compile-level integrity. When generated, place tests in "
            "frontend/src/__tests__/ (e.g., frontend/src/__tests__/App.test.jsx).\n\n"
            "Emit each file as a fenced code block with the language and path "
            "separated by a colon. Examples:\n"
            "```python:backend/tests/test_api.py\n"
            "```javascript:frontend/src/__tests__/App.test.jsx\n\n"
            "Paths must be clean relative paths — no colons in the path, "
            "no spaces, no extra metadata after the path.\n\n"
            f"{_SCAFFOLDED_REACT_FRONTEND_TESTS}\n\n{_NON_EMPTY_BEFORE_LOOP_PYTEST}"
        ),
        source_filter=(".py", ".js", ".jsx"),
        test_file_patterns=(
            "test_*.py",
            "*_test.py",
            "*.test.js",
            "*.test.jsx",
            "*.spec.js",
            "*.spec.jsx",
        ),
        # #1534: pytest's conventions plus what the frontend's vitest collects — its config
        # names no ``include``, so vitest's default, ``.ts``/``.tsx`` included.
        collected_test_patterns=("test_*.py", "*_test.py", *VITEST_DEFAULT_TEST_FILE_PATTERNS),
        build_support_files=(
            "package.json",
            # #3377: the scaffold's install date; without it the run tree's install floats.
            NPMRC,
            "vite.config.js",
            "vite.config.ts",
            "index.html",
            "tsconfig.json",
            "tsconfig.node.json",
            # #1476: the frozen baseline stylesheet, imported by the frozen entry point
            # (frontend/src/main.jsx). It is a build INPUT excluded by source_filter — the
            # same class as index.html — not source under test, which is why it is a
            # basename here and `.css` is NOT added to source_filter. 1.7.5's first three
            # deploys failed frontend_build on every half for its absence.
            "index.css",
        ),
        max_completion_tokens=12000,
        test_timeout_seconds=180,
        fill_only_template="request.development_develop_fill_only_appendix",
        product_conventions_template=(
            "request.source_repository_conventions_fullstack_fastapi_react"
        ),
    ),
    # #822 stack #2. Bound to the scaffold stack of the same name by
    # ``ScaffoldStack.development_profile`` (#832), so the two registries can no longer disagree
    # about which stack a cycle is building.
    "nextjs_ts": DevelopmentProfile(
        name="nextjs_ts",
        system_prompt_supplement=(
            "You are generating source code for a Next.js (App Router) application in "
            "TypeScript. One project at the repository root — there is no separate backend "
            "or frontend tree.\n"
            "Emit each file as a fenced code block with the language and path separated by "
            "a colon. Examples:\n"
            "```typescript:app/api/runs/route.ts\n"
            "```tsx:app/runs/page.tsx\n\n"
            "Paths must be clean relative paths with no colons in the path or spaces."
        ),
        file_structure_guidance=(
            "\n\nGenerate complete, runnable source for a Next.js App Router application in "
            "TypeScript.\n\n"
            "### Routing\n"
            "- Server endpoints are ROUTE HANDLERS at app/api/<path>/route.ts, exporting one "
            "async function per HTTP method (`export async function GET(request: Request)`).\n"
            "- Do NOT use server actions for endpoints the design declares: they have no "
            "stable URL, so nothing can address them over HTTP.\n"
            "- A path parameter is a DIRECTORY in brackets: `/runs/{run_id}` is "
            "app/api/runs/[run_id]/route.ts. Read it from the second handler argument, "
            "`{ params }`.\n"
            "- Pages are app/<path>/page.tsx with a default-exported component. The URL comes "
            "from the directory; the filename is always page.tsx.\n\n"
            "### Conventions\n"
            "- Server-first. Add `'use client'` only to a component that genuinely needs "
            "browser interactivity — anything rendered on the client is absent from the "
            "initial HTML.\n"
            "- Import through the `@/` alias (`@/lib/store`), not long relative chains.\n"
            "- Return errors through the scaffold-owned envelope in lib/errors.ts. Never "
            "invent a second error shape.\n"
            "- Every declared testid must appear as a `data-testid` attribute on the element "
            "it names.\n"
            "- TypeScript is strict and `next build` fails on type errors; it is the only "
            "static check this stack has.\n\n"
            "### General\n"
            "- Forward slashes, no colons, no spaces; paths relative to the project root."
        ),
        example_structure=(
            "package.json\n"
            "tsconfig.json\n"
            "app/\n"
            "  layout.tsx\n"
            "  page.tsx\n"
            "  api/\n"
            "    runs/\n"
            "      route.ts\n"
            "lib/\n"
            "  models.ts\n"
            "  store.ts"
        ),
        test_framework=TEST_FRAMEWORK_VITEST,
        test_prompt_supplement=(
            "You are generating vitest test files for a Next.js TypeScript application.\n\n"
            "EXECUTION MODEL (#877): the suite runs with `vitest run` in a plain Node "
            "process. NO server is running and none can be started — a test that calls "
            "`fetch` against localhost or any live URL fails unconditionally. Route "
            "handlers are plain exported functions: import them and invoke them directly "
            "with a `Request`, then assert on the returned `Response`. Example:\n"
            "```typescript\n"
            "import { POST } from '@/app/api/runs/route'\n"
            "const res = await POST(\n"
            "  new Request('http://test/api/runs', {\n"
            "    method: 'POST',\n"
            "    headers: { 'content-type': 'application/json' },\n"
            "    body: JSON.stringify({ name: 'x' }),\n"
            "  })\n"
            ")\n"
            "expect(res.status).toBe(201)\n"
            "```\n"
            "For a parameterized route, pass the params argument the handler signature "
            "declares: `GET(request, { params: { run_id: 'r1' } })`.\n\n"
            "A PAGE loads its data in the browser, through `api` from @/lib/api, so a suite "
            "that tests a page MUST be a `.test.tsx`: it runs in a DOM with Testing Library "
            "(#2534), while a `.test.ts` runs in node, where `document` is not defined. "
            "Render the page, mock `next/navigation`, stub `fetch` so the page's own request "
            "reaches the route handler, and wait for the anchor. Route the stub through the "
            "scaffold's `callRoute` from @/vitest.routes, which finds the route for the "
            "page's path as the App Router does and calls its handler (#2602): a stub that "
            "answers with data of its own never runs the application, and is refused as "
            "self-mocking. Leave `signal` out of what the stub passes on: the DOM's "
            "AbortSignal is not Node's, and Node refuses it. "
            "`renderToString` shows only the loading state, since no effect runs in it. "
            "Example:\n"
            "```tsx\n"
            "import { vi } from 'vitest'\n"
            "import { render, screen } from '@testing-library/react'\n"
            "import { callRoute } from '@/vitest.routes'\n"
            "import RunDetail from '@/app/runs/[run_id]/page'\n"
            "vi.mock('next/navigation', () => ({\n"
            "  useParams: () => ({ run_id: 'r1' }),\n"
            "  useSearchParams: () => new URLSearchParams(),\n"
            "  usePathname: () => '/runs/r1',\n"
            "  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn() }),\n"
            "}))\n"
            "vi.stubGlobal('fetch', (path: string, init: RequestInit = {}) => {\n"
            "  const { signal: _signal, ...rest } = init\n"
            "  return callRoute(rest.method ?? 'GET', path, rest)\n"
            "})\n"
            "render(<RunDetail />)\n"
            "expect(await screen.findByTestId('run-detail-view')).toBeInTheDocument()\n"
            "```\n"
            "A page that takes its route params as a prop instead is rendered with them: "
            "`render(<RunDetail params={{ run_id: 'r1' }} />)`.\n\n"
            "Import ONLY packages the shipped package.json declares — a suite that fails to "
            "load fails the whole tests_pass check (#448).\n"
            "Consume the scaffold-owned store seam (`reset`, `insert`, `all` from "
            "@/lib/store) rather than reaching into the app entry.\n"
            "Place tests in __tests__/ with a .test.ts suffix, e.g. "
            "__tests__/runs.test.ts, or .test.tsx for a suite that renders a page or a "
            "component with JSX, e.g. __tests__/run-detail.test.tsx. The runner collects "
            "nothing else.\n"
            # #3147's replay (#3610): with the shared fragment's jsdom paragraph gone, a page's
            # tests were written into the task's own .test.ts file twice in nine, and failed there.
            "A `.test.ts` file runs in node, where `document` is not defined; a `.test.tsx` "
            "runs in jsdom. A page is rendered only in a `.test.tsx`. When every file your "
            "task names is a `.test.ts`, test what the page shows through the route "
            "handlers it calls, and never render it there.\n\n"
            "Emit each file as a fenced code block with the language and path separated by a "
            "colon:\n"
            "```typescript:__tests__/runs.test.ts\n\n"
            "Paths must be clean relative paths — no colons, no spaces.\n\n"
            f"{_NON_EMPTY_BEFORE_LOOP_VITEST}"
        ),
        source_filter=(".ts", ".tsx"),
        test_file_patterns=("*.test.ts", "*.test.tsx", "*.spec.ts", "*.spec.tsx"),
        # #1534: exactly what the scaffold's vitest config collects — .test.ts and .test.tsx
        # (#2531), not .spec, and only under __tests__/. The globs are rendered into the config
        # and derived here.
        collected_test_patterns=tuple(
            p for glob in VITEST_SUITE_GLOBS for p in test_file_patterns_from_glob(glob)
        ),
        build_support_files=(
            "package.json",
            # #3377: the scaffold's install date; without it the run tree's install floats.
            NPMRC,
            "tsconfig.json",
            "next.config.mjs",
            "vitest.config.ts",
            # #1476: the frozen baseline stylesheet imported first by app/layout.tsx. A build
            # input, not source under test — see the fullstack profile's note.
            "globals.css",
        ),
        max_completion_tokens=12000,
        test_timeout_seconds=180,
        fill_only_template="request.development_develop_fill_only_appendix_nextjs_ts",
        product_conventions_template="request.source_repository_conventions_nextjs_ts",
    ),
    # ── node_vitest ───────────────────────────────────────────────────────────
    # A Node product with no blueprint, tested by vitest (SIP-0112 H.26). Only ever a product's:
    # it has no skeleton, so it says nothing of where a file or a test goes.
    "node_vitest": DevelopmentProfile(
        name="node_vitest",
        system_prompt_supplement=(
            "You are changing an existing JavaScript or TypeScript product that runs on Node.\n"
            "Emit each file as a fenced code block with the language and path separated by a "
            "colon, for example:\n"
            "```javascript:<the file's path in the product>\n\n"
            "Paths must be clean relative paths with no colons in the path or spaces."
        ),
        file_structure_guidance="",
        example_structure="",
        test_framework=TEST_FRAMEWORK_PRODUCT_RUNNER,
        test_prompt_supplement=(
            "You are generating vitest test files, in JavaScript or TypeScript.\n\n"
            f"{_NON_EMPTY_BEFORE_LOOP_VITEST}"
        ),
        source_filter=_NODE_SOURCE_EXTENSIONS,
        test_file_patterns=_NODE_TEST_PATTERNS,
        collected_test_patterns=_NODE_TEST_PATTERNS,
        max_completion_tokens=12000,
        test_timeout_seconds=180,
        build_support_files=("package.json",),
        product_conventions_template="request.source_repository_conventions_node_vitest",
    ),
    # ── product_neutral ───────────────────────────────────────────────────────
    # A product no profile matches (SIP-0112 H.26): no stack advice at all, so nothing here
    # contradicts what its runners say. Each task reads its runners by the paths it touches.
    "product_neutral": DevelopmentProfile(
        name="product_neutral",
        system_prompt_supplement=(
            "You are changing an existing product. Its files show its languages and conventions.\n"
            "Emit each file as a fenced code block with the language and path separated by a "
            "colon, for example:\n"
            "```text:<the file's path in the product>\n\n"
            "Paths must be clean relative paths with no colons in the path or spaces."
        ),
        file_structure_guidance="",
        example_structure="",
        test_framework=TEST_FRAMEWORK_PRODUCT_RUNNER,
        test_prompt_supplement="",
        source_filter=_ANY_SOURCE_EXTENSIONS,
        test_file_patterns=_NODE_TEST_PATTERNS + _PYTHON_TEST_PATTERNS,
        collected_test_patterns=_NODE_TEST_PATTERNS + _PYTHON_TEST_PATTERNS,
        max_completion_tokens=12000,
        test_timeout_seconds=180,
    ),
}


#: A Roblox game as a product (SIP-0118 R4.1, R5.2; SIP-0116 §5.1): the first profile whose
#: work requires something of the squad. It is ``product_neutral`` in everything a task reads,
#: so a cycle under it is the cycle the skills replay captured (SIP-0116 §17p) with the skills
#: added: the stack's advice is in the skills its skillsets load, and none is here. Only an
#: operator names it. No runner derives it, since a Luau runner says nothing of the platform.
GAME_DEV_ROBLOX = "game_dev_roblox"
DEVELOPMENT_PROFILES[GAME_DEV_ROBLOX] = dataclasses.replace(
    DEVELOPMENT_PROFILES["product_neutral"],
    name=GAME_DEV_ROBLOX,
    platform=PlatformTarget("roblox", "studio-place"),
    requires=(
        ResponsibilityRequirement(
            "strat",
            (
                SkillsetRequirement(
                    "roblox-increment-design", needs=(ContractNeed("game.increment_design"),)
                ),
            ),
        ),
        ResponsibilityRequirement(
            "dev",
            (
                SkillsetRequirement(
                    "roblox-luau-dev", needs=(ContractNeed("game.gameplay_implementation"),)
                ),
            ),
        ),
        ResponsibilityRequirement(
            "qa",
            (
                SkillsetRequirement(
                    "roblox-studio-qa",
                    # 2 since SIP-0117 R5.39 (#3332): the place's map before a proposal.
                    version=">=2",
                    needs=(
                        ContractNeed("game.unit_tests", "headless"),
                        ContractNeed("game.scenario_verification", "play"),
                        ContractNeed("game.place_map", "play"),
                    ),
                ),
            ),
        ),
    ),
)


def get_development_profile(name: str) -> DevelopmentProfile:
    """Resolve development profile by name.

    Args:
        name: Capability name to look up.

    Returns:
        The matching DevelopmentProfile.

    Raises:
        ValueError: If name is not a registered capability.
    """
    capability = DEVELOPMENT_PROFILES.get(name)
    if capability is None:
        available = sorted(DEVELOPMENT_PROFILES.keys())
        raise ValueError(
            f"Unknown development profile {name!r}. Available capabilities: {available}"
        )
    return capability


#: What a cycle that names no capability gets: free-form Python generation, the
#: pre-SIP-0072 behavior. Named because the literal was written out at six call sites
#: as ``resolve_development_profile(cfg) or "python_cli"`` (#846).
DEFAULT_DEVELOPMENT_PROFILE = "python_cli"


def effective_development_profile(resolved_config: Mapping[str, Any] | None) -> str:
    """The capability a cycle actually runs under, defaulted.

    ``scaffold.resolve_development_profile`` answers "what does this config *declare*", and
    returns ``None`` for a contradiction so preflight can reject rather than silently pick
    a side. This wraps it with the fallback every consumer applied by hand, so "which
    capability is in force" has one answer instead of six copies of one expression.

    A contradiction resolves to the default here rather than raising: the callers are
    validators and prompt builders that must not crash on a config preflight already
    refuses, and picking the conservative Python capability is what they did before.
    """

    return resolve_development_profile(resolved_config) or DEFAULT_DEVELOPMENT_PROFILE


def development_profile_selection_origin(resolved_config: Mapping[str, Any] | None) -> str:
    """How the profile ``effective_development_profile`` answers with was selected, for the
    cycle's skillset record (SIP-0116 §10).

    A repository-backed cycle recorded its selection when it was pinned (H.26), and that
    origin stands. Otherwise the scaffold stack requires the profile, or the config names it,
    or nothing does and the default applies.
    """
    config = resolved_config or {}
    selection = config.get("development_profile_selection")
    if isinstance(selection, Mapping):
        # The selection is the record of this profile's pin, or it is evidence that the
        # config was changed after the pin. Its origin is never borrowed for another profile.
        if selection.get("name") != effective_development_profile(config) or not selection.get(
            "origin"
        ):
            raise ValueError(
                f"the cycle's recorded development_profile_selection is {dict(selection)!r}, "
                f"and its config runs `{effective_development_profile(config)}`"
            )
        return str(selection["origin"])
    if development_profile_for(str(config.get("build_profile") or "")):
        return ORIGIN_STACK
    return ORIGIN_OPERATOR if config.get("development_profile") else ORIGIN_DEFAULT


def blueprint_development_profile(blueprint_stack: str | None) -> str:
    """The development profile a product made from ``blueprint_stack`` runs under, or ``""``
    (SIP-0112 H.13).

    The blueprint's own profile, as its scaffold stack binds it (#832), when that profile says
    what its conventions mean for a product (``product_conventions_template``). ``""`` for no
    blueprint, an unknown one, or a profile that says nothing for a product: that product's
    cycle runs under the default profile, as every 2.4 source-backed cycle did, rather than under
    prose written for a skeleton it doesn't have.
    """
    name = development_profile_for(blueprint_stack or "")
    profile = DEVELOPMENT_PROFILES.get(name)
    return name if profile is not None and profile.product_conventions_template else ""


#: Where a cycle's development profile came from (SIP-0112 H.26).
ORIGIN_OPERATOR, ORIGIN_BLUEPRINT, ORIGIN_DERIVED = "operator", "blueprint", "derived"
#: And for a cycle with no repository behind it: its scaffold stack requires the profile, or
#: nothing names one (SIP-0116 §2's table, the greenfield rows).
ORIGIN_STACK, ORIGIN_DEFAULT = "stack", "default"
NEUTRAL_DEVELOPMENT_PROFILE = "product_neutral"
_PYTHON_RUNNERS = frozenset({"pytest", "unittest"})
_NODE_RUNNERS = frozenset({"vitest", "jest"})


@dataclass(frozen=True)
class ProfileSelection:
    """The profile a repository-backed product's cycle runs under, and why."""

    name: str
    origin: str
    #: Whether a profile fits the product's stack. ``False`` is ``product_neutral``'s no-advice run.
    matched: bool = True

    def to_record(self) -> dict[str, str]:
        return {
            "name": self.name,
            "origin": self.origin,
            "fingerprint": development_profile_fingerprint(self.name),
        }


def select_development_profile(
    runners: Iterable[str], blueprint_stack: str | None
) -> ProfileSelection:
    """The profile derived facts name for a product (SIP-0112 H.26, finishing H.4). Runner names are
    the deciding fact: they say what really executes the product's tests, where a manifest only
    says what it holds. A blueprint with product conventions wins. Otherwise one kind of runner
    picks its profile, and anything else, mixed runners included, is ``product_neutral``: each
    task then reads the runners by the paths it touches, so no one profile can contradict them."""
    blueprint = blueprint_development_profile(blueprint_stack)
    if blueprint:
        return ProfileSelection(blueprint, ORIGIN_BLUEPRINT)
    kinds = set(runners)
    if kinds and kinds <= _PYTHON_RUNNERS:
        return ProfileSelection(DEFAULT_DEVELOPMENT_PROFILE, ORIGIN_DERIVED)
    if kinds == {"vitest"}:
        return ProfileSelection("node_vitest", ORIGIN_DERIVED)
    return ProfileSelection(NEUTRAL_DEVELOPMENT_PROFILE, ORIGIN_DERIVED, matched=False)


def development_profile_conflict(name: str, runners: Iterable[str]) -> str | None:
    """Why an operator's profile contradicts a product's runners, or ``None``. A profile that runs
    a framework the product has no runner for would tell its agents to write tests nothing runs.
    A product with no runner has nothing to contradict, and a profile that defers to the product's
    runners can't contradict them."""
    kinds = set(runners)
    framework = get_development_profile(name).test_framework
    if not kinds or framework == TEST_FRAMEWORK_PRODUCT_RUNNER:
        return None
    needs = {
        TEST_FRAMEWORK_PYTEST: (_PYTHON_RUNNERS,),
        TEST_FRAMEWORK_VITEST: (_NODE_RUNNERS,),
        TEST_FRAMEWORK_BOTH: (_PYTHON_RUNNERS, _NODE_RUNNERS),
    }[framework]
    if all(kinds & need for need in needs):
        return None
    return f"{name} runs {framework}, and the product's runners are {', '.join(sorted(kinds))}"


def development_profile_fingerprint(name: str) -> str:
    """What identifies a profile's behaviour, so a retry or replay can tell it changed (H.26): a
    digest of its whole definition. A prompt asset it names is covered by name, not by content.

    ``platform`` and ``requires`` are covered where declared (SIP-0116 §5.1). A profile that
    declares neither is digested without their keys, so its fingerprint is the one every
    stored selection and every retry's drift check already holds."""
    definition = dataclasses.asdict(get_development_profile(name))
    for declared_only in ("platform", "requires"):
        if not definition[declared_only]:
            del definition[declared_only]
    document = json.dumps(definition, sort_keys=True)
    return hashlib.sha256(document.encode()).hexdigest()[:16]


def development_profile_drift(overrides: Mapping[str, Any] | None) -> dict[str, str] | None:
    """How a cycle's pinned profile has changed since it was selected, or ``None`` (H.26). A retry
    stays on the pinned name and runs what is deployed, so the change is named, not refused."""
    selection = (overrides or {}).get("development_profile_selection")
    if not isinstance(selection, Mapping) or selection.get("name") not in DEVELOPMENT_PROFILES:
        return None
    current = development_profile_fingerprint(selection["name"])
    if current == selection.get("fingerprint"):
        return None
    return {
        "name": selection["name"],
        "selected": str(selection.get("fingerprint")),
        "current": current,
    }


def matches_test_file_patterns(path: str, patterns: tuple[str, ...]) -> bool:
    """True when ``path`` matches any of the stack's test-file conventions.

    A pattern without a ``/`` is matched against the basename; one with a ``/`` against the
    whole relative path, because a runner's collection can be a directory rule too (#1534:
    the Next.js scaffold collects ``.test.ts`` only under ``__tests__/``, and three stored
    plans named ``tests/*.test.ts`` suites it never ran).

    Basename globbing for the conventions — deliberately narrower than
    ``capabilities.qa_prompt_contents.is_test_file``, which additionally treats anything under
    ``__tests__/`` as a test file. That generosity is right for *excluding* files from a
    source set, and wrong for asking "will the runner discover this?": ``__tests__/
    helpers.py`` is not collected by pytest, and counting it would weaken #715's guard for
    Python stacks. One matcher, two callers, each with its own answer about directories.
    """
    from fnmatch import fnmatch
    from pathlib import PurePosixPath

    normalized = path.replace("\\", "/").removeprefix("./")
    name = PurePosixPath(normalized).name
    return any(fnmatch(normalized if "/" in pat else name, pat) for pat in patterns)


def test_file_patterns_for(resolved_config: Mapping[str, Any] | None) -> tuple[str, ...]:
    """The test-file conventions a cycle's stack actually uses (#846).

    ``pytest``'s ``test_*.py``/``*_test.py`` was hardcoded into plan validation, so a
    correct vitest suite (``__tests__/store.test.ts``) was rejected for containing no
    pytest-discoverable file — and the remedy the error suggested, "include a test_*.py",
    would have been wrong. The stack has always declared this; nothing asked it.
    """
    return get_development_profile(
        effective_development_profile(resolved_config)
    ).test_file_patterns


def collected_test_patterns_for(resolved_config: Mapping[str, Any] | None) -> tuple[str, ...]:
    """What a cycle's stack's test runner collects (#1534) — the question plan validation and
    patch acceptance ask. ``test_file_patterns_for`` answers "what looks like a test file"."""
    return get_development_profile(
        effective_development_profile(resolved_config)
    ).collected_test_patterns
