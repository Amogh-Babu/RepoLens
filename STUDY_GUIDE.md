# RepoLens Study Guide

This guide is a code-level map of RepoLens. It covers the implementation and design choices in:

- **Ingestion and analysis**: downloading and filtering repositories, parsing Python, building the graph and search index, and serving the pipeline.
- **Docs**: the purpose and maintenance role of every user and developer document.
- **Testing**: backend and frontend test suites, fixtures, benchmarks, quality checks, and CI.
- **Frontend**: React pages and components, state management, API clients, map layout, utilities, and styles.

RepoLens is a static, public-Python-repository explorer: the browser submits a GitHub URL and optional ref, the backend resolves that ref to a commit, analyzes a temporary snapshot, stores an analysis in SQLite for 24 hours, and then serves graph, search, file-detail, and optional AI-overview views.

## 1. Ingestion and Analysis

### System-wide design

- **Static analysis, not execution**. RepoLens never imports or executes source from an analyzed repository. Ingestion extracts a source snapshot, and Python parsing uses the standard library `ast` and `tokenize`; this makes behavior safer and keeps repository code independent from server code.
- **Hexagonal boundaries**. Protocols in `ingestion/ports.py`, `analysis/ports.py`, `graph/ports.py`, and `search/ports.py` separate orchestration from concrete GitHub, SQLite, analyzer, and embedding implementations.
- **Neutral intermediate records**. `analysis/models.py` describes parsed files with plain Python dataclasses. The graph layer can persist them, search can index them, and future language analyzers can reuse the same pipeline.
- **Cache-oriented identity**. An analysis is keyed by normalized repository URL plus resolved commit SHA. Reuse is limited to a completed, unexpired result; branches and tags are not cached as mutable names.
- **Fail soft per file**. Syntax errors, invalid UTF-8, and read failures produce `ParsedFile(parsed=False)` instead of aborting every file. Pipeline-level failures still remain structured and transactional.
- **Language and host scope**. The current supported host is public GitHub and the current analyzer is Python. The interfaces are deliberately smaller and more language-neutral than a direct GitHub/Python implementation would be.
- **Resource and privacy limits**. Repository sizes, per-file sizes, embedding chunks, CPU usage, concurrent analyses, and optional AI requests are bounded. AI is disabled by default and source is sent only when a user explicitly generates a summary or overview.

### Request and analysis flow

- `POST /analyses` is the entry point. It validates and normalizes a GitHub URL, resolves the ref to a full SHA, checks the cache, and starts or joins a pipeline analysis.
- `GET /analyses/{analysis_id}` reports status and stage.
- `PipelineAnalysisRunner` performs resolving, downloading, filtering, parsing, import classification, optional semantic indexing, and storing.
- `SqliteGraphStore` persists all graph records and serves later graph/detail/search requests.
- `GET /analyses/{analysis_id}/graph`, `/files/{path}`, `/overview`, and `/search` expose the stored analysis.
- The frontend polls status until completion, loads the graph and overview, and caches file details and search pages in its Zustand store.

### Backend package entry points

- **`backend/repolens/__init__.py`**: Package marker and top-level package identity.
- **`backend/repolens/file_categories.py`**: Central path/filename heuristics for classifying files as source, test, tool, docs, example, config, migration, and similar categories. Category rules feed onboarding and search intent filtering.
- **`backend/repolens/resources.py`**: Loads and validates resource settings for embedding threads, batch size, chunk budgets, and concurrent analyses. It creates the appropriate embedder and converts invalid environment values into startup/configuration errors instead of silently accepting unsafe values.

### Ingestion package: `backend/repolens/ingestion/`

- **`__init__.py`**: Public exports for the ingestion package, including URL parsing, repository source, resolver, snapshot/filter types, and ingestion exceptions.
- **`ports.py`**:
  - `UrlOpener` abstracts an HTTP opener.
  - `ArchiveFetcher` abstracts snapshot archive download.
  - `RepoSource` abstracts stable repository snapshot retrieval.
  - `FileFilter` abstracts the source-file filtering stage.
  - These protocols make network and filesystem behavior replaceable in tests.
- **`models.py`**:
  - `RepoCoordinate` represents an owner/repository pair.
  - `ArchiveLimits` defines archive, repository-file, source-byte, and per-file limits.
  - `Snapshot` records the temporary root and analyzable file metadata.
  - Dataclasses keep pipeline boundaries serializable and explicit.
- **`urls.py`**:
  - Parses public GitHub repository URLs and optional GitHub `tree/<ref>` and `commit/<sha>` URL forms.
  - Normalizes `.git` suffixes and trailing slashes.
  - Rejects unknown hosts, malformed URLs, and non-GitHub hosts.
  - Builds GitHub archive URLs and allowlists archive hosts.
  - The design deliberately validates the front-end-style URL contract on the backend too.
- **`errors.py`**: Defines the structured ingestion exception hierarchy. Every exception carries `code`, `message`, and `hint`; examples include `INVALID_URL`, `REPO_NOT_FOUND`, `REF_NOT_FOUND`, `REPO_EMPTY`, `NO_PYTHON_FILES`, `TOO_MANY_FILES`, `RATE_LIMITED`, `UNSAFE_ARCHIVE`, and `ANALYSIS_FAILED`.
- **`resolver.py`**:
  - `GitHubRefResolver` uses the GitHub commits API to resolve branches, tags, and default branches to full commit SHAs.
  - GitHub API redirects are allowlisted and credentials are not sent to arbitrary hosts.
  - HTTP status handling distinguishes missing repositories, missing refs, rate limits, and general GitHub outages.
  - An optional `GITHUB_TOKEN` raises API limits and is only sent to `api.github.com`.
- **`fetcher.py`**:
  - `HttpsArchiveFetcher` downloads a ZIP snapshot for a resolved commit.
  - HTTP redirects are accepted only for GitHub allowlisted hosts.
  - Archive bytes and decompression are bounded before extraction.
  - Download failures become typed archive errors instead of raw `urllib` exceptions.
