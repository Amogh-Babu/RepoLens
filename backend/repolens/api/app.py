"""FastAPI application matching the RepoLens frontend API contract."""

import hashlib
import logging
import re
from collections.abc import Mapping, Sequence
from typing import Any, Literal, Protocol
from urllib.parse import urlparse
import uuid

from fastapi import APIRouter, FastAPI, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel

from repolens.ai import (
    AiConfig,
    CodeSummaryService,
    SearchOverviewService,
    create_ai_router,
    load_ai_config,
)
from repolens.graph.endpoints import (
    AnalysisIdPath,
    DependencyGraphResponse,
    FileDetailResponse,
    cached_json_response,
    create_graph_router,
)
from repolens.graph.models import (
    AnalysisRecord,
    AnalysisStage,
    SemanticStatus,
    AnalysisStatus,
)
from repolens.graph.store import (
    GraphStoreError,
    SqliteGraphStore,
    normalize_repo_url,
)
from repolens.ingestion import IngestionError
from repolens.onboarding import OverviewService
from repolens.pipeline import PipelineAnalysisRunner
from repolens.search import (
    AnalysisUnavailableError,
    PaginationValidationError,
    QueryValidationError,
    SearchService,
)
from repolens.resources import ResourceLimits, create_embedder
from repolens.search.service import SearchIntent


_LOGGER = logging.getLogger(__name__)

_GITHUB_PATH_RE = re.compile(r"^/([^/\s]+)/([^/\s]+)/?$")
_FULL_SHA_RE = re.compile(r"^[0-9a-f]{40}$", re.IGNORECASE)

FrontendMatchKind = Literal[
    "filename", "symbol", "import", "comment", "semantic"
]

# The contract keeps four match kinds: a method or class attribute is shown
# as a symbol, and a docstring as a comment.
_FRONTEND_MATCH_KINDS: dict[str, FrontendMatchKind] = {
    "filename": "filename",
    "symbol": "symbol",
    "member": "symbol",
    "reference": "import",
    "docstring": "comment",
    "comment": "comment",
    "semantic": "semantic",
}

# Characters of prose shown around the first matched term in search evidence.
_SNIPPET_LENGTH = 120


