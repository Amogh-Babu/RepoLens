# Developers

This is a guide to the current implementation of RepoLens and the local workflow for contributing to it. The product overview is in [README.md](../README.md), and the step-by-step setup and walkthrough are in [REPOLENS_USER_GUIDE.md](../REPOLENS_USER_GUIDE.md).

## Architecture

RepoLens is a single-page React application backed by a FastAPI service. The browser communicates with the API over REST/JSON.

An analysis request resolves a GitHub reference to a commit SHA. It reuses a valid cached result when available. Otherwise, it starts the analysis pipeline, which fetches a repository snapshot, filters files, parses supported source files, classifies imports, builds local search embeddings, and persists the results in SQLite. Later graph, overview, file-detail, search, and optional AI requests read the stored analysis.

### Main request and analysis flow

1. `POST /analyses` validates a repository URL and resolves the requested branch, tag, or default branch to a full commit SHA.
2. The API looks for a completed, unexpired analysis keyed by `(repository, SHA)`. A cache hit is reused. Otherwise, the runner starts the work in a background thread.
3. `GitHubSource` downloads the archive for the resolved SHA. Archive extraction validates paths and refuses unsafe archive entries.
4. `SourceFileFilter` excludes vendored, generated, metadata, unsupported, and oversized files. The current repository limit is 5,000 analyzable files or 128 MiB of analyzable source. The default per-file limit is 2 MiB (see [`ArchiveLimits`](../backend/repolens/ingestion/models.py)).
5. `AnalysisService` selects a registered `LanguageAnalyzer` by file extension. The current implementation registers `PythonAnalyzer` for `.py` and `.pyi` files.
6. The import classifier resolves imports against the repository file index and labels them `internal`, `external`, or `unresolved`.
7. The semantic indexer generates local `BAAI/bge-small-en-v1.5` embeddings (within configured chunk and resource limits; see [system-requirements.md](system-requirements.md)).
8. `SqliteGraphStore` writes the graph records and embeddings to SQLite.
9. The frontend polls the analysis status endpoint. After completion, it requests graph, overview, file-detail, and search data (plus optional AI file summaries or search overviews when enabled).

The analyzed repository's source is not retained in the graph store. The temporary snapshot is deleted after parsing. The UI links back to the original GitHub commit for source viewing (and AI file summaries fetch the single requested file on demand when enabled; see [backend/README.md](../backend/README.md#ai-file-summaries-repolensai)).

## Repository layout

```text
.
├─ backend/
│  ├─ repolens/
│  │  ├─ api/             FastAPI application, routes, request validation
│  │  ├─ pipeline/        Analysis orchestration and runner
│  │  ├─ ingestion/       GitHub source, archive handling, filtering
│  │  ├─ analysis/        Language analyzers and import classification
│  │  ├─ graph/           SQLite schema, models, persistence, graph queries
│  │  ├─ search/          Keyword + local embedding search and reading order
│  │  ├─ onboarding/      Repository overview and tour generation
│  │  ├─ ai/              Optional OpenAI file summaries and search overviews
│  │  ├─ file_categories.py  Path-based role/category helpers
│  │  └─ resources.py     Resource limit settings (threads, batch size, concurrency)
│  ├─ tests/              pytest tests and repository fixtures
│  └─ benchmarks/         Search, import classification, memory, and AI evaluations
├─ frontend/
│  └─ src/
│     ├─ api/             Typed API clients and response models
│     ├─ state/           Client-side analysis, selection, and search state
│     ├─ components/      UI components and map layout worker
│     └─ pages/           Landing and analysis pages
├─ docs/
│  ├─ images/             Screenshots used by the README
│  ├─ DEVELOPERS.md       This guide
│  ├─ system-requirements.md  Hardware, limits, and memory benchmarks
│  └─ Living-Doc.md       Historical requirements/specification snapshot
├─ .github/workflows/     Backend, frontend, and release workflows
├─ README.md              Project summary and quick links
├─ REPOLENS_USER_GUIDE.md End-user setup and walkthrough
├─ TESTING.md             Full backend and frontend testing guide
├─ coding-guidelines.md   Python and TypeScript style conventions
├─ Dockerfile
└─ compose.yaml
```

## Local development

### Prerequisites