- **`archive.py`**:
  - Safely plans and extracts GitHub ZIP archives.
  - Rejects absolute paths, traversal (`..`), backslashes, unsafe link types, and device/special entries.
  - Strips the common top-level archive directory so paths become repository-relative.
  - Rechecks that every resolved destination remains inside the extraction root.
  - Extraction uses bounded entries and a destination-then-write plan rather than trusting archive names.
- **`source.py`**:
  - `GitHubSource` combines archive fetching and safe extraction behind the `RepoSource` protocol.
  - It produces a temporary snapshot and removes partial work through cleanup at pipeline boundaries.
- **`filters.py`**:
  - `SourceFileFilter` enforces repository and file limits and excludes unsupported or undesirable source.
  - It prunes directories such as `.git`, `node_modules`, `vendor`, `venv`, build/output directories, generated directories, caches, and package metadata.
  - It excludes generated or vendored filename patterns, unsupported extensions, oversized files, symlinks, and special files.
  - `FileExclusion` and `FilterReport` preserve why a path was excluded and give deterministic counts to the API summary.
  - Repository caps ignore excluded and unsupported files, counting only analyzable source toward the 5,000-file and 128-MiB limits.

### Analysis package: `backend/repolens/analysis/`

- **`__init__.py`**: Exposes the public analyzer, adapter, classifier, and neutral record APIs.
- **`ports.py`**: Defines `LanguageAnalyzer` with `language`, `file_extensions`, `supports()`, and `analyze(path, source)`. It prevents analyzer-specific parser objects from leaking into graph and pipeline code.
- **`models.py`**:
  - `ParsedSymbol` describes module-level functions, classes, and variables with 1-based lines.
  - `ParsedMember` describes class methods and attributes, including dataclass fields and `self` assignments.
  - `ParsedImport` carries module, `import`/`from` form, relative level, imported names, and source line.
  - `ParsedComment` stores docstrings and comment blocks.
  - `ParseError` carries parse failure information.
  - `ParsedFile` is the per-file neutral parse result.
  - `RepositoryAnalysis` aggregates every file plus unsupported/skipped paths.
- **`python_analyzer.py`**:
  - Implements `LanguageAnalyzer` for `.py` and `.pyi`.
  - Uses `ast` for structure and `tokenize` for comment extraction.
  - Extracts imports even from nested scopes.
  - Merges repeated imports of the same module while preserving imported names.
  - Reports module-level declarations, guarded declarations in `if`/`try` trees, and module/class/function/method docstrings.
  - Extracts class members and `self`/`cls` attributes.
  - Detects entry markers such as `if __name__ == "__main__"`.
  - Clips comments and docstrings to a bounded size.
  - Never imports or executes source.
- **`service.py`**:
  - `AnalysisService` registers analyzer implementations and dispatches by file extension.
  - Walks repository trees but skips source-control, cache, and virtual-environment directories and does not follow symlinks.
  - Reports per-file parse failures and keeps walking the rest of the tree.
  - Enforces per-file and repository limits through injected filtering behavior.
- **`adapter.py`**: Converts neutral `ParsedFile` records into graph `AnalyzedFile`/`ImportRecord` records and calculates file counts. It keeps import classification outside parsing because resolving imports needs a complete repository file index.
- **`classifier.py`**:
  - `ImportClassifier` resolves Python imports across src layouts, monorepos, namespace packages, relative imports, re-exports, stubs, and module/directory collisions.
  - It labels imports `internal`, `external`, or `unresolved`.
  - Source roots are inferred from package boundaries and nearest containing roots.
  - Relative imports resolve against each file’s package.
  - Imported names are considered submodules and package re-exports deliberately.
  - Repeated references to the same target are merged into one graph edge.
  - Missing parent packages can fall back to the nearest analyzed package.
  - It does not consult `sys.path`, execute source, or resolve against files excluded from analysis.

### Pipeline and graph storage

- **`backend/repolens/pipeline/__init__.py`**: Public pipeline exports.
- **`backend/repolens/pipeline/runner.py`**:
  - `PipelineAnalysisRunner` owns the queued/running/failed/cancelled lifecycle.
  - It resolves refs, downloads snapshots, filters, parses, classifies imports, builds embeddings, stores, and marks completion.
  - Work runs in background threads, not in the FastAPI event loop.
  - Cancel requests stop work at the next stage and cannot be overwritten by a late result.
  - Structured ingestion errors are preserved; unexpected exceptions become `ANALYSIS_FAILED`.
  - Temporary snapshots are removed after parsing and cleanup.
- **`backend/repolens/graph/__init__.py`**: Public graph package exports.
- **`backend/repolens/graph/ports.py`**: `GraphStore` and graph-facing protocols decouple FastAPI and search from SQLite specifics.
- **`backend/repolens/graph/models.py`**:
  - Defines graph records for symbols, imports, comments, members, files, embeddings, analysis metadata, module groups, nodes, edges, and file details.
  - Literal types correspond to database `CHECK` constraints.
- **`backend/repolens/graph/schema.py`**:
  - Builds strict SQLite tables and indices.
  - Stores analyses, files, symbols, imports, comments, class members, embeddings, AI summaries/overviews, and AI usage.
  - Uses cascading foreign keys and `SCHEMA_VERSION = 8`.
  - Checks schema compatibility at startup and rebuilds obsolete or incompatible database layouts.
  - Designed for a 24-hour cache, not permanent source storage or general-purpose migrations.
- **`backend/repolens/graph/store.py`**:
  - `SqliteGraphStore` performs save/load/query operations and cache eviction.
  - It converts graph records to REST-neutral data and search documents.
  - It builds and queries local embeddings, with chunk and cancellation handling.
  - It stores only derived information and not full repository source.
  - It provides structured `AnalysisNotFound`, `AnalysisExpired`, `AnalysisNotReady`, and file-not-found errors.
- **`backend/repolens/graph/endpoints.py`**:
  - Serializes graph, file detail, symbols, import lists, reverse imports, and pinned GitHub source URLs.
  - Validates analysis IDs before database access.
  - Supports conditional HTTP response caching and cache validation.

### Onboarding and search

