from dataclasses import dataclass
from typing import Literal


MatchKind = Literal[
    "filename",
    "symbol",
    "member",
    "reference",
    "docstring",
    "comment",
    "semantic",
]
SearchRole = Literal["prerequisite", "edit", "test"]


@dataclass(frozen=True)
class SearchDocument:
    """Everything search can match in one file.

    `symbols` are module-level names; `members` are methods and class-level
    attributes written as `Owner.name`; `docstrings` and `comments` are prose.
    """

    path: str
    symbols: tuple[str, ...] = ()
    references: tuple[str, ...] = ()
    comments: tuple[str, ...] = ()
    depended_on_by: tuple[str, ...] = ()
    members: tuple[str, ...] = ()
    docstrings: tuple[str, ...] = ()
    entry_markers: tuple[str, ...] = ()


@dataclass(frozen=True)
class MatchEvidence:
    """Represent MatchEvidence."""

    kind: MatchKind
    value: str
    matched_terms: tuple[str, ...]


@dataclass(frozen=True)
class RankedFile:
    """One search result.

    `reason` says why the file matched; `order_reason` says why it sits at
    its place in the suggested reading order.
    """

    path: str
    score: float
    reason: str
    matches: tuple[MatchEvidence, ...]
    order_reason: str = ""
    role: SearchRole | None = None


@dataclass(frozen=True)
class SearchPage:
    """Represent SearchPage."""

    results: tuple[RankedFile, ...]
    total: int
    offset: int
    limit: int
    has_more: bool
    matched_paths: tuple[str, ...] = ()
    # How far semantic matching was available (see
    # `repolens.graph.models.SemanticStatus`); anything but "complete" means
    # these results are keyword-only. None when the index does not say.
    semantic_status: str | None = None
    test_recommendations: tuple[str, ...] = ()