* **Python 3.11 or newer.** The pinned version in [`.python-version`](../.python-version) (3.12) is what the image and CI use; CI also runs the suite on 3.11 and 3.14 ([`backend.yml`](../.github/workflows/backend.yml)).
* **[`uv`](https://docs.astral.sh/uv/getting-started/installation/)** to install the backend's locked dependencies. `uv` also downloads the pinned Python for you if it is missing, so you do not need `venv` or a system Python.
* **Node.js 22** and `npm` for the frontend (see [`.nvmrc`](../.nvmrc)).

`make` is optional; every step below is a plain command.

### Install dependencies

Run from the repository root:

```bash
cd backend && uv sync --locked && cd ..
```

Then:

```bash
npm --prefix frontend ci
```

`uv sync --locked` creates the backend virtual environment `backend/.venv` with exactly the versions in
[`backend/uv.lock`](../backend/uv.lock). Without `uv`,
`python -m pip install -r backend/requirements-dev.txt` installs the same pinned versions (the file is exported from the lockfile and checked in CI).

### Run with Docker (Preferred)

Running with Docker is the **recommended** way to run RepoLens. From the repository root, run:

```bash
docker compose up --build
```

The packaged app serves the frontend at http://localhost:8000 and mounts the API under `/api`. The database is stored in the `repolens-data` volume at `/data/repolens.db`. Optionally, use  the `GITHUB_TOKEN` environment variable to raise the GitHub API rate limit.

### Run the backend and frontend (Discouraged for general use)

> **Note:** Running RepoLens with Docker (above) is the **preferred** method. Running the backend and frontend directly is discouraged unless you are actively developing with hot-reload.

Use two terminals to run the development servers.

In one terminal, to run the backend:

```bash
cd backend && uv run uvicorn repolens.api.app:app --reload --port 8000
```

The development API is available at http://127.0.0.1:8000; its interactive OpenAPI documentation is at http://127.0.0.1:8000/docs.

In the other terminal, from the repository root, to run the frontend:

```bash
npm --prefix frontend run dev
```

Open **http://localhost:5173**. The Vite dev server proxies API requests `/api/*` to the
backend on port 8000, and the API's interactive docs are at http://127.0.0.1:8000/docs. (On macOS/Linux, `make run` starts both.)

### Develop UI

To develop the UI without a running backend, create `frontend/.env.local` with:

```dotenv
VITE_API_MODE=mock
```

The mock API uses a small handwritten Flask authentication feature and synthetic repository names to exercise UI states. This is for frontend development, not for testing the real ingestion pipeline.

See
[`frontend/README.md`](../frontend/README.md) and
[`backend/README.md`](../backend/README.md) for component-specific options.

## Tests and quality checks

For the complete guide to running and writing tests, see **[TESTING.md](../TESTING.md)**.

### Backend

From `backend/`, run:

```bash
uv run --locked python -m pytest -m "not e2e"   # matches CI
uv run pytest                                   # runs everything locally, including e2e
```

Run a focused test file or test name with, for example:

```bash
uv run pytest tests/test_search_scoring.py
uv run pytest -k ranking
```

The end-to-end reference-repository test can be selected with:

```bash
uv run pytest -m e2e -v
```

This exercises the pipeline through the API using [`backend/tests/fixtures/e2e_reference/`](../backend/tests/fixtures/e2e_reference/README.md) and a fake GitHub transport. It checks the summary, graph, file-level symbols/imports, and expected reading orders. See [`backend/README.md`](../backend/README.md#tests) for details.

### Frontend

From the repository root, run:

```bash
npm --prefix frontend test
npm --prefix frontend run lint
npm --prefix frontend run format:check
npm --prefix frontend run typecheck
npm --prefix frontend run build
```

Tests use Vitest and React Testing Library with `MockApiClient` (see [`frontend/README.md`](../frontend/README.md#commands) and [`TESTING.md`](../TESTING.md#frontend-typescript)).

### Docker image

From the repository root, run:

```bash
docker build --target test .
```

This builds the test stage and runs the backend suite in the container build environment.

### Update dependencies

Backend dependencies are locked. To upgrade them, move `exclude-newer` in
[`backend/pyproject.toml`](../backend/pyproject.toml) to a recent date (keep it a
couple of weeks in the past), then run `uv lock` and re-export the
requirements files:

```bash
cd backend && uv lock && uv export --locked --no-dev --format requirements-txt --no-emit-project -o requirements.txt && uv export --locked --format requirements-txt --no-emit-project -o requirements-dev.txt
```

## Benchmarks

Benchmarks live in [`backend/benchmarks/`](../backend/benchmarks/README.md). Run them from `backend/` after `uv sync --locked`:

```bash
uv run python -m benchmarks.search_precision
uv run python -m benchmarks.import_classification
uv run python -m benchmarks.memory_profile https://github.com/numpy/numpy
uv run python -m benchmarks.ai_summary_eval
uv run python -m benchmarks.ai_search_overview_eval
```

To refresh a checked-in measurement record after intentionally changing search-indexing or import-resolution behavior, add `--write`, and include the before-and-after results and explanation in the pull request:

```bash
uv run python -m benchmarks.search_precision --write
uv run python -m benchmarks.import_classification --write
```

See [`backend/benchmarks/README.md`](../backend/benchmarks/README.md), [`backend/README.md`](../backend/README.md#ai-file-summaries-repolensai), and [`docs/system-requirements.md`](system-requirements.md) for measured results.

## SQLite schema

The schema is defined in [`backend/repolens/graph/schema.py`](../backend/repolens/graph/schema.py), and allowed enum values are defined in [`backend/repolens/graph/models.py`](../backend/repolens/graph/models.py). See [`backend/README.md`](../backend/README.md#graph-schema-and-storage-repolensgraph) for full column and constraint details.

| Table | Purpose |
| --- | --- |
| `analyses` | Repository URL, ref, SHA, status, stage, cache timestamps, counts, error details, and `semantic_status` / `semantic_chunks`. |
| `files` | File path, module name, parse flag, line count, and `entry_markers`. |
| `symbols` | Top-level functions, classes, and variables with line numbers. |
| `imports` | Classified `internal`, `external`, and `unresolved` imports per file. |
| `comments` | Extracted comments and docstrings with line numbers. |
| `members` | Class methods and attributes used to improve search matching. |
| `embeddings` | Local vector chunks per file (`BAAI/bge-small-en-v1.5`) for semantic search. |
| `ai_summaries` | Cached, validated AI file summaries (scoped to analysis lifetime). |
| `ai_search_overviews` | Cached, validated AI search overviews (scoped to analysis lifetime). |
| `ai_usage` | Daily AI call counts, token totals, and failure counters for rate limiting. |

Tables use SQLite `STRICT` mode (SQLite 3.37+) with explicit `CHECK` constraints and cascading foreign keys. `SCHEMA_VERSION` (currently `8`) lives in `PRAGMA user_version`. Because the database is a 24-hour cache, there are no general migrations: version 7 migrates cleanly in place, while older versions drop and rebuild the tables. Bump `SCHEMA_VERSION` whenever the schema changes.

## Adding a language analyzer

The analyzer boundary is designed so that language-specific parser objects don't leak into the rest of the system. The current built-in analyzer is `PythonAnalyzer`, which uses Python's standard-library `ast` and `tokenize` modules and supports .py and .pyi files.

1. **Read the interface and neutral records.** Start with `backend/repolens/analysis/ports.py` and the analysis model/record definitions. A `LanguageAnalyzer` provides `language`, `file_extensions`, `supports(path)`, and `analyze(path, source) -> ParsedFile`.
2. **Implement the parser.** Add an analyzer class for the new language. Extract the information the shared model supports: imports/references, module-level symbols, class or type members where meaningful, comments/docstrings, parse status, and line numbers. Return plain RepoLens records. Do not return parser-library nodes or execute analyzed code.
3. **Register it with `AnalysisService`.** Pass the analyzer alongside `PythonAnalyzer` when constructing the service, following the existing registration pattern in the backend. Check how the pipeline constructs `AnalysisService` so the production runner uses the new analyzer.
4. **Handle import resolution deliberately.** The analyzer must emit enough structured information for the classifier to identify an import's form, module, imported names, and relative depth where relevant. If the new language has different module-resolution rules, add language-appropriate resolution behavior rather than applying Python import semantics blindly.
5. **Add focused fixtures and tests.** Cover valid files, malformed files, relative/module imports, standard-library or built-in references, third-party packages, and ambiguous/unresolved imports. Assert both the neutral parse records and the final classified graph records.
6. **Run the end-to-end and search checks.** Confirm the new file type flows into SQLite, graph/file-detail responses, and the search index. Update relevant benchmarks/fixtures and documentation. State clearly which file extensions and syntax features are supported.

An analyzer class alone does not make a language fully supported. Ingestion filters, import classification, graph mapping, and the frontend's displayed data all need to remain compatible with the shared records.

## Adding a repository host

The current `RepoSource` port is implemented by `GitHubSource`, so public GitHub is the only supported host. A new host would need its own source adapter that resolves refs, downloads a stable snapshot, and returns the common snapshot records. Keep URL validation, allowed download hosts, redirect checks, archive/path safety, limits, and source-link generation host-aware. Add tests for URL validation and safe extraction before advertising the host as supported.

## Continuous integration and delivery (CI/CD)

GitHub Actions workflows are in [`.github/workflows/`](../.github/workflows/).

- **[`backend.yml`](../.github/workflows/backend.yml)** checks that `backend/uv.lock` and the exported requirements files are current, runs `pytest -m "not e2e"` on the pinned Python from [`.python-version`](../.python-version) with the locked dependencies, runs a compatibility job on Python 3.11 (the minimum) and Python 3.14, and runs a dedicated end-to-end job (`pytest -m e2e`) on the reference repository.
- **[`frontend.yml`](../.github/workflows/frontend.yml)** runs ESLint, Prettier format checks, TypeScript typechecking, Vitest, and the production build using the Node version in [`.nvmrc`](../.nvmrc).
- **[`release.yml`](../.github/workflows/release.yml)** builds and tests the Docker image, starts the container and smoke-tests the UI and API, and publishes `ghcr.io/amogh-babu/repolens:latest` plus a commit-SHA tag on pushes to `main`.
  - **Automatic deployment:** Every push or merge to `main` automatically deploys the newly built image to the live Azure Container Apps instance at **[https://repolens.redbush-60009948.canadacentral.azurecontainerapps.io/](https://repolens.redbush-60009948.canadacentral.azurecontainerapps.io/)** when `AZURE_CREDENTIALS` is configured in repository secrets (and also triggers `DEPLOY_HOOK_URL` if set). Keep this in mind before merging to `main`—merged changes go live automatically once the Release workflow succeeds.
  - **Hugging Face Space:** also redeploys the Space demo when the `HF_TOKEN` secret and `HF_SPACE` variable are set (see [hosting.md](hosting.md)).
  - Pull requests that touch the image build and smoke-test it, but do not publish or deploy it.

The backend and frontend workflows run on pull requests and on pushes to `main` that modify their part of the repository; the release workflow runs on every push to `main` and on pull requests that change the image. All of them can also be started from the Actions tab (**Run workflow**).

A pull request should have passing checks applicable to its changed paths and a maintainer review before merge. Documentation-only changes may not trigger every component workflow because the workflows use path filters.

## Current implementation assumptions

- The current source adapter only supports public repositories on github.com.
- The current language analyzer supports Python `.py` and `.pyi` files; other languages are not yet advertised as supported.
- Repository analysis is static. Runtime imports, dynamic loading, and execution-dependent behavior cannot be reconstructed reliably.
- The default filter caps each file at 2 MiB, and the analyzable repository at 5,000 files and 128 MiB.
- Results are keyed by repository and resolved commit SHA and expire after 24 hours. Reusing a cache entry does not extend its expiry.
- The current graph store is SQLite and assumes a single application instance. It is not a distributed multi-writer database service.

## Operational use cases

All major system components (**React Frontend**, **FastAPI HTTP Layer**, **GitHub Ingestion & File Filtering**, **Python AST Analyzer & Import Classifier**, **Local Embedding & Search Service**, **SQLite Graph Store**, and **Optional AI Summary & Search Overview Service**) are integrated and operational.

### 1. Use Case 1: Analyze a Public Repository by URL and Commit
* **Components Touched**: React Landing Page (`RepoInputForm`) $\rightarrow$ FastAPI (`POST /analyses`, `GET /analyses/{id}`) $\rightarrow$ GitHub Ref Resolver & Archive Fetcher (`repolens.ingestion`) $\rightarrow$ Auto-generated/Vendored File Filter $\rightarrow$ Python AST Parser & Import Classifier (`repolens.analysis`) $\rightarrow$ Local Embedding Indexer (`repolens.search`) $\rightarrow$ SQLite Graph Store (`repolens.graph`) $\rightarrow$ Frontend Summary Bar, File Explorer, and Dependency Map.
* **How to Verify**:
  1. Run `docker compose up --build` and open **http://localhost:8000**.
  2. Enter a public Python repository URL (e.g., `https://github.com/pallets/itsdangerous`) and optionally a branch, tag, or commit SHA, then click **Analyze**.
  3. Observe the pipeline stage indicator (`resolving` $\rightarrow$ `downloading` $\rightarrow$ `filtering` $\rightarrow$ `parsing` $\rightarrow$ `classifying` $\rightarrow$ `indexing` $\rightarrow$ `storing`) and the resulting summary bar (analyzed, excluded, and unparsed file counts), file explorer tree, and module dependency map.

### 2. Use Case 2: Search for a Feature and Get a Ranked Reading List
* **Components Touched**: React Search Bar & Reading List $\rightarrow$ FastAPI (`GET /analyses/{id}/search`) $\rightarrow$ `SearchService` (`repolens.search`) combining keyword matching and local embeddings against `SqliteGraphStore` $\rightarrow$ DependencyMap search highlighting.
* **How to Verify**:
  1. After Use Case 1 completes, type a feature or natural-language query (e.g., `where is a signature checked?` for `pallets/itsdangerous`) into the search bar and submit.
  2. The backend combines exact/keyword matches with local semantic embeddings, excludes test files from the default reading tour, orders **Read first** dependencies ahead of **Edit here** starting points, surfaces related **Tests to run** separately, and highlights matching files on the map.
  3. Use the category filter (**Overall topic**, **Implementation**, **Configuration**, **Tests and examples**) to reprioritize results.

### 3. Use Case 3: Explore the Dependency Map and Open a File's Source
* **Components Touched**: React Flow Dependency Map / File Explorer / Reading List $\rightarrow$ FastAPI (`GET /analyses/{id}/graph`, `GET /analyses/{id}/files/{path}`) $\rightarrow$ `SqliteGraphStore` $\rightarrow$ File Detail Panel & pinned GitHub source links.
* **How to Verify**:
  1. Click a collapsed module node on the dependency map to expand its files, or select a file from the file explorer or reading list.
  2. Inspect the **File Detail Panel** on the right (module name, extracted functions/classes/variables, internal imports, `imported by` dependents, and external libraries).
  3. Click **Open source on GitHub** (or click any symbol name) to open the exact file or `#L<line>` definition on GitHub pinned to the analyzed commit SHA.

### 4. Use Case 4: Optional AI File Summaries and Search Overviews
* **Components Touched**: `AiSummarySection` & `SearchAiOverview` $\rightarrow$ FastAPI (`repolens.ai.endpoints`) $\rightarrow$ `repolens.ai` service, context builder, and static-analysis validator.
* **How to Verify**:
  1. Start Docker with `REPOLENS_AI_ENABLED=true OPENAI_API_KEY=sk-... docker compose up`.
  2. Select a file and click **Generate AI Summary** in the File Detail Panel, or run a search to view the AI search overview. Each summary is grounded in the file's source and validated against the static analysis before display.

## Documentation and Links

* **Deployed demo**: [https://repolens.redbush-60009948.canadacentral.azurecontainerapps.io/](https://repolens.redbush-60009948.canadacentral.azurecontainerapps.io/) — automatically updated on every push to `main`.
* **User guide**: [`REPOLENS_USER_GUIDE.md`](../REPOLENS_USER_GUIDE.md) — step-by-step setup, Docker instructions, and browser walkthrough.
* **Testing guide**: [`TESTING.md`](../TESTING.md) — running and writing backend and frontend tests.
* **System requirements**: [`system-requirements.md`](system-requirements.md) — CPU/memory limits, resource tuning, and map render budget.
* **Coding guidelines**: [`coding-guidelines.md`](../coding-guidelines.md) — Python and TypeScript style conventions.
* **Component docs**: [`backend/README.md`](../backend/README.md) | [`frontend/README.md`](../frontend/README.md) | [`backend/benchmarks/README.md`](../backend/benchmarks/README.md)
* **Living document**: [RepoLens Requirements Specification (Google Docs)](https://docs.google.com/document/d/1ZTgu6tfoWwx9FWWS-5DqG5CtgXJ-zucDNXEEca_Qy4s/edit?tab=t.sql8ybk4ej5d#heading=h.18mw63g8e8ay) | [Historical snapshot (`Living-Doc.md`)](Living-Doc.md)
* **Issue tracker**: [GitHub Issues](https://github.com/Amogh-Babu/RepoLens/issues)