- **`backend/repolens/onboarding/__init__.py`**: Public onboarding exports.
- **`backend/repolens/onboarding/service.py`**:
  - `OverviewService` builds entry points, core files, package architecture, feature areas, categories, and a reading tour.
  - Uses PageRank-style centrality and dependency structure rather than file size alone.
  - Adds static summaries, category information, package layers, cycle indicators, and tour ordering.
  - Accepts cached AI descriptions as overlays but clearly marks AI-generated text as such.
- **`backend/repolens/search/__init__.py`**: Public search exports.
- **`backend/repolens/search/models.py`**: `SearchDocument`, `MatchEvidence`, `RankedFile`, and `SearchPage` define language-neutral search inputs and responses.
- **`backend/repolens/search/ports.py`**: `SearchIndex` hides whether search documents and vectors come from SQLite or an injected test implementation.
- **`backend/repolens/search/service.py`**:
  - Validates queries and pagination.
  - Matches distinct case-insensitive words in paths, symbols, members, imports, docstrings, comments, and semantic chunks.
  - Uses field weights and reciprocal-rank fusion to combine keyword and semantic ranking.
  - Applies weak-match filtering.
  - Builds dependency-aware reading order and deterministic tie-breaking.
  - Recommends test files that import an edit target.
- **`backend/repolens/search/embedding.py`**:
  - Uses `BAAI/bge-small-en-v1.5` through FastEmbed/ONNX Runtime.
  - Defines chunking and cosine scoring.
  - Supports an injected/hash embedder for fast deterministic tests.
  - Batches vectors, limits chunks, uses CPU-aware thread settings, and returns semantic statuses for disabled, empty, over-budget, failed, or complete indexing.

### API and server package

- **`backend/repolens/api/__init__.py`**: Public API package marker/exports.
- **`backend/repolens/api/app.py`**:
  - `create_app()` wires store, runner, analysis routes, graph routes, search, health, and optional AI routes.
  - Defines Pydantic request/response models matching the frontend contract.
  - Normalizes URL and ref input and checks cache reuse before starting work.
  - Converts every route failure to `{code, message, hint}` JSON.
  - Adds cache/expiry behavior and merges verified AI summaries into onboarding responses.
- **`backend/repolens/api/search.py`**:
  - Installs the search router with custom validation and pagination.
  - Maps search and analysis availability errors to API contract responses.
- **`backend/repolens/api/server.py`**:
  - Production ASGI server used by Docker.
  - Mounts API routes under `/api`.
  - Serves `frontend/dist` for `/` and client-side routes.
  - Uses immutable caching for fingerprinted assets and `no-cache` for `index.html`.
  - Reads SQLite, frontend, CORS, and forwarded-proxy settings from the environment.
  - Runs as a non-root container user and trusts proxy headers for public-host IP limits.

### Optional AI package: `backend/repolens/ai/`

- **`__init__.py`**: Public AI package exports.
- **`config.py`**: Loads and validates AI settings, prices, retries, timeout, concurrency, and limits. AI is inactive unless enabled and equipped with a key.
- **`models.py`**: Pydantic models for verified summary fields, evidence, context symbols/imports, provider usage, and provider results.
- **`prompts.py`**: Builds trusted instructions and numbered, fenced source input. It keeps repository source in an untrusted block and uses source hashes to prevent source/prompt confusion.
- **`provider.py`**: Defines provider protocol, strict structured-output schema, OpenAI Responses API request construction, result parsing, usage, timeout, and SDK error handling.
- **`context.py`**: Builds bounded file context by definition boundaries, preserving line numbers and avoiding oversized source where possible.
- **`validation.py`**: Validates symbols, dependencies, evidence ranges, code names, side-effect claims, source coverage, and strict schema compliance. Rejected answers get one repair attempt.
- **`source.py`**: Downloads individual source files from pinned `raw.githubusercontent.com` URLs. It allowlists hosts, validates repository paths and UTF-8, rejects mismatched commits, and applies size limits.
- **`limits.py`**: Implements shared concurrency gates and a sliding-window per-client hourly limiter.
- **`service.py`**: `CodeSummaryService` coordinates cache lookup, source fetch/verification, prompt generation, provider calls, validation, repair, caching, usage accounting, and cooldowns.
- **`errors.py`**: Typed AI/provider/source/limit/validation exceptions that map to stable HTTP codes.
- **`endpoints.py`**: FastAPI models and routes for AI status, cached/generated file summaries, and regeneration.
- **`search_models.py`**: Models for AI search-overview steps and context.
- **`search_context.py`**: Normalizes search queries and assembles bounded context from top search results, imports, symbols, docstrings, and cached verified summaries.
- **`search_prompts.py`**: Builds the strict prompt for a search overview.
- **`search_provider.py`**: Provider protocol and OpenAI structured-output implementation for search overviews.
- **`search_validation.py`**: Ensures every recommendation is a listed result and every backticked name is a listed path or symbol.
- **`search_service.py`**: Coordinates search overview cache keys, model calls, usage/limits, and verified responses.

### Repository-level operation files

- **`backend/pyproject.toml`**: Defines Python 3.11+ support, backend dependencies, locked resolution date, pytest import path, test markers, and the fact that uv does not package the source project.
- **`backend/uv.lock`**: Reproducible locked dependency graph.
- **`backend/requirements.txt` / `backend/requirements-dev.txt`**: Exported runtime/development dependency snapshots. They must remain in sync with the uv lockfile.
- **`backend/.env.example`**: Documented backend and optional AI environment settings.
- **`backend/README.md`**: Deep backend architecture, API, database, search, AI, tests, and benchmark documentation.
- **`backend/examples/full_api_demo.py`**: Demonstrates a complete backend API flow.
- **`backend/examples/search_demo.py`**: Demonstrates search service usage.
- **`backend/tools/style_lint.py`**: Standalone backend style checks used by tests.
- **`backend/benchmarks/*.py`**: Search precision, import classification, memory, AI summary, AI search overview, and external-repository evaluations. See the Testing section for details.

## 2. Docs

### Main documentation