def _prose_snippet(text: str, terms: tuple[str, ...]) -> str:
    """Return a one-line excerpt of `text` around the first matched term."""
    flattened = " ".join(text.split())
    if len(flattened) <= _SNIPPET_LENGTH:
        return flattened
    folded = flattened.casefold()
    hits = [folded.find(term) for term in terms if folded.find(term) >= 0]
    first = min(hits) if hits else 0
    start = max(
        0, min(first - _SNIPPET_LENGTH // 3, len(flattened) - _SNIPPET_LENGTH)
    )
    end = start + _SNIPPET_LENGTH
    excerpt = flattened[start:end].strip()
    prefix = "\u2026" if start > 0 else ""
    suffix = "\u2026" if end < len(flattened) else ""
    return f"{prefix}{excerpt}{suffix}"


class ApiErrorBodyResponse(BaseModel):
    """Represent ApiErrorBodyResponse."""

    code: str
    message: str
    hint: str | None = None


class StartAnalysisRequestModel(BaseModel):
    """Represent StartAnalysisRequestModel."""

    url: str
    ref: str | None = None


class StartAnalysisResponseModel(BaseModel):
    """Represent StartAnalysisResponseModel."""

    analysisId: str
    sha: str
    status: AnalysisStatus


class AnalysisSummaryResponse(BaseModel):
    """Represent AnalysisSummaryResponse."""

    filesAnalyzed: int
    filesExcluded: int
    filesUnparsed: int


class SemanticSearchResponse(BaseModel):
    """Represent SemanticSearchResponse."""

    status: SemanticStatus
    chunks: int


class AnalysisResponse(BaseModel):
    """Represent AnalysisResponse."""

    analysisId: str
    repoUrl: str
    ref: str | None
    sha: str
    status: AnalysisStatus
    stage: AnalysisStage | None
    summary: AnalysisSummaryResponse | None
    fromCache: bool
    createdAt: str
    expiresAt: str
    error: ApiErrorBodyResponse | None
    # Completed analyses only: whether search can match by meaning, or is
    # keyword-only and why.
    semanticSearch: SemanticSearchResponse | None = None


class SearchMatchResponse(BaseModel):
    """Represent SearchMatchResponse."""

    kind: FrontendMatchKind
    text: str
    line: int | None
    value: str
    matchedTerms: list[str]


class RankedFileContractResponse(BaseModel):
    """Represent RankedFileContractResponse."""

    position: int
    path: str
    score: float
    reason: str
    orderReason: str
    role: Literal["prerequisite", "edit", "test"] | None
    matches: list[SearchMatchResponse]


class SearchContractResponse(BaseModel):
    """Represent SearchContractResponse."""

    query: str
    total: int
    offset: int
    limit: int
    hasMore: bool
    results: list[RankedFileContractResponse]
    matchedPaths: list[str]
    testRecommendations: list[str]
    # Anything but "complete" means these results are keyword-only.
    semanticStatus: SemanticStatus | None = None


class OverviewFileResponse(BaseModel):
    """Represent OverviewFileResponse."""

    path: str
    reason: str
    summary: str
    score: float | None = None
    summarySource: Literal["static", "ai"] = "static"


class OverviewPackageResponse(BaseModel):
    """Represent OverviewPackageResponse."""

    id: str
    name: str
    fileCount: int
    layer: int
    cyclic: bool


class OverviewArchitectureEdgeResponse(BaseModel):
    """Represent OverviewArchitectureEdgeResponse."""

    source: str
    target: str
    count: int


class OverviewLayerResponse(BaseModel):
    """Represent OverviewLayerResponse."""

    depth: int
    name: str
    packages: list[str]


class OverviewArchitectureResponse(BaseModel):
    """Represent OverviewArchitectureResponse."""

    packages: list[OverviewPackageResponse]
    edges: list[OverviewArchitectureEdgeResponse]
    layers: list[OverviewLayerResponse]
    hasCycles: bool


class OverviewAreaResponse(BaseModel):
    """Represent OverviewAreaResponse."""

    id: str
    name: str
    files: list[str]
    summary: str


class OverviewCategoryResponse(BaseModel):
    """Represent OverviewCategoryResponse."""

    path: str
    category: str


class RepositoryOverviewResponse(BaseModel):
    """Represent RepositoryOverviewResponse."""

    entryPoints: list[OverviewFileResponse]
    coreFiles: list[OverviewFileResponse]
    architecture: OverviewArchitectureResponse
    areas: list[OverviewAreaResponse]
    tour: list[OverviewFileResponse]
    categories: list[OverviewCategoryResponse]


class AnalysisRunner(Protocol):
    """Protocol for starting or resolving a repository analysis."""

    def start(
        self,
        store: SqliteGraphStore,
        repo_url: str,
        ref: str | None,
    ) -> dict[str, Any]:
        """Start or reuse an analysis and return {analysisId, sha, status}."""
        ...


class DefaultAnalysisRunner:
    """Stub runner that reuses cached analyses or registers a queued analysis.

    It never downloads or parses anything, so its analyses stay queued. Tests
    use it to exercise the API contract offline; the server runs
    `PipelineAnalysisRunner`.
    """

    def start(
        self,
        store: SqliteGraphStore,
        repo_url: str,
        ref: str | None,
    ) -> dict[str, Any]:
        """Perform start operations."""
        clean_ref = ref.strip() if ref and ref.strip() else None
        if clean_ref and _FULL_SHA_RE.match(clean_ref):
            sha = clean_ref.lower()
        else:
            digest = hashlib.sha1(
                f"{repo_url}@{clean_ref or 'HEAD'}".encode("utf-8")
            ).hexdigest()
            sha = digest

        row, _ = store.start_or_reuse_analysis(
            repo_url,
            clean_ref,
            sha,
            initial_stage="resolving",
        )
        return {
            "analysisId": str(row["id"]),
            "sha": str(row["sha"]),
            "status": str(row["status"]),
        }


def validate_github_repo_url(raw_url: str) -> str:
    """Validate and normalize a public GitHub repository URL."""
    trimmed = raw_url.strip()
    if not trimmed:
        raise GraphStoreError(
            code="INVALID_URL",
            message="Enter a GitHub repository URL.",
            hint="Use the format https://github.com/<owner>/<repo>.",
            status_code=400,
        )

    parsed = urlparse(trimmed)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise GraphStoreError(
            code="INVALID_URL",
            message="This is not a valid repository URL.",
            hint="Use the format https://github.com/<owner>/<repo>.",
            status_code=400,
        )

    host = parsed.netloc.lower()
    if host not in ("github.com", "www.github.com"):
        raise GraphStoreError(
            code="UNSUPPORTED_HOST",
            message="Only GitHub repositories are supported.",
            hint="Use a public GitHub repository URL:\
            https://github.com/<owner>/<repo>.\
                ",
            status_code=400,
        )

    path = parsed.path.rstrip("/")
    if path.endswith(".git"):
        path = path[:-4]

    match = _GITHUB_PATH_RE.match(path)
    if match is None:
        raise GraphStoreError(
            code="INVALID_URL",
            message="This is not a GitHub repository URL.",
            hint="Use the format https://github.com/<owner>/<repo>.",
            status_code=400,
        )

    owner, repo = match.group(1), match.group(2)
    return normalize_repo_url(f"https://github.com/{owner}/{repo}")


class _ContractRoute(APIRoute):
    """Route class that converts FastAPI request validation errors into
    {code, message, hint}."""

    def get_route_handler(self):
        """Perform get route handler operations."""
        original_handler = super().get_route_handler()

        async def route_handler(request: Request):
            """Perform route handler operations."""
            try:
                return await original_handler(request)
            except RequestValidationError as exc:
                if _is_analysis_id_error(exc):
                    return _analysis_id_not_found()
                if request.url.path.endswith("/search"):
                    return _error_response(
                        422,
                        "INVALID_REQUEST",
                        "The search request contains invalid parameters.",
                        "Use a non-negative offset and a limit between 1 and\
                        100.\
                            ",
                    )
                return _error_response(
                    400,
                    "INVALID_URL",
                    "The request body is invalid.",
                    "Provide a JSON object with a valid GitHub repository URL.",
                )

        return route_handler


def _is_analysis_id_error(exc: RequestValidationError) -> bool:
    """Return whether validation failed on the `analysis_id` path parameter."""
    return any(
        tuple(error.get("loc", ()))[:2] == ("path", "analysis_id")
        for error in exc.errors()
    )


def _analysis_id_not_found() -> JSONResponse:
    """Answer a malformed analysis id the way an unknown one is answered.

    A malformed id cannot name an analysis, so to the client it is simply not
    found; the id itself is not echoed back, since it may be arbitrary input.
    """
    return _error_response(
        404,
        "ANALYSIS_NOT_FOUND",
        "That analysis was not found.",
        "Start a new analysis from the home page.",
    )


async def _contract_validation_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    """Give routes outside `_ContractRoute` the same `{code,
        message, hint}` errors."""
    if _is_analysis_id_error(exc):
        return _analysis_id_not_found()
    return _error_response(
        422,
        "INVALID_REQUEST",
        "The request contains invalid parameters.",
        "Check the request path and query parameters against the API docs.",
    )


def create_analysis_router(
    store: SqliteGraphStore,
    runner: AnalysisRunner | None = None,
    summaries: CodeSummaryService | None = None,
) -> APIRouter:
    """Create routes for starting, polling, cancelling, and
        searching analyses."""
    active_runner = runner or DefaultAnalysisRunner()
    search_service = SearchService(store)
    overview_service = OverviewService(store)
    router = APIRouter(route_class=_ContractRoute)

    @router.post(
        "/analyses",
        response_model=StartAnalysisResponseModel,
        summary="Start a new repository analysis or reuse a cached one",
    )
    def start_analysis(payload: StartAnalysisRequestModel) -> Any:
        # Analyses are only added here, so evicting first keeps the store to
        # about a day of analyses without a background sweep.
        """Perform start analysis operations."""
        store.evict_expired()
        try:
            repo_url = validate_github_repo_url(payload.url)
            return active_runner.start(store, repo_url, payload.ref)
        except (GraphStoreError, IngestionError) as exc:
            return JSONResponse(
                status_code=exc.status_code,
                content=exc.to_dict(),
            )

    @router.get(
        "/analyses/{analysis_id}",
        response_model=AnalysisResponse,
        summary="Get the status, stage, and summary of an analysis",
    )
    def get_analysis(analysis_id: AnalysisIdPath) -> Any:
        """Perform get analysis operations."""
        try:
            return store.get_analysis(analysis_id)
        except GraphStoreError as exc:
            return JSONResponse(
                status_code=exc.status_code,
                content=exc.to_dict(),
            )

    @router.delete(
        "/analyses/{analysis_id}",
        status_code=204,
        summary="Cancel a queued or running analysis",
    )
    def cancel_analysis(analysis_id: AnalysisIdPath) -> Response:
        """Perform cancel analysis operations."""
        try:
            store.cancel_analysis(analysis_id)
            return Response(status_code=204)
        except GraphStoreError as exc:
            return JSONResponse(
                status_code=exc.status_code,
                content=exc.to_dict(),
            )

    @router.get(
        "/analyses/{analysis_id}/search",
        response_model=SearchContractResponse,
        summary="Search an analyzed repository and return a ranked reading \
            list",
    )
    def search_analysis(
        analysis_id: AnalysisIdPath,
        q: str,
        offset: int = Query(default=0, ge=0),
        limit: int = Query(default=20, ge=1, le=100),
        intent: SearchIntent | None = None,
    ) -> Any:
        """Perform search analysis operations."""
        try:
            page = search_service.search(
                analysis_id, q, offset=offset, limit=limit, intent=intent
            )
        except QueryValidationError as error:
            return _error_response(
                422,
                "INVALID_QUERY",
                str(error),
                "Enter a keyword or phrase of at most 200 characters.",
            )
        except PaginationValidationError as error:
            return _error_response(
                422,
                "INVALID_PAGINATION",
                str(error),
                "Use a non-negative offset and a limit between 1 and 100.",
            )
        except GraphStoreError as exc:
            return JSONResponse(
                status_code=exc.status_code,
                content=exc.to_dict(),
            )
        except AnalysisUnavailableError:
            return _error_response(
                404,
                "ANALYSIS_UNAVAILABLE",
                "This analysis is missing or has expired.",
                "Re-analyze the repository before searching it.",
            )
        except Exception:
            _LOGGER.exception("Search failed for analysis %s", analysis_id)
            return _error_response(
                500,
                "SEARCH_FAILED",
                "The search could not be completed.",
                "Retry the search. If the problem continues, re-analyze the\
                repository.\
                    ",
            )

        results: list[dict[str, Any]] = []
        for idx, ranked in enumerate(page.results):
            line_lookup = store.get_file_match_lines(analysis_id, ranked.path)
            matches: list[dict[str, Any]] = []
            for m in ranked.matches:
                frontend_kind = _FRONTEND_MATCH_KINDS[m.kind]
                line = line_lookup.get((m.kind, m.value))
                text = (
                    _prose_snippet(m.value, m.matched_terms)
                    if frontend_kind == "comment"
                    else m.value
                )
                matches.append(
                    {
                        "kind": frontend_kind,
                        "text": text,
                        "line": line,
                        "value": m.value,
                        "matchedTerms": list(m.matched_terms),
                    }
                )
            results.append(
                {
                    "position": page.offset + idx + 1,
                    "path": ranked.path,
                    "score": ranked.score,
                    "reason": ranked.reason,
                    "orderReason": ranked.order_reason,
                    "role": ranked.role,
                    "matches": matches,
                }
            )

        return {
            "query": q.strip(),
            "total": page.total,
            "offset": page.offset,
            "limit": page.limit,
            "hasMore": page.has_more,
            "results": results,
            "matchedPaths": page.matched_paths,
            "testRecommendations": page.test_recommendations,
            "semanticStatus": page.semantic_status,
        }

    @router.get(
        "/analyses/{analysis_id}/overview",
        response_model=RepositoryOverviewResponse,
        summary="Get an onboarding overview for an analyzed repository",
    )
    def get_overview(analysis_id: AnalysisIdPath, request: Request) -> Any:
        """Perform get overview operations."""
        try:
            payload = overview_service.get_overview(analysis_id)
            if summaries is not None and summaries.active:
                _apply_cached_summaries(
                    payload, summaries.cached_summary_texts(analysis_id)
                )
        except GraphStoreError as exc:
            return JSONResponse(
                status_code=exc.status_code,
                content=exc.to_dict(),
            )
        return cached_json_response(
            request,
            payload,
            f"{analysis_id}-overview",
            cache_control="private, no-cache"
            if summaries is not None and summaries.active
            else "private, immutable",
        )

    return router


def _apply_cached_summaries(
    overview: dict[str, Any], cached: Mapping[str, str]
) -> None:
    """Overlay verified, already-cached AI text without triggering
        model calls."""
    for collection in ("entryPoints", "coreFiles", "tour"):
        for item in overview.get(collection, []):
            text = cached.get(item["path"])
            if text:
                item["summary"] = text
                item["summarySource"] = "ai"
            else:
                item["summarySource"] = "static"


class HealthResponse(BaseModel):
    """Represent HealthResponse."""

    status: Literal["ok"]


def create_health_router(store: SqliteGraphStore) -> APIRouter:
    """Create `GET /health`, which answers only when the graph store does."""
    router = APIRouter()

    @router.get(
        "/health",
        response_model=HealthResponse,
        summary="Report that the API and its graph store are up",
    )
    def health() -> Any:
        """Perform health operations."""
        try:
            store.check_health()
        except Exception:
            _LOGGER.exception("Health check failed")
            return _error_response(
                503,
                "UNHEALTHY",
                "The graph store is not responding.",
                "Check the server logs and the database volume.",
            )
        return {"status": "ok"}

    return router


def create_app(
    store: SqliteGraphStore | None = None,
    runner: AnalysisRunner | None = None,
    *,
    cors_origins: Sequence[str] = ("*",),
    summaries: CodeSummaryService | None = None,
    search_overviews: SearchOverviewService | None = None,
) -> FastAPI:
    """Create the RepoLens FastAPI application matching the frontend contract.

    `cors_origins` lists the browser origins allowed to call the API from
    another origin. The default allows any, which suits local development;
    `repolens.api.server` serves the frontend from the same origin and passes
    none, so no CORS headers are sent at all.

    `summaries` serves AI file summaries. Without one, AI summaries are off
    and every route answers as it did before they existed.

    `search_overviews` serves AI overviews of search results. Without one, it
    is built on `summaries`, so it shares their model, limits and cache.
    """
    graph_store = store if store is not None else SqliteGraphStore()
    summary_service = (
        summaries
        if summaries is not None
        else CodeSummaryService(graph_store, AiConfig())
    )

    application = FastAPI(
        title="RepoLens API",
        version="0.1.0",
        description="Architectural discovery and feature search API for Python \
            repositories.",
    )
    if cors_origins:
        application.add_middleware(
            CORSMiddleware,
            allow_origins=list(cors_origins),
            allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
            allow_headers=["*"],
        )

    application.add_exception_handler(
        RequestValidationError, _contract_validation_handler
    )
    application.state.store = graph_store
    application.include_router(create_health_router(graph_store))
    application.include_router(
        create_analysis_router(
            graph_store, runner=runner, summaries=summary_service
        )
    )
    application.include_router(
        create_ai_router(summary_service, search_overviews)
    )
    application.include_router(create_graph_router(graph_store))

    return application


def _error_response(
    status_code: int,
    code: str,
    message: str,
    hint: str | None,
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"code": code, "message": message, "hint": hint},
    )


# The server analyzes real repositories. `create_app()` without a runner keeps
# the offline stub for tests.
_LIMITS = ResourceLimits.from_environment()
_STORE = SqliteGraphStore(
    embedder=create_embedder(_LIMITS),
    max_embedding_chunks=_LIMITS.max_embedding_chunks,
)
app = create_app(
    store=_STORE,
    runner=PipelineAnalysisRunner(
        max_concurrent_analyses=_LIMITS.max_concurrent_analyses
    ),
    summaries=CodeSummaryService(_STORE, load_ai_config()),
)

_imported_names = (
    uuid,
    DependencyGraphResponse,
    FileDetailResponse,
    AnalysisRecord,
)
