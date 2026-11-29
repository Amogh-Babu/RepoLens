"""SQLite implementation of the RepoLens graph store."""

from collections import OrderedDict, defaultdict
from collections.abc import Callable, Sequence
from datetime import datetime, timezone
import functools
import json
import logging
import sqlite3
import threading
import time
from typing import Concatenate, ParamSpec, TypeVar
import uuid

import numpy as np

from repolens.graph.models import (
    AnalyzedFile,
    AnalysisErrorRecord,
    AnalysisRecord,
    AnalysisStage,
    DependencyGraph,
    ExternalImportDetail,
    FileDetail,
    FileEmbeddingRecord,
    GraphEdge,
    GraphNode,
    ImportKind,
    ImportRecord,
    InternalImportDetail,
    ModuleGroup,
    SemanticIndex,
    SemanticStatus,
    SymbolDetail,
)
from repolens.graph.schema import init_schema
from repolens.search.embedding import (
    ChunkVectors,
    Embedder,
    as_unit_vector,
    document_chunks,
)
from repolens.search.models import SearchDocument
from repolens.search.ports import AnalysisUnavailableError


_LOGGER = logging.getLogger(__name__)

DEFAULT_TTL_SECONDS = 24 * 60 * 60

# Chunks per embedder call while indexing. Cancellation is checked between
# calls, so a cancelled analysis stops within one group. The embedder batches
# further inside a group.
EMBEDDING_GROUP_SIZE = 512

# Completed analyses whose search documents and vectors stay loaded. Searching
# one analysis repeatedly is the common case; a few entries bound the memory.
SEARCH_CACHE_SIZE = 2

_ACTIVE_STATUSES = ("queued", "running")

# The most chunks one analysis embeds unless the server sets another limit.
DEFAULT_MAX_EMBEDDING_CHUNKS = 10_000
# Stored vectors are read this many rows at a time when scoring a query.
_VECTOR_FETCH_ROWS = 512

_P = ParamSpec("_P")
_R = TypeVar("_R")