- **`README.md`**: Project overview, product screenshots, Docker quick start, system requirements, AI feature overview, use cases, development links, contributing, and issue template.
- **`REPOLENS_USER_GUIDE.md`**: Beginner-facing walkthrough. It explains Docker setup, GitHub tokens, optional AI key setup, repository analysis, the map, search, reading order, file detail, limitations, and troubleshooting.
- **`TESTING.md`**: Full backend/frontend testing guide, setup commands, test conventions, fixtures, fake external services, benchmark policy, pull-request checklist, and CI-executed commands.
- **`coding-guidelines.md`**: Python Google-style and TypeScript Google-style conventions, plus links to ESLint and Prettier.
- **`docs/DEVELOPERS.md`**: The primary contributor architecture guide. It includes request flow, layout, setup, tests, benchmarks, SQLite schema, adding analyzers/hosts, CI/CD, assumptions, use cases, and documentation links.
- **`docs/system-requirements.md`**: CPU/RAM requirements, embedding and concurrency configuration, resource measurements, and map-rendering limits. It explains why batch size and thread count were changed and documents tradeoffs.
- **`docs/Living-Doc.md`**: Historical team and milestone specification. It records the original product goal, prior art, team roles, features, test plan, stretch goals, use cases, and evaluation plan.
- **`docs/superpowers/specs/2026-11-23-ai-file-overview-integration-design.md`**: Point-in-time design specification for integrating AI file summaries, including API shape and verification intent.
- **`docs/superpowers/plans/2026-11-23-ai-file-overview-integration.md`**: Implementation plan for the AI file-overview feature.
- **`backend/README.md`**: Backend implementation reference, covering every major subsystem, API contracts, schema, cache behavior, search ranking, AI, and testing.
- **`backend/benchmarks/README.md`**: Benchmark methodology, commands, measured precision, external-repository checks, and rules for updating recorded measurements.
- **`backend/tests/fixtures/*/README.md`**: Human-readable descriptions of fixture repository cases and expected behaviors.
- **`frontend/README.md`**: Frontend requirements, commands, layout, API/mock modes, routes, style rules, and CI.

### Visual and environment documentation

- **`docs/images/index.png`**: Landing-page screenshot used in the root README.
- **`docs/images/search.png`**: Search/dependency-map screenshot used in the root README.
- **`docs/images/readinglist.png`**: Reading-list screenshot used in longer product documentation.
- **`backend/.env.example`**: Backend and AI environment template. It emphasizes that `.env` is not loaded as source code and secrets must not be committed.
- **`frontend/.env.example`**: Frontend API mode and API base/proxy settings template.
- **`compose.yaml`**: Documents and configures the one-container Docker deployment, persistent `/data` volume, image pull/build behavior, resource variables, and optional AI variables.
- **`Dockerfile`**: Build documentation embodied as stages for frontend build, backend dependencies, tests, and non-root runtime.
- **`.python-version`**: Pinned Python used by local uv and Docker/CI.
- **`.nvmrc`**: Pinned Node major used by frontend development and CI.
- **`.dockerignore`**: Controls which host files enter Docker build contexts.

### CI documentation and workflows

- **`.github/workflows/backend.yml`**: Backend CI; lock/requirements verification, pinned-Python suite, Python 3.11/3.14 compatibility, and separate end-to-end job.
- **`.github/workflows/frontend.yml`**: Frontend CI; npm install, lint, formatting, typecheck, Vitest, and build.
- **`.github/workflows/release.yml`**: Builds/tests/publishes one runtime image to GHCR and optionally redeploys a demo; smoke-tests `/`, client routes, `/api/health`, contract responses, and non-root storage.

### Documentation choices

- **Keep contract docs executable**. API shapes and limits are checked by backend contract tests and mirrored in frontend types.
- **Never use model output to rewrite fixture expectations**. Hand-written fixtures are the ground truth, especially for e2e and AI evaluation.
- **Separate setup, architecture, testing, and use**. README is a landing page, DEVELOPERS is architecture, TESTING is verification, the user guide is user-facing, and the backend/frontend READMEs cover package-specific details.
- **Document resource tradeoffs**. Requirements come from benchmarks instead of hidden assumptions.
- **Document historical design**. The Living Document explains why the project exists and records a plan whose implementation now exceeds parts of its MVP scope.

## 3. Testing

### Testing architecture

- **Backend** uses pytest, typed fixture functions, plain `assert`, HTTPX/FastAPI test clients, hand-written repository fixtures, and dependency injection for external GitHub/OpenAI calls.
- **Frontend** uses Vitest in jsdom, React Testing Library, user-event, jest-dom, a forced mock API, and a shared app renderer.
- **Backend CI** runs unit/integration tests on pinned and compatible Python versions and runs the full pipeline separately as an `e2e` test.
- **Frontend CI** runs lint, formatting, typecheck, component/unit tests, and production build.
- **Benchmarks** are separate from pass/fail unit tests: they measure precision, memory, import classification, and AI output against labeled fixtures.

### Backend test setup and support

- **`backend/tests/conftest.py`**: Shared pytest fixtures. It supplies graph/search services, temporary stores, fake GitHub transports, sample repositories, and environment isolation.
- **`backend/tests/ai_fixture.py`**: AI test fixture builders, fake providers, request data, and summary/overview setup.
- **`backend/tests/analysis_fixture.py`**: Helpers for creating and analyzing the small analysis repository fixture.
- **`backend/tests/search_fixture.py`**: In-memory search/embedding/graph fixtures.
- **`backend/tests/test_style_lint.py`**: Loads the backend style-lint tool and checks repository style requirements.
- **`backend/tools/style_lint.py`**: The implementation of backend style rules used by tests.

### Backend test files

- **`test_ingestion_urls.py`**: URL parsing, GitHub `.git`/tree/commit forms, unknown hosts, normalization, commit SHA validation, and archive URL allowlists.
- **`test_ingestion_resolver.py`**: Branch/tag/default-ref resolution, API status handling, redirects, credentials, missing refs, and rate limits.
- **`test_ingestion_fetcher.py`**: Archive transport, redirects, status codes, size bounds, and network error conversion.
- **`test_ingestion_archive.py`**: Safe ZIP extraction, traversal/absolute-path rejection, symlinks and special entries, common-prefix stripping, and partial cleanup.
- **`test_ingestion_source.py`**: GitHubSource orchestration and snapshot behavior.
- **`test_ingestion_filter.py`**: Vendored/generated/cache exclusions, source caps, unsupported files, and exclusion reporting.
- **`test_analysis_service.py`**: Analyzer registration, repository walking, unsupported paths, and per-file failures.
- **`test_python_analyzer.py`**: Python AST extraction, nested imports, module/control-flow symbols, class/method members, comments/docstrings, and malformed/UTF-8 errors.
- **`test_python_prose_and_members.py`**: Search-relevant prose and class/member extraction edge cases.
- **`test_analysis_filtering.py`**: Interaction between ingestion filtering and analyzer limits.
- **`test_analysis_mini_repo.py`**: End-to-end behavior on the small analysis fixture.
- **`test_import_classifier.py`** / **`test_import_classification.py`**: Absolute/relative imports, src layouts, monorepos, namespaces, re-exports, collisions, stubs, external packages, and the 85 labeled classification references.
- **`test_schema_types.py`**: Graph enum/Literal values and schema constraints.
- **`test_graph_store.py`**: Save/load, cache lookup, expiry, eviction, strict tables, vectors, cascade deletes, and graph detail queries.
- **`test_graph_validation.py`**: Invalid graph values and database constraint behavior.
- **`test_graph_endpoints.py`**: Graph/file-detail serialization, source URLs, conditional responses, and route validation.
- **`test_graph_search_integration.py`**: SQLite graph records as search documents.
- **`test_analysis_graph_integration.py`**: Neutral analysis records become correct graph records and counts.
- **`test_onboarding_service.py`**: Entry points, core files, PageRank/layers, areas, tours, categories, cycles, and static/AI description overlays.
- **`test_search_service.py`**: Ranking, evidence, stop words, pagination, dependencies, reading order, and intent.
- **`test_search_scoring.py`**: Keyword weights and score behavior.
- **`test_search_prose_and_members.py`**: Matches in docstrings/comments/class members.
- **`test_search_api.py`**: Search route shape, query limits, pagination, availability, and error contracts.
- **`test_search_mini_repo.py`**: Search behavior on the labeled mini repository.
- **`test_search_precision.py`**: Recorded precision values and non-regression gates.
- **`test_pipeline_runner.py`**: Pipeline stages, cache reuse, cancellation, semantic fallback, cleanup, and error propagation.
- **`test_api_contract.py`**: Shared REST response shapes, validation, route IDs, and error contracts.
- **`test_server.py`**: Production mounting, static assets, SPA fallback, health, CORS, and environment configuration.
- **`test_cpu_resources.py`** / **`test_resource_limits.py`** / **`test_memory_bounds.py`**: CPU/embedding thread limits and memory/chunk controls.
- **`test_ai_config.py`**: AI environment parsing, default-off behavior, invalid values, and key secrecy.
- **`test_ai_source.py`**: Raw-GitHub URL pinning, redirects, UTF-8/size checks, mismatches, and fetch errors.
- **`test_ai_context_and_prompt.py`**: Bounded context, line ranges, strict provider request shape, prompt injection separation, repair feedback, and provider parsing.
- **`test_ai_validation.py`**: Summary symbol/dependency/evidence/range/schema validation and side-effect claims.
- **`test_ai_summary_eval_regressions.py`**: Regressions for explicit refutations, delegated effects, contradiction wording, and false side effects.
- **`test_ai_api.py`**: End-to-end AI HTTP routes, cache, regeneration, concurrency, source mismatch, usage, and privacy.
- **`test_ai_client_limit.py`**: Per-IP sliding-window limits, cache exceptions, shared/different visitors, and failures.
- **`test_ai_reference_repo.py`**: AI behavior on a hand-written reference repository, including prompt injection and invalid syntax.
- **`test_ai_search_overview.py`**: Overview generation/cache/validation/shared budgets and offline benchmark execution.
- **`test_ai_overview_overlay.py`**: Cached AI onboarding descriptions replace matching static entries without changing unrelated entries.
- **`test_e2e_reference_repo.py`**: The `e2e` marked full-pipeline HTTP test. It compares the reference repo's summary, graph, file symbols/imports, and reading orders against hand-written JSON.
- **`test_e2e_reference_repo.py` plus `test_api_contract.py`**: Together catch drift across ingestion, analysis, graph storage, search, and HTTP contracts.

### Backend fixtures

- **`backend/tests/fixtures/analysis_mini_repo/`**: Small repository for AST, symbols, imports, entry markers, syntax failures, and service integration.
- **`backend/tests/fixtures/filter_mini_repo/`**: Generated/build/vendor/node_modules, oversized files, metadata, unsupported files, and valid source; its README documents the cases.
- **`backend/tests/fixtures/import_classification/`**: Seven layouts: external packages, module/directory collisions, monorepo source roots, namespace packages, re-exports, relative imports, and src layout.
- **`backend/tests/fixtures/search_mini_repo/`**: Authentication, billing, and user modules plus expected search cases/index.
- **`backend/tests/fixtures/e2e_reference/`**: A hand-written mini bookstore application used by the full pipeline. `expected.json` is edited manually and must never be regenerated from implementation output.
- **`backend/tests/fixtures/ai_reference/`**: AI source/evaluation cases including missing docs, async code, side effects, invalid syntax, prompt injection, and a large file.
- **`backend/tests/fixtures/import_classification/README.md`** and the other fixture READMEs: Explain why each fixture exists and list the scenarios.

### Backend benchmark/evaluation files

- **`backend/benchmarks/search_precision.py`**: Compares keyword, hybrid, grep, and ranked-grep precision over 20 labeled queries.
- **`backend/benchmarks/import_classification.py`**: Runs and records the import classifier across 85 hand-labeled references.
- **`backend/benchmarks/memory_profile.py`**: Profiles real repository stage times and resident/virtual memory.
- **`backend/benchmarks/ai_summary_eval.py`**: Evaluates AI summaries against hand-written fixture expectations; supports scripted and live provider runs.
- **`backend/benchmarks/ai_search_overview_eval.py`**: Evaluates AI search overviews on labeled queries.
- **`backend/benchmarks/external_search.py`**: Runs production search on pinned local repositories for independent, non-labeled smoke evidence.
- **`backend/benchmarks/labeled_queries.json`** / **`measured_precision.json`** / **`measured_classification.json`**: Hand-labeled and generated/recorded benchmark inputs/results.
- **`backend/benchmarks/__init__.py`**: Benchmark package marker.