class GraphStoreError(LookupError):
    """Base error raised by the graph store with structured API fields."""

    def __init__(
        self,
        code: str,
        message: str,
        hint: str | None = None,
        status_code: int = 400,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.hint = hint
        self.status_code = status_code

    def to_dict(self) -> dict[str, str | None]:
        """Serialize error into the standard {code, message, hint} shape."""
        return {
            "code": self.code,
            "message": self.message,
            "hint": self.hint,
        }


class IndexingCancelled(Exception):
    """Raised by `build_semantic_index` when its analysis stops being active."""


class AnalysisNotFoundError(GraphStoreError, AnalysisUnavailableError):
    """Raised when an analysis ID does not exist in the store."""

    def __init__(self, analysis_id: str) -> None:
        super().__init__(
            code="ANALYSIS_NOT_FOUND",
            message=f"Analysis '{analysis_id}' was not found.",
            hint="Start a new analysis from the home page.",
            status_code=404,
        )


class AnalysisExpiredError(GraphStoreError, AnalysisUnavailableError):
    """Raised when a cached analysis has passed its 24-hour TTL."""

    def __init__(self, analysis_id: str) -> None:
        super().__init__(
            code="ANALYSIS_EXPIRED",
            message=f"Analysis '{analysis_id}' has expired.",
            hint="Re-analyze the repository URL and commit.",
            status_code=410,
        )


class AnalysisNotReadyError(GraphStoreError, AnalysisUnavailableError):
    """Raised when graph, file, or search queries run before analysis
    completes."""

    def __init__(self, analysis_id: str) -> None:
        super().__init__(
            code="ANALYSIS_NOT_READY",
            message=f"Analysis '{analysis_id}' has not finished yet.",
            hint="Wait for the analysis to complete and try again.",
            status_code=409,
        )


class FileNotFoundInAnalysisError(GraphStoreError):
    """Raised when a requested file path is not part of an analysis."""

    def __init__(self, analysis_id: str, path: str) -> None:
        super().__init__(
            code="FILE_NOT_FOUND",
            message=f"File '{path}' was not found in analysis '{analysis_id}'.",
            hint="Select a file from the explorer or dependency map.",
            status_code=404,
        )


def normalize_repo_url(repo: str) -> str:
    """Normalize a GitHub repository reference to
        https://github.com/<owner>/<repo>."""
    normalized_repo = repo.strip().rstrip("/")
    if normalized_repo.endswith(".git"):
        normalized_repo = normalized_repo[:-4]
    if not normalized_repo.startswith(("http://", "https://")):
        normalized_repo = f"https://github.com/{normalized_repo.lstrip('/')}"
    return normalized_repo


def build_github_source_url(
    repo: str,
    sha: str,
    path: str,
    line: int | None = None,
) -> str:
    """Build a pinned GitHub blob URL for a file or symbol line."""
    normalized_repo = normalize_repo_url(repo)
    clean_path = path.lstrip("/")
    url = f"{normalized_repo}/blob/{sha}/{clean_path}"
    if line is not None and line > 0:
        url = f"{url}#L{line}"
    return url


def infer_module_id(path: str, explicit_module: str = "") -> str:
    """Infer a module directory ID from a file path if none is provided.

    Matches the frontend contract where root files use '.' and nested files use
    their directory path (e.g. 'app/auth').
    """
    if explicit_module.strip():
        return explicit_module.strip()
    clean = path.strip("/")
    slash_index = clean.rfind("/")
    if slash_index == -1:
        return "."
    return clean[:slash_index]


def infer_module_display_name(module_id: str) -> str:
    """Infer a human-readable module display name from a module ID."""
    cleaned = module_id.strip().strip("/")
    if cleaned in ("", ".", "(root)", "root"):
        return "(root)"
    if "/" in cleaned:
        return cleaned.rsplit("/", 1)[-1]
    if "." in cleaned:
        return cleaned.rsplit(".", 1)[-1]
    return cleaned


def infer_module_name(path: str, explicit_module: str = "") -> str:
    """Alias for infer_module_id for backward compatibility."""
    return infer_module_id(path, explicit_module)


def _search_document(file: AnalyzedFile) -> SearchDocument:
    """The fields of a parsed file that semantic indexing embeds."""
    return SearchDocument(
        path=file.path,
        symbols=tuple(symbol.name for symbol in file.symbols),
        references=tuple(imported.raw_name for imported in file.imports),
        comments=tuple(
            comment.text
            for comment in file.comments
            if comment.kind == "comment"
        ),
        members=tuple(member.qualified_name for member in file.members),
        docstrings=tuple(
            comment.text
            for comment in file.comments
            if comment.kind == "docstring"
        ),
    )


def _to_iso8601(timestamp: float) -> str:
    """Format a POSIX timestamp in seconds as an ISO-8601 UTC string."""
    return (
        datetime.fromtimestamp(timestamp, tz=timezone.utc)
        .isoformat()
        .replace("+00:00", "Z")
    )


def _locked(
    method: Callable[Concatenate["SqliteGraphStore", _P], _R],
) -> Callable[Concatenate["SqliteGraphStore", _P], _R]:
    """Run a store method while holding the store's connection lock."""

    @functools.wraps(method)
    def wrapper(
        self: "SqliteGraphStore", *args: _P.args, **kwargs: _P.kwargs
    ) -> _R:
        """Perform wrapper operations."""
        with self._lock:
            return method(self, *args, **kwargs)

    return wrapper


class SqliteGraphStore:
    """SQLite-backed store for repository dependency graphs.

    One connection is shared by request handlers and background analysis
    threads, so every public method holds a lock: a reader never sees a
    half-written analysis, and two writers never interleave transactions.
    """

    def __init__(
        self,
        db_path: str = ":memory:",
        embedder: Embedder | None = None,
        *,
        max_embedding_chunks: int = DEFAULT_MAX_EMBEDDING_CHUNKS,
    ) -> None:
        if max_embedding_chunks < 1:
            raise ValueError("max_embedding_chunks must be at least 1.")
        self._db_path = db_path
        self.embedder = embedder
        self._max_embedding_chunks = max_embedding_chunks
        self._lock = threading.RLock()
        self._waiters: dict[str, int] = {}
        # analysis id -> {"documents": [...], "vectors": ChunkVectors}
        self._search_cache: OrderedDict[str, dict[str, object]] = OrderedDict()
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        if db_path != ":memory:":
            # A file-backed store survives restarts; write-ahead logging keeps
            # it consistent if the process stops mid-write.
            self._conn.execute("PRAGMA journal_mode = WAL;")
        init_schema(self._conn)

    @_locked
    def check_health(self) -> None:
        """Raise if the database cannot answer a trivial query."""
        self._conn.execute("SELECT 1;").fetchone()

    def close(self) -> None:
        """Close the underlying SQLite connection."""
        self._conn.close()

    def build_embeddings(
        self,
        files: tuple[AnalyzedFile, ...],
        should_continue: Callable[[], bool] | None = None,
    ) -> tuple[FileEmbeddingRecord, ...]:
        """Create bounded search vectors for parsed files (see below)."""
        try:
            return self.build_semantic_index(
                files, should_continue=should_continue
            ).records
        except IndexingCancelled:
            return ()

    def build_semantic_index(
        self,
        files: tuple[AnalyzedFile, ...],
        *,
        should_continue: Callable[[], bool] | None = None,
    ) -> SemanticIndex:
        """Embed parsed files' chunks a batch at a time, within the chunk\
        budget.

        Semantic search is an extra: if there is no embedder, the repository
        needs more than `max_embedding_chunks` chunks, or the model cannot
        load (no network for its first download, a broken cache) or fails,
        no vectors are made and the returned status says why. The map,
        overview and keyword search still work.

        Runs without the store's lock, so requests are served while the model
        works. Each batch's vectors are packed to float32 as soon as they are
        made. Nothing is written here: the caller saves the records with the
        rest of the analysis in one transaction, so a cancelled or failed
        analysis leaves no vectors behind.

        Raises:
          IndexingCancelled: `should_continue` returned False between batches.
        """
        if self.embedder is None:
            return SemanticIndex(status="disabled")
        chunks = [
            (file.path, index, text)
            for file in files
            if file.parsed
            for index, text in enumerate(
                document_chunks(_search_document(file))
            )
        ]
        if not chunks:
            return SemanticIndex(status="empty")
        if len(chunks) > self._max_embedding_chunks:
            _LOGGER.warning(
                "Semantic indexing skipped: %d chunks is over the limit of %d",
                len(chunks),
                self._max_embedding_chunks,
            )
            return SemanticIndex(status="over_budget", chunk_count=len(chunks))

        model_id = self.embedder.model_id
        # The model pads a batch to its longest text, so batches of similar
        # lengths do the least padding.
        order = sorted(
            range(len(chunks)), key=lambda index: len(chunks[index][2])
        )
        packed: list[bytes] = [b""] * len(chunks)
        try:
            batch_size = getattr(
                self.embedder, "batch_size", EMBEDDING_GROUP_SIZE
            )
            for start in range(0, len(order), batch_size):
                if should_continue is not None and not should_continue():
                    raise IndexingCancelled()
                batch = order[start: start + batch_size]
                vectors = self.embedder.embed(
                    [chunks[index][2] for index in batch]
                )
                if len(vectors) != len(batch):
                    raise ValueError(
                        "The embedder returned a different number of vectors\
                        than chunks.\
                            "
                    )
                for index, vector in zip(batch, vectors, strict=True):
                    packed[index] = _pack_vector(vector)
        except IndexingCancelled:
            raise
        except Exception:
            _LOGGER.warning(
                "Semantic indexing failed; search will use keywords only",
                exc_info=True,
            )
            return SemanticIndex(status="failed", chunk_count=len(chunks))
        return SemanticIndex(
            status="complete",
            chunk_count=len(chunks),
            records=tuple(
                FileEmbeddingRecord(
                    path=path,
                    chunk_index=chunk_index,
                    text=text,
                    model=model_id,
                    vector=vector,
                )
                for (path, chunk_index, text), vector in zip(
                    chunks, packed, strict=True
                )
            ),
        )

    @_locked
    def save(self, analysis: AnalysisRecord) -> None:
        """Save an entire repository analysis in one atomic transaction."""
        now = time.time()
        created_at = analysis.created_at if analysis.created_at > 0 else now
        expires_at = (
            analysis.expires_at
            if analysis.expires_at > 0
            else created_at + DEFAULT_TTL_SECONDS
        )

        analyzed_count = analysis.counts.analyzed or len(analysis.files)
        unparsed_count = analysis.counts.unparsed or sum(
            1 for f in analysis.files if not f.parsed
        )
        excluded_count = analysis.counts.excluded
        repo_url = normalize_repo_url(analysis.repo)

        embedding_records = analysis.embeddings
        semantic_status = analysis.semantic_status
        semantic_chunks = analysis.semantic_chunks
        if embedding_records is None:
            # Convenient for tests and benchmarks; the pipeline builds the
            # index first, without holding the lock (see
            # `build_semantic_index`).
            if analysis.status == "completed":
                index = self.build_semantic_index(analysis.files)
                embedding_records = index.records
                semantic_status = index.status
                semantic_chunks = index.chunk_count
            else:
                embedding_records = ()
        elif semantic_status is None and analysis.status == "completed":
            semantic_status = "complete" if embedding_records else "empty"
        vectors_by_path: dict[str, list[FileEmbeddingRecord]] = defaultdict(
            list
        )
        for embedding in embedding_records:
            vectors_by_path[embedding.path].append(embedding)

        error_code = analysis.error.code if analysis.error else None
        error_message = analysis.error.message if analysis.error else None
        error_hint = analysis.error.hint if analysis.error else None

        with self._conn:
            self._conn.execute("PRAGMA foreign_keys = ON;")
            self._conn.execute(
                "DELETE FROM analyses WHERE id = ?;",
                (analysis.analysis_id,),
            )
            self._conn.execute(
                """
                INSERT INTO analyses (
                    id, repo, ref, sha, status, stage, from_cache,
                    created_at, expires_at,
                    analyzed_count, excluded_count, unparsed_count,
                    error_code, error_message, error_hint,
                    semantic_status, semantic_chunks
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    analysis.analysis_id,
                    repo_url,
                    analysis.ref,
                    analysis.sha,
                    analysis.status,
                    analysis.stage,
                    1 if analysis.from_cache else 0,
                    created_at,
                    expires_at,
                    analyzed_count,
                    excluded_count,
                    unparsed_count,
                    error_code,
                    error_message,
                    error_hint,
                    semantic_status,
                    semantic_chunks,
                ),
            )

            path_to_file_id: dict[str, int] = {}
            for file_rec in analysis.files:
                module_id = infer_module_id(file_rec.path, file_rec.module)
                cursor = self._conn.execute(
                    """
                    INSERT INTO files (
                        analysis_id, path, module, parsed, line_count,\
                        entry_markers
                    ) VALUES (?, ?, ?, ?, ?, ?);
                    """,
                    (
                        analysis.analysis_id,
                        file_rec.path,
                        module_id,
                        1 if file_rec.parsed else 0,
                        file_rec.line_count,
                        ",".join(file_rec.entry_markers),
                    ),
                )
                file_id = int(cursor.lastrowid)
                path_to_file_id[file_rec.path] = file_id

            for file_rec in analysis.files:
                file_id = path_to_file_id[file_rec.path]

                if file_rec.symbols:
                    self._conn.executemany(
                        """
                        INSERT INTO symbols (file_id, name, kind, line)
                        VALUES (?, ?, ?, ?);
                        """,
                        [
                            (file_id, sym.name, sym.kind, sym.line)
                            for sym in file_rec.symbols
                        ],
                    )

                if file_rec.comments:
                    self._conn.executemany(
                        """
                        INSERT INTO comments (file_id, line, text, kind)
                        VALUES (?, ?, ?, ?);
                        """,
                        [
                            (file_id, com.line, com.text, com.kind)
                            for com in file_rec.comments
                        ],
                    )

                if file_rec.members:
                    self._conn.executemany(
                        """
                        INSERT INTO members (file_id, owner, name, kind, line)
                        VALUES (?, ?, ?, ?, ?);
                        """,
                        [
                            (file_id, mem.owner, mem.name, mem.kind, mem.line)
                            for mem in file_rec.members
                        ],
                    )

                if file_rec.parsed and file_rec.imports:
                    import_rows = []
                    for imp in file_rec.imports:
                        target_file_id = (
                            path_to_file_id.get(imp.target_path)
                            if imp.kind == "internal" and imp.target_path
                            else None
                        )
                        import_rows.append(
                            (
                                file_id,
                                imp.raw_name,
                                imp.kind,
                                target_file_id,
                                imp.target_package,
                            )
                        )
                    self._conn.executemany(
                        """
                        INSERT INTO imports (
                            file_id, raw_name, kind, target_file_id,\
                            target_package
                        ) VALUES (?, ?, ?, ?, ?);
                        """,
                        import_rows,
                    )

                file_vectors = vectors_by_path.get(file_rec.path, [])
                if file_vectors:
                    self._conn.executemany(
                        """INSERT INTO embeddings
                           (file_id, chunk_index, chunk_text, model, vector)
                           VALUES (?, ?, ?, ?, ?);""",
                        [
                            (
                                file_id,
                                chunk_index,
                                text,
                                embedding.model,
                                vector,
                            )
                            for embedding in file_vectors
                            for chunk_index, text, vector in (
                                (
                                    embedding.chunk_index,
                                    embedding.text,
                                    embedding.vector,
                                ),
                            )
                        ],
                    )

        self._search_cache.pop(analysis.analysis_id, None)
        if analysis.status in _ACTIVE_STATUSES:
            self._waiters[analysis.analysis_id] = 1
        else:
            self._waiters.pop(analysis.analysis_id, None)

    @_locked
    def find_cached_analysis(
        self,
        repo: str,
        sha: str,
        now: float | None = None,
    ) -> sqlite3.Row | None:
        """Find a completed, non-expired analysis row for (repo, sha)."""
        cutoff = now if now is not None else time.time()
        repo_url = normalize_repo_url(repo)
        return self._conn.execute(
            """
            SELECT * FROM analyses
            WHERE repo = ? AND sha = ? AND status = 'completed' AND expires_at\
            > ?
            ORDER BY created_at DESC
            LIMIT 1;
            """,
            (repo_url, sha, cutoff),
        ).fetchone()

    @_locked
    def reuse_cached_analysis(
        self,
        repo: str,
        sha: str,
        now: float | None = None,
    ) -> sqlite3.Row | None:
        """Find a cached analysis for (repo, sha) and mark it served from cache.

        Returns None when there is no completed, non-expired analysis. Its
        expiry is not extended, so a reused analysis still expires 24 hours
        after it was first run.
        """
        row = self.find_cached_analysis(repo, sha, now=now)
        if row is None:
            return None
        with self._conn:
            self._conn.execute(
                "UPDATE analyses SET from_cache = 1 WHERE id = ?;",
                (row["id"],),
            )
        return row

    @_locked
    def start_or_reuse_analysis(
        self,
        repo: str,
        ref: str | None,
        sha: str,
        *,
        initial_stage: AnalysisStage = "downloading",
        now: float | None = None,
    ) -> tuple[sqlite3.Row, bool]:
        """Reuse a completed or in-flight analysis for (repo, sha), or queue\
        one.

        Returns `(row, created)` where `created` is True only when a new
        `'queued'` analysis row was inserted.
        """
        cutoff = now if now is not None else time.time()
        repo_url = normalize_repo_url(repo)
        existing = self._conn.execute(
            """
            SELECT * FROM analyses
            WHERE repo = ? AND sha = ?
              AND status IN ('completed', 'running', 'queued')
              AND expires_at > ?
            ORDER BY CASE status WHEN 'completed' THEN 0 WHEN 'running' THEN 1\
            ELSE 2 END,
                     created_at DESC
            LIMIT 1;
            """,
            (repo_url, sha, cutoff),
        ).fetchone()
        if existing is not None:
            existing_id = str(existing["id"])
            if str(existing["status"]) == "completed":
                with self._conn:
                    self._conn.execute(
                        "UPDATE analyses SET from_cache = 1 WHERE id = ?;",
                        (existing_id,),
                    )
            else:
                self._waiters[existing_id] = (
                    self._waiters.get(existing_id, 1) + 1
                )
            return existing, False

        analysis_id = f"analysis-{uuid.uuid4().hex[:12]}"
        self.save(
            AnalysisRecord(
                analysis_id=analysis_id,
                repo=repo_url,
                ref=ref,
                sha=sha,
                status="queued",
                stage=initial_stage,
                from_cache=False,
            )
        )
        created_row = self._conn.execute(
            "SELECT * FROM analyses WHERE id = ?;",
            (analysis_id,),
        ).fetchone()
        assert created_row is not None
        return created_row, True

    @_locked
    def cancel_analysis(self, analysis_id: str) -> None:
        """Cancel a queued or running analysis once its last waiter cancels."""
        row = self._get_valid_analysis_row(
            analysis_id, require_completed=False)
        if row["status"] in _ACTIVE_STATUSES:
            remaining = self._waiters.get(analysis_id, 1) - 1
            if remaining > 0:
                self._waiters[analysis_id] = remaining
                return
            self._waiters.pop(analysis_id, None)
            with self._conn:
                self._conn.execute(
                    "UPDATE analyses SET status = 'cancelled', stage = NULL\
                    WHERE id = ?;\
                        ",
                    (analysis_id,),
                )

    @_locked
    def update_stage(self, analysis_id: str, stage: AnalysisStage) -> bool:
        """Mark an active analysis as running at `stage`.

        Returns False, changing nothing, when the analysis is no longer queued
        or running (for example, it was cancelled), so the pipeline can stop.
        """
        with self._conn:
            cursor = self._conn.execute(
                """
                UPDATE analyses SET status = 'running', stage = ?
                WHERE id = ? AND status IN ('queued', 'running');
                """,
                (stage, analysis_id),
            )
        return cursor.rowcount == 1

    @_locked
    def is_active(self, analysis_id: str) -> bool:
        """Return whether the analysis is still queued or running."""
        row = self._conn.execute(
            "SELECT status FROM analyses WHERE id = ?;",
            (analysis_id,),
        ).fetchone()
        return row is not None and str(row["status"]) in _ACTIVE_STATUSES

    @_locked
    def fail_analysis(
        self, analysis_id: str, error: AnalysisErrorRecord
    ) -> bool:
        """Mark an active analysis as failed with a structured error.

        Returns False, changing nothing, when the analysis is no longer active.
        """
        self._waiters.pop(analysis_id, None)
        with self._conn:
            cursor = self._conn.execute(
                """
                UPDATE analyses
                SET status = 'failed', stage = NULL,
                    error_code = ?, error_message = ?, error_hint = ?
                WHERE id = ? AND status IN ('queued', 'running');
                """,
                (error.code, error.message, error.hint, analysis_id),
            )
        return cursor.rowcount == 1

    @_locked
    def complete_analysis(self, analysis: AnalysisRecord) -> bool:
        """Replace an active analysis with its finished result.

        Checking and saving happen under one lock, so a cancel that arrives
        while the pipeline runs is never overwritten. Returns False, saving
        nothing, when the analysis is no longer active.
        """
        row = self._conn.execute(
            "SELECT status FROM analyses WHERE id = ?;",
            (analysis.analysis_id,),
        ).fetchone()
        if row is None or str(row["status"]) not in _ACTIVE_STATUSES:
            return False
        self.save(analysis)
        return True

    @_locked
    def get_analysis(self, analysis_id: str) -> dict[str, object]:
        """Return the Analysis response payload matching GET /analyses/{id}."""
        row = self._get_valid_analysis_row(
            analysis_id, require_completed=False)
        status = str(row["status"])
        summary = (
            {
                "filesAnalyzed": int(row["analyzed_count"]),
                "filesExcluded": int(row["excluded_count"]),
                "filesUnparsed": int(row["unparsed_count"]),
            }
            if status == "completed"
            else None
        )
        error = (
            {
                "code": str(row["error_code"]),
                "message": str(row["error_message"] or ""),
                "hint": str(row["error_hint"])
                if row["error_hint"] is not None
                else None,
            }
            if status == "failed" and row["error_code"]
            else None
        )
        return {
            "analysisId": str(row["id"]),
            "repoUrl": str(row["repo"]),
            "ref": str(row["ref"]) if row["ref"] is not None else None,
            "sha": str(row["sha"]),
            "status": status,
            "stage": str(row["stage"]) if row["stage"] is not None else None,
            "summary": summary,
            "fromCache": bool(row["from_cache"]),
            "createdAt": _to_iso8601(float(row["created_at"])),
            "expiresAt": _to_iso8601(float(row["expires_at"])),
            "error": error,
            "semanticSearch": (
                {
                    "status": str(row["semantic_status"]),
                    "chunks": int(row["semantic_chunks"]),
                }
                if status == "completed" and row["semantic_status"] is not None
                else None
            ),
        }

    @_locked
    def get_summary(self, analysis_id: str) -> dict[str, object]:
        """Return analysis status and summary counts for GET /analyses/{id}."""
        row = self._get_valid_analysis_row(
            analysis_id, require_completed=False)
        payload = self.get_analysis(analysis_id)
        payload["repo"] = str(row["repo"])
        payload["counts"] = {
            "analyzed": int(row["analyzed_count"]),
            "excluded": int(row["excluded_count"]),
            "unparsed": int(row["unparsed_count"]),
        }
        return payload

    @_locked
    def get_graph(self, analysis_id: str) -> DependencyGraph:
        """Return module groups, file nodes, and internal dependency edges."""
        analysis_row = self._get_valid_analysis_row(
            analysis_id, require_completed=True
        )

        file_rows = self._conn.execute(
            """
            SELECT id, path, module, parsed, line_count
            FROM files
            WHERE analysis_id = ?
            ORDER BY id ASC;
            """,
            (analysis_id,),
        ).fetchall()

        files: list[GraphNode] = []
        module_to_paths: dict[str, list[str]] = defaultdict(list)

        for row in file_rows:
            path = str(row["path"])
            module = str(row["module"])
            files.append(
                GraphNode(
                    path=path,
                    module=module,
                    parsed=bool(row["parsed"]),
                    line_count=int(row["line_count"]),
                )
            )
            module_to_paths[module].append(path)

        modules = tuple(
            ModuleGroup(
                id=mod,
                name=infer_module_display_name(mod),
                file_paths=tuple(paths),
            )
            for mod, paths in module_to_paths.items()
        )

        edge_rows = self._conn.execute(
            """
            SELECT f.path AS source_path, tf.path AS target_path, i.raw_name
            FROM imports i
            JOIN files f ON i.file_id = f.id
            JOIN files tf ON i.target_file_id = tf.id
            WHERE f.analysis_id = ? AND i.kind = 'internal' AND f.parsed = 1
            ORDER BY f.id ASC, i.id ASC;
            """,
            (analysis_id,),
        ).fetchall()

        edges = tuple(
            GraphEdge(
                source=str(row["source_path"]),
                target=str(row["target_path"]),
                raw_name=str(row["raw_name"]),
            )
            for row in edge_rows
        )

        return DependencyGraph(
            analysis_id=analysis_id,
            repo=str(analysis_row["repo"]),
            sha=str(analysis_row["sha"]),
            modules=modules,
            files=tuple(files),
            edges=edges,
        )

    @_locked
    def get_file(self, analysis_id: str, path: str) -> FileDetail:
        """Return detailed metadata, symbols, imports, and importers
            for one file."""
        analysis_row = self._get_valid_analysis_row(
            analysis_id, require_completed=True
        )
        repo = str(analysis_row["repo"])
        sha = str(analysis_row["sha"])
        normalized_path = path.lstrip("/")

        file_row = self._conn.execute(
            """
            SELECT id, path, module, parsed, line_count
            FROM files
            WHERE analysis_id = ? AND path = ?;
            """,
            (analysis_id, normalized_path),
        ).fetchone()

        if file_row is None:
            raise FileNotFoundInAnalysisError(analysis_id, normalized_path)

        file_id = int(file_row["id"])
        file_path = str(file_row["path"])
        parsed = bool(file_row["parsed"])

        symbol_rows = self._conn.execute(
            """
            SELECT name, kind, line
            FROM symbols
            WHERE file_id = ?
            ORDER BY line ASC, name ASC;
            """,
            (file_id,),
        ).fetchall()

        symbols = tuple(
            SymbolDetail(
                name=str(row["name"]),
                kind=row["kind"],
                line=int(row["line"]),
                source_url=build_github_source_url(
                    repo, sha, file_path, int(row["line"])
                ),
            )
            for row in symbol_rows
        )

        import_rows = self._conn.execute(
            """
            SELECT i.raw_name, i.kind, i.target_package, tf.path AS target_path
            FROM imports i
            LEFT JOIN files tf ON i.target_file_id = tf.id
            WHERE i.file_id = ?
            ORDER BY i.id ASC;
            """,
            (file_id,),
        ).fetchall()

        imports: list[ImportRecord] = []
        internal_imports: list[InternalImportDetail] = []
        external_imports: list[ExternalImportDetail] = []
        unresolved_imports: list[str] = []

        if parsed:
            for row in import_rows:
                kind_str = str(row["kind"])
                raw_name = str(row["raw_name"])
                if kind_str == "internal" and row["target_path"]:
                    target_path = str(row["target_path"])
                    imports.append(
                        ImportRecord(
                            raw_name=raw_name,
                            kind="internal",
                            target_path=target_path,
                            target_package=None,
                        )
                    )
                    internal_imports.append(
                        InternalImportDetail(
                            raw_name=raw_name,
                            target_path=target_path,
                        )
                    )
                elif kind_str == "external":
                    package = (
                        str(row["target_package"])
                        if row["target_package"]
                        else raw_name.split(".")[0]
                    )
                    imports.append(
                        ImportRecord(
                            raw_name=raw_name,
                            kind="external",
                            target_path=None,
                            target_package=package,
                        )
                    )
                    external_imports.append(
                        ExternalImportDetail(
                            raw_name=raw_name,
                            package=package))
                else:
                    imports.append(
                        ImportRecord(
                            raw_name=raw_name,
                            kind="unresolved",
                            target_path=None,
                            target_package=None,
                        )
                    )
                    unresolved_imports.append(raw_name)

        importer_rows = self._conn.execute(
            """
            SELECT DISTINCT f.path AS importer_path, f.id AS importer_id
            FROM imports i
            JOIN files f ON i.file_id = f.id
            WHERE i.target_file_id = ? AND i.kind = 'internal' AND f.parsed = 1
            ORDER BY f.id ASC;
            """,
            (file_id,),
        ).fetchall()

        imported_by = tuple(str(row["importer_path"]) for row in importer_rows)

        return FileDetail(
            analysis_id=analysis_id,
            repo=repo,
            sha=sha,
            path=file_path,
            module=str(file_row["module"]),
            parsed=parsed,
            line_count=int(file_row["line_count"]),
            source_url=build_github_source_url(repo, sha, file_path),
            symbols=symbols,
            imports=tuple(imports),
            internal_imports=tuple(internal_imports),
            external_imports=tuple(external_imports),
            unresolved_imports=tuple(unresolved_imports),
            imported_by=imported_by,
        )

    @_locked
    def get_search_documents(self, analysis_id: str) -> list[SearchDocument]:
        """Return SearchDocument records for SearchService.

        Six queries cover the whole analysis, and the result is cached along
        with the analysis's vectors (see `SEARCH_CACHE_SIZE`): search and the
        overview both read every document on every request.

        Raises AnalysisUnavailableError (via AnalysisNotFoundError,
        AnalysisExpiredError, or AnalysisNotReadyError) if the analysis is
        unavailable.
        """
        self._get_valid_analysis_row(analysis_id, require_completed=True)
        entry = self._search_cache_entry(analysis_id)
        documents = entry.get("documents")
        if documents is None:
            documents = self._load_search_documents(analysis_id)
            entry["documents"] = documents
        return list(documents)  # type: ignore[call-overload]

    def _load_search_documents(self, analysis_id: str) -> list[SearchDocument]:
        file_rows = self._conn.execute(
            """
            SELECT id, path, entry_markers
            FROM files
            WHERE analysis_id = ?
            ORDER BY path ASC;
            """,
            (analysis_id,),
        ).fetchall()

        def grouped(query: str) -> dict[int, list[str]]:
            """Run `query` and group its second column by its first (file
                id)."""
            values: dict[int, list[str]] = defaultdict(list)
            for row in self._conn.execute(query, (analysis_id,)):
                values[int(row[0])].append(str(row[1]))
            return values

        symbols = grouped(
            """
            SELECT s.file_id, s.name FROM symbols s
            JOIN files f ON f.id = s.file_id
            WHERE f.analysis_id = ? ORDER BY s.id ASC;
            """
        )
        references = grouped(
            """
            SELECT i.file_id, i.raw_name FROM imports i
            JOIN files f ON f.id = i.file_id
            WHERE f.analysis_id = ? ORDER BY i.id ASC;
            """
        )
        members = grouped(
            """
            SELECT m.file_id, m.owner || '.' || m.name FROM members m
            JOIN files f ON f.id = m.file_id
            WHERE f.analysis_id = ? ORDER BY m.id ASC;
            """
        )
        comments: dict[int, list[str]] = defaultdict(list)
        docstrings: dict[int, list[str]] = defaultdict(list)
        for row in self._conn.execute(
            """
            SELECT c.file_id, c.text, c.kind FROM comments c
            JOIN files f ON f.id = c.file_id
            WHERE f.analysis_id = ?
            ORDER BY c.file_id ASC, c.line ASC, c.id ASC;
            """,
            (analysis_id,),
        ):
            target = docstrings if row["kind"] == "docstring" else comments
            target[int(row["file_id"])].append(str(row["text"]))
        depended_on_by = grouped(
            """
            SELECT DISTINCT i.target_file_id, f.path FROM imports i
            JOIN files f ON i.file_id = f.id
            WHERE f.analysis_id = ? AND i.kind = 'internal' AND f.parsed = 1
              AND i.target_file_id IS NOT NULL
            ORDER BY i.target_file_id ASC, f.path ASC;
            """
        )

        documents: list[SearchDocument] = []
        for file_row in file_rows:
            file_id = int(file_row["id"])
            raw_markers = str(file_row["entry_markers"] or "")
            documents.append(
                SearchDocument(
                    path=str(file_row["path"]),
                    symbols=tuple(symbols.get(file_id, ())),
                    references=tuple(references.get(file_id, ())),
                    comments=tuple(comments.get(file_id, ())),
                    members=tuple(members.get(file_id, ())),
                    docstrings=tuple(docstrings.get(file_id, ())),
                    depended_on_by=tuple(depended_on_by.get(file_id, ())),
                    entry_markers=tuple(m for m in raw_markers.split(",") if m),
                )
            )
        return documents

    @_locked
    def get_search_embeddings(self, analysis_id: str) -> ChunkVectors:
        """Return every current-model chunk vector of a completed analysis.

        The vectors come back as one float32 matrix and stay cached for the
        next search of the same analysis (see `SEARCH_CACHE_SIZE`).
        """
        self._get_valid_analysis_row(analysis_id, require_completed=True)
        if self.embedder is None:
            return ChunkVectors.empty()
        entry = self._search_cache_entry(analysis_id)
        vectors = entry.get("vectors")
        if vectors is None:
            vectors = self._load_chunk_vectors(
                analysis_id, self.embedder.model_id
            )
            entry["vectors"] = vectors
        return vectors  # type: ignore[return-value]

    def _load_chunk_vectors(
            self,
            analysis_id: str,
            model: str) -> ChunkVectors:
        rows = self._conn.execute(
            """
            SELECT f.path, e.chunk_text, e.vector
            FROM embeddings e
            JOIN files f ON f.id = e.file_id
            WHERE f.analysis_id = ? AND e.model = ?
            ORDER BY f.path ASC, e.chunk_index ASC;
            """,
            (analysis_id, model),
        )
        path_index: dict[str, int] = {}
        path_ids: list[int] = []
        texts: list[str] = []
        blobs: list[bytes] = []
        row_bytes: int | None = None
        for row in rows:
            data = bytes(row["vector"])
            if not data or len(data) % 4 != 0:
                continue
            if row_bytes is None:
                row_bytes = len(data)
            if len(data) != row_bytes:
                continue
            path = str(row["path"])
            path_ids.append(path_index.setdefault(path, len(path_index)))
            texts.append(str(row["chunk_text"]))
            blobs.append(data)
        if not blobs or row_bytes is None:
            return ChunkVectors.empty()
        matrix = np.frombuffer(b"".join(blobs), dtype="<f4").reshape(
            len(blobs), row_bytes // 4
        )
        del blobs
        # Stored vectors are unit length already; this keeps rows written by
        # older versions comparable too.
        norms = np.linalg.norm(matrix, axis=1, keepdims=True)
        matrix = np.divide(
            matrix,
            norms,
            out=np.zeros(matrix.shape, dtype=np.float32),
            where=norms > 0,
        )
        return ChunkVectors(
            paths=tuple(path_index),
            path_ids=np.asarray(path_ids, dtype=np.int32),
            texts=tuple(texts),
            matrix=matrix,
        )

    def _search_cache_entry(self, analysis_id: str) -> dict[str, object]:
        """Return the cache entry for a completed analysis, evicting
            the oldest."""
        entry = self._search_cache.get(analysis_id)
        if entry is None:
            entry = {}
            self._search_cache[analysis_id] = entry
            while len(self._search_cache) > SEARCH_CACHE_SIZE:
                self._search_cache.popitem(last=False)
        else:
            self._search_cache.move_to_end(analysis_id)
        return entry

    @_locked
    def semantic_matches(
        self, analysis_id: str, query_vector: Sequence[float]
    ) -> dict[str, tuple[float, str]]:
        """Score stored chunks against a query: each file's best (cosine, text).

        Reads vectors a few hundred rows at a time and keeps only each file's
        best chunk, so a search never holds a whole repository's vectors.
        Only files with a positive best score are returned.
        """
        self._get_valid_analysis_row(analysis_id, require_completed=True)
        if self.embedder is None:
            return {}
        query = np.asarray(query_vector, dtype=np.float32)
        query_norm = float(np.linalg.norm(query))
        if query_norm == 0:
            return {}
        query = query / query_norm
        cursor = self._conn.execute(
            """
            SELECT f.path, e.chunk_text, e.vector
            FROM embeddings e
            JOIN files f ON f.id = e.file_id
            WHERE f.analysis_id = ? AND e.model = ?
            ORDER BY f.path ASC, e.chunk_index ASC;
            """,
            (analysis_id, self.embedder.model_id),
        )
        best: dict[str, tuple[float, str]] = {}
        expected_bytes = query.size * 4
        while rows := cursor.fetchmany(_VECTOR_FETCH_ROWS):
            usable = [
                row for row in rows if len(row["vector"]) == expected_bytes
            ]
            if not usable:
                continue
            matrix = np.frombuffer(
                b"".join(bytes(row["vector"]) for row in usable), dtype="<f4"
            ).reshape(len(usable), query.size)
            norms = np.linalg.norm(matrix, axis=1)
            scores = np.divide(
                matrix @ query,
                norms,
                out=np.zeros(len(usable)),
                where=norms > 0,
            )
            for row, score in zip(usable, scores.tolist(), strict=True):
                path = str(row["path"])
                if score > 0 and (path not in best or score > best[path][0]):
                    best[path] = (score, str(row["chunk_text"]))
        return best

    @_locked
    def get_semantic_status(self, analysis_id: str) -> SemanticStatus | None:
        """Return how far semantic search is available for an analysis."""
        row = self._get_valid_analysis_row(analysis_id, require_completed=True)
        status = row["semantic_status"]
        return None if status is None else status

    @_locked
    def get_file_match_lines(
        self,
        analysis_id: str,
        path: str,
    ) -> dict[tuple[str, str], int]:
        """Return 1-based line numbers for a file's searchable records.

        Keys are `(match kind, value)` exactly as `SearchService` reports
        them: `symbol`, `member` (as `Owner.name`), `comment`, and
        `docstring`.
        """
        file_row = self._conn.execute(
            "SELECT id FROM files WHERE analysis_id = ? AND path = ?;",
            (analysis_id, path),
        ).fetchone()
        if file_row is None:
            return {}

        file_id = int(file_row["id"])
        lines: dict[tuple[str, str], int] = {}
        for row in self._conn.execute(
            "SELECT name, line FROM symbols WHERE file_id = ? ORDER BY line\
            ASC;\
                ",
            (file_id,),
        ).fetchall():
            key = ("symbol", str(row["name"]))
            if key not in lines:
                lines[key] = int(row["line"])

        for row in self._conn.execute(
            "SELECT owner, name, line FROM members WHERE file_id = ? ORDER BY\
            line \
                ASC;",
            (file_id,),
        ).fetchall():
            key = ("member", f"{row['owner']}.{row['name']}")
            if key not in lines:
                lines[key] = int(row["line"])

        for row in self._conn.execute(
            "SELECT text, kind, line FROM comments WHERE file_id = ? ORDER BY\
            line \
                ASC;",
            (file_id,),
        ).fetchall():
            key = (str(row["kind"]), str(row["text"]))
            if key not in lines:
                lines[key] = int(row["line"])

        return lines

    @_locked
    def get_ai_summary(
        self,
        analysis_id: str,
        path: str,
        *,
        model_id: str,
        prompt_version: str,
        schema_version: str,
    ) -> sqlite3.Row | None:
        """Return the cached AI summary row for one file, or None.

        Only a row for this analysis's repository and commit, made with the
        given model, prompt, and schema version, is returned, so changing
        any of them is a cache miss.
        """
        row = self._get_valid_analysis_row(analysis_id, require_completed=True)
        return self._conn.execute(
            """
            SELECT * FROM ai_summaries
            WHERE analysis_id = ? AND repo = ? AND commit_sha = ? AND\
            file_path = ?
              AND model_id = ? AND prompt_version = ? AND schema_version = ?
              AND expires_at > ?
            ORDER BY created_at DESC
            LIMIT 1;
            """,
            (
                analysis_id,
                str(row["repo"]),
                str(row["sha"]),
                path,
                model_id,
                prompt_version,
                schema_version,
                time.time(),
            ),
        ).fetchone()

    @_locked
    def get_ai_summary_texts(
        self,
        analysis_id: str,
        *,
        model_id: str,
        prompt_version: str,
        schema_version: str,
    ) -> dict[str, str]:
        """Return `{path: one-line summary}` for every cached summary
            of an analysis."""
        rows = self._conn.execute(
            """
            SELECT s.file_path, s.summary_json
            FROM ai_summaries s
            JOIN analyses a ON a.id = s.analysis_id
            WHERE s.analysis_id = ? AND s.repo = a.repo AND s.commit_sha = a.sha
              AND s.model_id = ? AND s.prompt_version = ? AND s.schema_version\
              = ?
              AND s.expires_at > ?
            ORDER BY s.created_at ASC;
            """,
            (
                analysis_id,
                model_id,
                prompt_version,
                schema_version,
                time.time(),
            ),
        ).fetchall()
        texts: dict[str, str] = {}
        for row in rows:
            try:
                summary = json.loads(str(row["summary_json"]))["summary"]
            except (ValueError, KeyError, TypeError):
                continue
            if isinstance(summary, str) and summary.strip():
                texts[str(row["file_path"])] = summary.strip()
        return texts

    @_locked
    def save_ai_summary(
        self,
        analysis_id: str,
        path: str,
        *,
        source_hash: str,
        model_id: str,
        prompt_version: str,
        schema_version: str,
        coverage: str,
        inspected_lines: str,
        line_count: int,
        summary_json: str,
        created_at: float | None = None,
    ) -> sqlite3.Row:
        """Insert or replace a validated summary; it expires with its analysis.

        Raises:
          GraphStoreError: The analysis is missing, expired, or not complete.
        """
        row = self._get_valid_analysis_row(analysis_id, require_completed=True)
        now = created_at if created_at is not None else time.time()
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO ai_summaries (
                    analysis_id, repo, file_path, commit_sha, source_hash,
                    model_id, prompt_version, schema_version, coverage,
                    inspected_lines, line_count, summary_json, created_at,\
                    expires_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (
                    repo, commit_sha, file_path, source_hash,
                    model_id, prompt_version, schema_version
                ) DO UPDATE SET
                    analysis_id = excluded.analysis_id,
                    coverage = excluded.coverage,
                    inspected_lines = excluded.inspected_lines,
                    line_count = excluded.line_count,
                    summary_json = excluded.summary_json,
                    created_at = excluded.created_at,
                    expires_at = excluded.expires_at;
                """,
                (
                    analysis_id,
                    str(row["repo"]),
                    path,
                    str(row["sha"]),
                    source_hash,
                    model_id,
                    prompt_version,
                    schema_version,
                    coverage,
                    inspected_lines,
                    line_count,
                    summary_json,
                    now,
                    float(row["expires_at"]),
                ),
            )
            # A file has one summary per model, prompt and schema version: drop
            # rows for a different source hash of the same file and commit.
            self._conn.execute(
                """
                DELETE FROM ai_summaries
                WHERE analysis_id = ? AND file_path = ? AND model_id = ?
                  AND prompt_version = ? AND schema_version = ? AND\
                  source_hash != ?;
                """,
                (
                    analysis_id,
                    path,
                    model_id,
                    prompt_version,
                    schema_version,
                    source_hash,
                ),
            )
        saved = self.get_ai_summary(
            analysis_id,
            path,
            model_id=model_id,
            prompt_version=prompt_version,
            schema_version=schema_version,
        )
        assert saved is not None
        return saved

    @_locked
    def get_ai_search_overview(
        self,
        analysis_id: str,
        *,
        query_norm: str,
        intent: str,
        results_hash: str,
        model_id: str,
        prompt_version: str,
        schema_version: str,
    ) -> sqlite3.Row | None:
        """Return the cached AI overview of one search, or None.

        `intent` is '' for the topic overall. Any change to the query, the
        reading goal, the ordered top results, the model, the prompt or the
        schema version is a cache miss.

        Raises:
          GraphStoreError: The analysis is missing, expired, or not complete.
        """
        self._get_valid_analysis_row(analysis_id, require_completed=True)
        return self._conn.execute(
            """
            SELECT * FROM ai_search_overviews
            WHERE analysis_id = ? AND query_norm = ? AND intent = ?
              AND results_hash = ? AND model_id = ? AND prompt_version = ?
              AND schema_version = ? AND expires_at > ?
            LIMIT 1;
            """,
            (
                analysis_id,
                query_norm,
                intent,
                results_hash,
                model_id,
                prompt_version,
                schema_version,
                time.time(),
            ),
        ).fetchone()

    @_locked
    def save_ai_search_overview(
        self,
        analysis_id: str,
        *,
        query_norm: str,
        intent: str,
        results_hash: str,
        model_id: str,
        prompt_version: str,
        schema_version: str,
        used_file_summaries: str,
        overview_json: str,
        created_at: float | None = None,
    ) -> sqlite3.Row:
        """Insert or replace a validated overview; it expires with its analysis.

        Raises:
          GraphStoreError: The analysis is missing, expired, or not complete.
        """
        row = self._get_valid_analysis_row(analysis_id, require_completed=True)
        now = created_at if created_at is not None else time.time()
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO ai_search_overviews (
                    analysis_id, query_norm, intent, results_hash, model_id,
                    prompt_version, schema_version, used_file_summaries,
                    overview_json, created_at, expires_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (
                    analysis_id, query_norm, intent, results_hash,
                    model_id, prompt_version, schema_version
                ) DO UPDATE SET
                    used_file_summaries = excluded.used_file_summaries,
                    overview_json = excluded.overview_json,
                    created_at = excluded.created_at,
                    expires_at = excluded.expires_at;
                """,
                (
                    analysis_id,
                    query_norm,
                    intent,
                    results_hash,
                    model_id,
                    prompt_version,
                    schema_version,
                    used_file_summaries,
                    overview_json,
                    now,
                    float(row["expires_at"]),
                ),
            )
        saved = self.get_ai_search_overview(
            analysis_id,
            query_norm=query_norm,
            intent=intent,
            results_hash=results_hash,
            model_id=model_id,
            prompt_version=prompt_version,
            schema_version=schema_version,
        )
        assert saved is not None
        return saved

    @_locked
    def reserve_ai_call(self, day: str, limit: int) -> bool:
        """Count one model call against `day`'s budget, if any is left.

        Checking and counting happen in one transaction, so concurrent
        requests can never overspend the limit.
        """
        with self._conn:
            self._conn.execute(
                "INSERT INTO ai_usage (day) VALUES (?) ON CONFLICT (day) DO\
                NOTHING;\
                    ",
                (day,),
            )
            cursor = self._conn.execute(
                "UPDATE ai_usage SET calls = calls + 1 WHERE day = ? AND calls\
                < ?;\
                    ",
                (day, limit),
            )
        return cursor.rowcount == 1

    @_locked
    def record_ai_usage(self, day: str, **counts: int) -> None:
        """Add to `day`'s usage counters (see the `ai_usage` table)."""
        allowed = {
            "input_tokens",
            "output_tokens",
            "cache_hits",
            "cache_misses",
            "validation_failures",
            "provider_failures",
            "latency_ms",
        }
        unknown = counts.keys() - allowed
        if unknown:
            raise ValueError(f"Unknown AI usage counters: {sorted(unknown)}")
        updates = {
            name: max(0, int(value)) for name, value in counts.items() if value
        }
        if not updates:
            return
        assignments = ", ".join(f"{name} = {name} + ?" for name in updates)
        with self._conn:
            self._conn.execute(
                "INSERT INTO ai_usage (day) VALUES (?) ON CONFLICT (day) DO\
                NOTHING;\
                    ",
                (day,),
            )
            self._conn.execute(
                f"UPDATE ai_usage SET {assignments} WHERE day = ?;",
                (*updates.values(), day),
            )

    @_locked
    def get_ai_usage(self, day: str) -> dict[str, int]:
        """Return `day`'s usage counters (all zero when nothing was
            recorded)."""
        row = self._conn.execute(
            "SELECT * FROM ai_usage WHERE day = ?;", (day,)
        ).fetchone()
        names = (
            "calls",
            "input_tokens",
            "output_tokens",
            "cache_hits",
            "cache_misses",
            "validation_failures",
            "provider_failures",
            "latency_ms",
        )
        return {
            name: int(row[name]) if row is not None else 0 for name in names
        }

    @_locked
    def evict_expired(self, now: float | None = None) -> int:
        """Delete analyses whose expires_at timestamp has passed."""
        cutoff = now if now is not None else time.time()
        with self._conn:
            cursor = self._conn.execute(
                "DELETE FROM analyses WHERE expires_at <= ?;",
                (cutoff,),
            )
            removed = int(cursor.rowcount)
        if removed:
            self._search_cache.clear()
        return removed

    def _get_valid_analysis_row(
        self,
        analysis_id: str,
        *,
        require_completed: bool = False,
    ) -> sqlite3.Row:
        row = self._conn.execute(
            "SELECT * FROM analyses WHERE id = ?;",
            (analysis_id,),
        ).fetchone()
        if row is None:
            raise AnalysisNotFoundError(analysis_id)
        if float(row["expires_at"]) <= time.time():
            raise AnalysisExpiredError(analysis_id)
        if require_completed and str(row["status"]) != "completed":
            raise AnalysisNotReadyError(analysis_id)
        return row


def _search_document(file: AnalyzedFile) -> SearchDocument:
    """Return the searchable record of one analyzed file."""
    return SearchDocument(
        path=file.path,
        symbols=tuple(symbol.name for symbol in file.symbols),
        references=tuple(imported.raw_name for imported in file.imports),
        comments=tuple(
            comment.text
            for comment in file.comments
            if comment.kind == "comment"
        ),
        members=tuple(member.qualified_name for member in file.members),
        docstrings=tuple(
            comment.text
            for comment in file.comments
            if comment.kind == "docstring"
        ),
    )


def _pack_vector(vector: object) -> bytes:
    """Pack a vector as unit-length little-endian float32 bytes."""
    if isinstance(vector, (bytes, bytearray, memoryview)):
        return bytes(vector)
    unit = as_unit_vector(vector)  # type: ignore[arg-type]
    return unit.astype("<f4", copy=False).tobytes()


_imported_names = (ImportKind,)