### Frontend test setup

- **`frontend/src/test/setup.ts`**: Adds jest-dom; clears local storage and hides the first-run workspace tour; stubs `ResizeObserver`, `DOMMatrix`, `SVG.getBBox`, and any other jsdom/browser APIs required by React Flow.
- **`frontend/src/test/renderApp.tsx`**: Renders the whole app inside an API context and router at a requested path with a mock client.
- **Vitest environment**: `vite.config.ts` forces `VITE_API_MODE=mock`, jsdom, setup files, and CSS off while tests run.

### Frontend test files

- **`src/App.test.tsx`**: Landing, analysis, not-found routes, page titles, skip-link, focus movement, and app-level routing.
- **`src/pages/LandingPage.test.tsx`**: Repository input, validation, submit behavior, recent repositories, and landing/welcome state.
- **`src/pages/AnalysisPage.test.tsx`**: Polling, progress, cancel/failure states, completed workspace, and page title.
- **`src/state/analysisStore.test.ts`**: Polling, graph/file loading, selection, tree/map expansion, stale search responses, paging, expiry, re-opened workspace state, and cancellation.
- **`src/api/client.test.ts`**: HTTP methods, timeout/abort behavior, URL encoding, response parsing, and `ApiError` conversion.
- **`src/api/createApiClient.test.ts`**: HTTP/mock client selection and invalid API modes.
- **`src/api/mock/mockClient.test.ts`**: Fixture behavior, staged progress, cache/error triggers, and synthetic repository names.
- **`src/components/RepoInputForm.test.tsx`**: URL/ref validation and enabled/disabled Analyze behavior.
- **`src/components/FileExplorer.test.tsx`**: Tree rows, expanding/clicking, unparsed markers, accessibility tab stop, and keyboard interaction.
- **`src/components/FileDetailPanel.test.tsx`**: Symbols, imports/importers, source links, reading order, loading/failure states, and closing/navigation.
- **`src/components/OverviewPanel.test.tsx`**: Entry points, core files, architecture areas, categories, static/AI summary labels, and tour.
- **`src/components/ReadingList.test.tsx`**: Ranked entries, role labels, tests to run, dependencies, loading/more/failure, and selection.
- **`src/components/SearchBar.test.tsx`** / **`SearchHelp.test.tsx`**: Query validation, submission, intent, help interactions, and accessibility.
- **`src/components/SearchAiOverview.test.tsx`**: Cached/generated search overview, no-results state, model-call boundaries, and failure rendering.
- **`src/components/AiSummarySection.test.tsx`**: Disabled AI, cache hits, generation, regeneration, partial coverage, structured evidence, HTML safety, and failures.
- **`src/components/WorkspaceTour.test.tsx`** / **`WorkspaceTour.test.tsx`**: Tour steps, dismissal, and seen-state behavior.
- **`src/components/AppErrorBoundary.test.tsx`**: Recoverable error UI and nested child rendering.
- **`src/components/DependencyMap.test.tsx`**: Graph rendering, expansion/collapse, selection, layout fallback, worker behavior, and error boundaries.
- **`src/components/map/mapLayout.test.ts`**: Dagre-style layout input, module/file nodes, edges, expansion limits, and highlight neighborhoods.
- **`src/components/map/mapBudget.test.ts`**: 400-node/1,000-edge budget and safe expansion decisions.
- **`src/components/map/useMapLayout.test.tsx`**: Worker lifecycle, timeout, fallback, and layout state.
- **`src/utils/fileTree.test.ts`**: Directory construction, sorting, visible rows, ancestors, and top-level directories.
- **`src/utils/repoInput.test.ts`**: GitHub URL/ref parsing and host/repository/ref validation.
- **`src/utils/searchQuery.test.ts`**: Trim/length rules and query validation.
- **`src/utils/subgraph.test.ts`**: File neighborhood extraction and module/edge filtering.
- **`src/utils/workspaceStorage.test.ts`**: Recent repositories, expiry/dedup/cap, view-state persistence, and storage exceptions.
- **`src/utils/formatAge.test.ts`**: Human-readable age and invalid timestamps.

### Test commands and CI gates

- **Backend**: `cd backend && uv run --locked python -m pytest -m "not e2e"` mirrors normal CI; `uv run --locked python -m pytest -m e2e -v` runs the full reference pipeline; focused files and `-k` run narrower suites.
- **Backend lock check**: `uv lock --check` plus exporting requirements and `git diff --exit-code` ensure dependencies remain reproducible.
- **Frontend**: `npm test`, `npm run lint`, `npm run format:check`, `npm run typecheck`, and `npm run build`.
- **Docker**: `docker build --target test .` runs the backend suite inside the pinned production environment.
- **Benchmarks**: run only to evaluate or intentionally update a measured number; `--write` changes checked-in records and therefore requires explanation and review.
- **Pull requests**: code checks are path-triggered by GitHub Actions. Backend and frontend quality checks block merge only if branch protection marks the relevant checks required.

## 4. Frontend

### Frontend design

- **React 19 + TypeScript + Vite**: The app is a single-page application built as static assets.
- **Zustand vanilla stores**: The analysis store owns status, graph, file selection, search, polling, cache expiry, and abort controllers. React subscribes through a context hook.
- **API abstraction**: UI code depends on `ApiClient`, not `fetch`, so HTTP and mock implementations are interchangeable.
- **Independent failure recovery**: Status, graph, file, search, and AI requests retain or display partial UI state instead of blanking the whole page.
- **Abort controllers**: Polling, graph, file, and search calls are cancelled when superseded or the page/store is disposed.
- **Local persistence**: Recent repositories, selected files, expanded modules, and first-run tour/seen flags survive browser restarts where local storage is available.
- **Accessibility**: Skip links, main-content focus changes, ARIA tree rows, keyboard file-explorer support, labels/roles, and visible help states are first-class behavior.
- **Performance**: Search paging, subgraph filtering, map expansion budgets, and a layout Web Worker protect the UI from large graphs.

### Frontend entry, routing, and global setup

- **`frontend/src/main.tsx`**: Creates the API client, React root, strict-mode app, browser router, and API context.
- **`frontend/src/App.tsx`**: Declares `/`, `/analysis/:analysisId`, and not-found routes. It also moves focus after navigation and wraps routes in the app error boundary.
- **`frontend/src/index.css`**: Global variables, reset/layout rules, shared form/buttons, and base page styles.
- **`frontend/src/vite-env.d.ts`**: Vite/client environment typings.
- **`frontend/index.html`**: Vite HTML shell containing the `#root` mount point.
- **`frontend/public/favicon.svg`**: Static favicon.

### API layer

- **`src/api/types.ts`**: Canonical TypeScript response/request types for analyses, graph, overview, file detail, search, AI status, summaries, and search overviews.
- **`src/api/client.ts`**:
  - `ApiClient` defines every backend operation.
  - `HttpApiClient` adds `/api` URLs, timeout policies, abort support, JSON parsing, and error conversion.
  - Search uses a 5-second timeout, AI summary uses 120 seconds, and ordinary operations use 10 seconds.
- **`src/api/createApiClient.ts`**: Chooses HTTP or mock mode from `VITE_API_MODE` and base URL.
- **`src/api/apiClientContext.ts`**: React context and typed `useApiClient()` hook.
- **`src/api/aiStatus.ts`**: Weak-map caches AI status per API client so components do not duplicate status requests.
- **`src/api/errors.ts`**: Known server/client error code sets and `ApiError`, including network, timeout, abort, and response-body handling.
- **`src/api/describeError.ts`**: Converts API codes into human-readable title/message/hint/retryability values for banners.
- **`src/api/mock/fixtureRepo.ts`**: Hand-written Flask-auth fixture graph and file details.
- **`src/api/mock/mockClient.ts`**:
  - In-memory staged analysis pipeline, cache/error triggers, graph/search/file responses, and optional AI responses.
  - Synthetic repository names exercise private, rate-limited, empty, no-Python, huge, crashing, cached, and expired states.

### State and persistence

- **`src/state/analysisStore.ts`**: Central Zustand vanilla store. It owns polling, cancellation, graph loading, file detail cache, search paging, stale-response protection, expiry timers, module/directory expansion, and request failure state.
- **`src/state/analysisStoreContext.ts`**: Context that supplies the typed store and a selector hook.
- **`src/state/analysisStore.test.ts`**: Exercises state behavior independently of page components.
- **`src/utils/workspaceStorage.ts`**: Saves at most six recent repositories, deduplicates URL/SHA pairs, removes expired entries, and persists selected/expanded workspace state per repository.
- **`src/utils/seenFlags.ts`**: localStorage helpers for landing-welcome and workspace-tour first-run flags.
- **`src/utils/mapKeyPreference.ts`**: Remembers whether the dependency-map legend is open.

### Pages

- **`src/pages/LandingPage.tsx`**:
  - Shows repository/ref input and optional welcome/introductions.
  - Starts analyses and navigates to `/analysis/:analysisId`.
  - Reads/writes recent repositories and landing-tour seen state.
- **`src/pages/LandingPage.css`**: Landing page layout and responsive visual treatment.
- **`src/pages/AnalysisPage.tsx`**:
  - Creates/disposes one store per analysis ID.
  - Starts polling and handles loading, failed, cancelled, completed, and expiry states.
  - Coordinates summary header, workspace, help menu, re-analyze actions, and document title.
- **`src/pages/AnalysisPage.css`**: Analysis header/body, status, action, and workspace page layout.
- **`src/pages/NotFoundPage.tsx`**: Unknown-route page with a return link.

### Workspace and major components

- **`src/components/Workspace.tsx`**:
  - Top-level completed-analysis layout.
  - Renders overview/search/workspace tabs, SearchBar, ReadingList, FileExplorer, DependencyMap, FileDetailPanel, and tour.
- **`src/components/Workspace.css`**: Workspace tab, sidebar, resizable/compact layout, and responsive styles.
- **`src/components/SummaryBar.tsx`**: Displays analyzed/excluded/unparsed counts and semantic status.
- **`src/components/SummaryBar.css`**: Summary-bar visual treatment.
- **`src/components/ProgressIndicator.tsx`**: Maps analysis stages to progress, elapsed status, and cancellation controls.
- **`src/components/ProgressIndicator.css`**: Stage progress styles.
- **`src/components/RepoInputForm.tsx`**: Controlled GitHub URL/ref fields and submit validation.
- **`src/components/RepoInputForm.css`**: Form controls and validation styles.
- **`src/components/ReanalyzeButton.tsx`**: Creates a new analysis using a previously known repository/ref.
- **`src/components/ErrorBanner.tsx`**: Displays structured API errors and optional Retry/custom actions.
- **`src/components/ErrorBanner.css`**: Error-banner presentation.
- **`src/components/AppErrorBoundary.tsx`**: React class boundary that offers a route back and catches render failures.
- **`src/components/HelpMenu.tsx`**: Global help entry and navigation to user documentation/tours.
- **`src/components/HelpMenu.css`**: Help menu/dropdown presentation.

### File exploration and detail

- **`src/components/FileExplorer.tsx`**:
  - Converts graph files to an accessible tree.
  - Supports directory expansion/collapse, file selection, unparsed markers, and tree keyboard semantics.
- **`src/components/FileExplorer.css`**: Tree indentation, row states, and unparsed/selected styles.
- **`src/components/FileDetailPanel.tsx`**:
  - Shows selected file path/module, symbols, internal/external/unresolved imports, reverse imports, and source link.
  - Supports reading-list next/previous navigation and optional AI summary section.
- **`src/components/FileDetailPanel.css`**: Detail panel, symbol/import, source, and reading-navigation styles.
- **`src/utils/fileTree.ts`**:
  - Builds sorted directory/file trees.
  - Produces visible ARIA-style rows for expanded directories.
  - Supplies ancestor directories and distinct top-level directories.

### Search and overview

- **`src/components/SearchBar.tsx`**: Controlled query and intent filters; delegates validation/submission to the store.
- **`src/components/SearchBar.css`**: Search input/filter layout.
- **`src/components/SearchHelp.tsx`**: Explains search scope and intent choices.
- **`src/components/SearchHelp.css`**: Help popover/content styles.
- **`src/components/ReadingList.tsx`**:
  - Displays ranked files, match reasons, Read first/Edit here/Test to run roles, paging, empty/error states, and AI overview.
  - File selection/highlighting is shared with the rest of the workspace.
- **`src/components/ReadingList.css`**: Reading-list cards, roles, reasons, and loading states.
- **`src/components/OverviewPanel.tsx`**: Entry/core files, package architecture, feature areas, categories, tour, and static/AI labels.
- **`src/components/OverviewPanel.css`**: Overview/architecture presentation.
- **`src/components/SearchAiOverview.tsx`**:
  - Loads AI status and cached overview.
  - Generates a verified overview on explicit click.
  - Keeps search results usable while generation is pending.
- **`src/components/SearchAiOverview.css`**: Search-overview panel styles.
- **`src/utils/searchQuery.ts`**: Trims queries and enforces the 200-character contract.

### AI summary components

- **`src/components/AiSummarySection.tsx`**: Per-file AI status/cache/generation UI, accuracy notice, generation/regeneration controls, and error handling.
- **`src/components/AiSummaryContent.tsx`**: Renders plain-text AI summary content and safely converts inline code syntax to React text/markup.
- **`src/components/AiSummaryDetails.tsx`**: Expandable responsibilities, key symbols, dependencies, side effects, uncertainties, evidence, coverage, and provenance.

### Dependency map

- **`src/components/map/DependencyMap.tsx`**:
  - React Flow host for module/file nodes and import edges.
  - Honors selected-file neighborhoods, expanded modules, collapse-all, map legend, and large-map fallback.
  - Dispatches layout work to a Web Worker and provides map-level error handling.
- **`src/components/map/DependencyMap.css`**: React Flow canvas, controls, node, edge, selection, and fallback styles.
- **`src/components/map/MapNodes.tsx`**: Custom module, file, and module-group node renderers.
- **`src/components/map/MapKey.tsx`**: Legend for node/edge meaning.
- **`src/components/map/ListFallback.tsx`**: Scrollable file-list fallback for maps too large to lay out.
- **`src/components/map/ListFallback.css`**: Fallback list layout.
- **`src/components/map/MapErrorBoundary.tsx`**: Keeps map errors from blanking the workspace.
- **`src/components/map/mapActions.ts`**: React context for map actions such as toggling modules and selecting files.
- **`src/components/map/mapLayout.ts`**:
  - Converts graph records into module/file/group nodes and edges.
  - Applies expansion limits and Dagre layout.
  - Builds highlighted neighborhoods and a 300-file rendering cap.
- **`src/components/map/mapLayout.worker.ts`**: Web Worker message protocol for off-main-thread layouts.
- **`src/components/map/useMapLayout.ts`**: Worker lifecycle, timeout, and layout state hook.
- **`src/components/map/mapBudget.ts`**: Pre-layout budget calculation for at most 400 boxes/1,000 edges and module expansion decisions.
- **`src/utils/subgraph.ts`**: Extracts one file's import/importer neighborhood and filters graph modules/edges.
- **`src/utils/fileTree.ts`**: Shared file/folder model used by the explorer and map-related state.

### Tours and utilities

- **`src/components/WorkspaceTour.tsx`**: Step-by-step workspace help overlay and step navigation.
- **`src/components/WorkspaceTour.css`**: Tour presentation.
- **`src/utils/useDocumentTitle.ts`**: Sets or restores the browser document title.
- **`src/utils/formatAge.ts`**: Converts ISO timestamps to readable cache age and handles invalid dates.
- **`src/utils/repoInput.ts`**: GitHub URL and ref parsing shared by landing UI and tests.

### Frontend configuration and build files

- **`frontend/package.json`**: React/Vite/Zustand/Dagre/React Flow dependencies and scripts for dev, test, lint, formatting, typecheck, preview, and build.
- **`frontend/package-lock.json`**: Exact npm dependency graph.
- **`frontend/vite.config.ts`**: React plugin, API proxy, test environment, mock-mode forcing, jsdom setup, and CSS behavior.
- **`frontend/tsconfig.json`** / **`tsconfig.app.json`** / **`tsconfig.node.json`**: TypeScript project references and app/tooling compiler settings.
- **`frontend/eslint.config.js`**: Named-export/import/no-`any`/hooks/react-refresh and style rules.
- **`frontend/.prettierrc.json`** / **`.prettierignore`**: Formatting policy and ignored generated/output paths.
- **`frontend/.env.example`**: API mode, base URL, and Vite proxy target examples.
- **`frontend/.gitattributes`**: Repository line-ending/attributes configuration.
- **`frontend/README.md`**: Frontend-specific setup and commands.

### Important frontend design choices

- **Tests do not use the real backend**. Vitest forces mock mode so component behavior remains deterministic and network-independent.
- **Mock and real clients share one interface**. UI behavior is not specialized to mock data or HTTP details.
- **Late responses are protected**. New searches abort or ignore older responses, so stale results cannot overwrite current state.
- **Selection and search remain separate**. Clicking a file updates detail state; searching updates reading-list state and map highlighting.
- **Cache expiry is enforced locally and remotely**. The store schedules a local expiry timer and also recognizes `ANALYSIS_EXPIRED` responses.
- **The large-map fallback is progressive**. Modules start collapsed, expensive modules need to fit a budget, and a worker timeout becomes a file list instead of freezing the browser.
- **AI UI is layered over static results**. AI is not required for graph, overview, search, or file detail. Cache misses wait for an explicit click and errors never replace the static workspace.
