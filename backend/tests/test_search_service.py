import math
import unittest

from repolens.search import (
    PaginationValidationError,
    QueryValidationError,
    SearchDocument,
    SearchService,
)
from repolens.search.embedding import FastEmbedEmbedder, document_chunks


class InMemorySearchIndex:
    """Represent InMemorySearchIndex."""

    def __init__(
        self, documents_by_analysis: dict[str, list[SearchDocument]]
    ) -> None:
        self._documents_by_analysis = documents_by_analysis
        self._embeddings: dict[
            str, dict[str, list[tuple[str, tuple[float, ...]]]]
        ] = {}

    def get_search_documents(self, analysis_id: str) -> list[SearchDocument]:
        """Perform get search documents operations."""
        return self._documents_by_analysis.get(analysis_id, [])

    def get_search_embeddings(
        self, analysis_id: str
    ) -> dict[str, list[tuple[str, tuple[float, ...]]]]:
        """Perform get search embeddings operations."""
        return self._embeddings.get(analysis_id, {})


class FixedEmbedder:
    """Represent FixedEmbedder."""

    @property
    def model_id(self) -> str:
        """Perform model id operations."""
        return "test"

    def embed(self, texts: list[str]) -> list[tuple[float, ...]]:
        """Perform embed operations."""
        return [(1.0, 0.0) for _ in texts]


class SearchServiceTest(unittest.TestCase):
    """Represent SearchServiceTest."""

    def setup(self) -> None:
        """Set up the search service test fixtures."""
        self.documents = [
            SearchDocument(
                path="src/authentication.py",
                symbols=("login_user",),
                references=("users.models",),
                comments=("Validate authentication credentials",),
            )
        ]
        self.index = InMemorySearchIndex({"analysis-1": self.documents})
        self.service = SearchService(self.index)

    setUp = setup

    def test_fastembed_uses_the_bge_query_instruction_and_bare_passages(
        self,
    ) -> None:
        class FakeModel:
            """Represent FakeModel."""

            texts = []
            batch_size = None

            def embed(self, texts, batch_size):
                """Perform embed operations."""
                self.texts = list(texts)
                self.batch_size = batch_size
                # A vector that says which text it came from.
                return [(float(len(text)),) for text in texts]

        query = (
            "Represent this sentence for searching relevant passages: "
            "production pipeline"
        )
        model = FakeModel()
        embedder = FastEmbedEmbedder()
        embedder._model = model

        vectors = embedder.embed(
            ["query: production pipeline", "pipeline implementation", "app"]
        )

        # Shortest first, so each batch is padded to similar lengths...
        self.assertEqual(
            ["app", "pipeline implementation", query], model.texts)
        # ...but the vectors come back in input order.
        self.assertEqual(
            [[float(len(query))], [23.0], [3.0]],
            [vector.tolist() for vector in vectors],
        )
        # FastEmbed's default batch of 256 is never used (#118).
        self.assertEqual(16, model.batch_size)
        # Vectors stored with the earlier "passage: " format are not reused.
        self.assertNotEqual("BAAI/bge-small-en-v1.5", embedder.model_id)

    def test_matches_names_symbols_references_and_comments(self) -> None:
        page = self.service.search("analysis-1", "authentication login users")

        self.assertEqual(
            ["src/authentication.py"], [result.path for result in page.results]
        )
        self.assertEqual(
            {"filename", "symbol", "reference"},
            {match.kind for match in page.results[0].matches},
        )
        self.assertIn("authentication.py", page.results[0].reason)

    def test_large_files_pack_names_into_small_bounded_chunks(self) -> None:
        document = SearchDocument(
            path="app/runtime.py",
            symbols=("start_server", "load_config")
            + tuple(f"helper_function_name_extra_{i}" for i in range(60)),
        )

        chunks = document_chunks(document)

        self.assertGreater(len(chunks), 2)
        self.assertLessEqual(len(chunks), 16)
        self.assertTrue(
            all(chunk.startswith("app runtime py\n") for chunk in chunks)
        )
        # Several short names share a chunk, in source order...
        self.assertIn("start server load config", chunks[0])
        # ...and every chunk stays small enough to match one topic sharply.
        self.assertTrue(all(len(chunk.split()) <= 32 for chunk in chunks))

    def test_one_name_longer_than_a_chunk_is_split(self) -> None:
        document = SearchDocument(
            path="a.py",
            symbols=("_".join(f"w{i}" for i in range(80)),)
            + tuple(f"name_{i}" for i in range(60)),
        )

        chunks = document_chunks(document)

        self.assertTrue(all(len(chunk.split()) <= 32 for chunk in chunks))
        self.assertIn("w0 w1", chunks[0])

    def test_ranks_shared_dependencies_earlier_and_explains_them(self) -> None:
        documents = [
            SearchDocument(path="auth/core.py", symbols=("authenticate",)),
            SearchDocument(
                path="auth/routes.py",
                symbols=("authenticate_request",),
                depended_on_by=("auth/views.py",),
            ),
            SearchDocument(
                path="auth/views.py", symbols=("authenticate_view",)
            ),
        ]
        service = SearchService(InMemorySearchIndex({"analysis-1": documents}))

        page = service.search("analysis-1", "authenticate")

        self.assertEqual("auth/routes.py", page.results[0].path)
        self.assertIn(
            "depended on by 1 other matching file", page.results[0].reason
        )
        self.assertEqual(
            list(page.results),
            sorted(
                page.results,
                key=lambda result: (-result.score, result.path.casefold()),
            ),
        )

    def test_ties_are_sorted_by_path(self) -> None:
        documents = [
            SearchDocument(path="zeta/auth.py"),
            SearchDocument(path="alpha/auth.py"),
        ]
        service = SearchService(InMemorySearchIndex({"analysis-1": documents}))

        page = service.search("analysis-1", "auth")

        self.assertEqual(
            ["alpha/auth.py", "zeta/auth.py"],
            [result.path for result in page.results],
        )

    def test_task_roles_and_test_recommendations_preserve_paging(self) -> None:
        documents = [
            SearchDocument(
                path="src/cart_models.py",
                depended_on_by=("src/cart_checkout.py",),
            ),
            SearchDocument(
                path="src/cart_checkout.py",
                depended_on_by=(
                    "tests/test_checkout.py", "examples/cart_demo.py"
                ),
            ),
            SearchDocument(path="src/cart_other.py"),
            SearchDocument(path="tests/test_checkout.py"),
            SearchDocument(path="examples/cart_demo.py"),
            SearchDocument(path="tests/test_unrelated.py"),
        ]
        service = SearchService(InMemorySearchIndex({"analysis-1": documents}))
        page = service.search("analysis-1", "cart", limit=1)
        next_page = service.search("analysis-1", "cart", offset=1, limit=1)
        full = service.search("analysis-1", "cart")

        self.assertEqual(3, page.total)
        self.assertEqual(full.matched_paths, page.matched_paths)
        self.assertEqual(full.results[:1], page.results)
        self.assertEqual(full.results[1:2], next_page.results)
        roles = {result.path: result.role for result in full.results}
        self.assertEqual("prerequisite", roles["src/cart_models.py"])
        self.assertEqual("edit", roles["src/cart_checkout.py"])
        self.assertIsNone(roles["src/cart_other.py"])
        self.assertEqual(("tests/test_checkout.py",), page.test_recommendations)
        self.assertEqual(
            page.test_recommendations, next_page.test_recommendations
        )
        self.assertEqual(
            (), service.search("analysis-1", "no_match").test_recommendations
        )
        focused = service.search("analysis-1", "cart checkout", intent="tests")
        focused_roles = {
            result.path: result.role for result in focused.results
        }
        self.assertEqual("test", focused_roles["tests/test_checkout.py"])
        self.assertNotEqual("test", focused_roles["examples/cart_demo.py"])

    def test_task_roles_handle_cycles_and_test_only_search(self) -> None:
        documents = [
            SearchDocument(
                path="src/cart_a.py", depended_on_by=("src/cart_b.py",)
            ),
            SearchDocument(
                path="src/cart_b.py", depended_on_by=("src/cart_a.py",)
            ),
            SearchDocument(path="tests/test_only.py"),
        ]
        service = SearchService(InMemorySearchIndex({"analysis-1": documents}))
        page = service.search("analysis-1", "cart")
        self.assertEqual(
            {"edit", "prerequisite"}, {result.role for result in page.results}
        )
        self.assertEqual((), page.test_recommendations)
        test_only = service.search("analysis-1", "test_only", intent="tests")
        self.assertEqual([None], [result.role for result in test_only.results])
        self.assertEqual((), test_only.test_recommendations)

    def test_dependency_cycles_have_deterministic_order(self) -> None:
        documents = [
            SearchDocument(
                path="alpha/cycle.py", depended_on_by=("zeta/cycle.py",)
            ),
            SearchDocument(
                path="zeta/cycle.py", depended_on_by=("alpha/cycle.py",)
            ),
        ]
        service = SearchService(InMemorySearchIndex({"analysis-1": documents}))

        first_result = service.search("analysis-1", "cycle")
        second_result = service.search("analysis-1", "cycle")

        expected_paths = ["alpha/cycle.py", "zeta/cycle.py"]
        self.assertEqual(
            expected_paths, [result.path for result in first_result.results]
        )
        self.assertEqual(first_result, second_result)

    def test_order_reasons_name_files_read_before_and_after(self) -> None:
        documents = [
            SearchDocument(
                path="auth/core.py", depended_on_by=("auth/routes.py",)
            ),
            SearchDocument(path="auth/routes.py"),
            SearchDocument(path="auth/helpers.py"),
        ]
        service = SearchService(InMemorySearchIndex({"analysis-1": documents}))

        page = service.search("analysis-1", "auth")
        reasons = {result.path: result.order_reason for result in page.results}

        self.assertEqual(
            "Comes before auth/routes.py, which imports it.",
            reasons["auth/core.py"],
        )
        self.assertEqual(
            "Comes after auth/core.py, which it imports.",
            reasons["auth/routes.py"],
        )
        self.assertEqual(
            "Does not import or get imported by the other results, "
            "so it is placed by how strongly it matches.",
            reasons["auth/helpers.py"],
        )

    def test_order_reason_explains_a_cycle_break(self) -> None:
        documents = [
            SearchDocument(
                path="alpha/cycle.py", depended_on_by=("zeta/cycle.py",)
            ),
            SearchDocument(
                path="zeta/cycle.py", depended_on_by=("alpha/cycle.py",)
            ),
        ]
        service = SearchService(InMemorySearchIndex({"analysis-1": documents}))

        page = service.search("analysis-1", "cycle")

        self.assertEqual(
            "Part of an import cycle with zeta/cycle.py, so it is placed by "
            "how strongly it matches; comes before zeta/cycle.py, which "
            "imports it.",
            page.results[0].order_reason,
        )
        self.assertEqual(
            "Comes after alpha/cycle.py, which it imports.",
            page.results[1].order_reason,
        )

    def test_order_reason_separates_a_file_held_back_by_another_cycle(
        self,
    ) -> None:
        # entry imports loop_a; loop_a and loop_b import each other. entry is
        # the strongest match, so it is placed first without being in the
        # cycle.
        documents = [
            SearchDocument(
                path="pkg/entry_cycle.py",
                symbols=(
                    "cycle_entry",
                )),
            SearchDocument(
                path="pkg/loop_a.py",
                symbols=(
                    "cycle_a",
                ),
                depended_on_by=(
                    "pkg/entry_cycle.py",
                    "pkg/loop_b.py"),
            ),
            SearchDocument(
                path="pkg/loop_b.py",
                symbols=(
                    "cycle_b",
                ),
                depended_on_by=(
                    "pkg/loop_a.py",
                ),
            ),
        ]
        service = SearchService(InMemorySearchIndex({"analysis-1": documents}))

        page = service.search("analysis-1", "cycle")

        self.assertEqual("pkg/entry_cycle.py", page.results[0].path)
        self.assertEqual(
            "Comes before pkg/loop_a.py, which it imports, because that file "
            "is held back by an import cycle.",
            page.results[0].order_reason,
        )

    def test_rejects_empty_and_overlong_queries(self) -> None:
        for query in ("  \n", "x" * 201):
            with self.subTest(query_length=len(query)):
                with self.assertRaises(QueryValidationError):
                    self.service.search("analysis-1", query)

    def test_no_matches_returns_empty_list(self) -> None:
        page = self.service.search("analysis-1", "database")

        self.assertEqual((), page.results)
        self.assertEqual(0, page.total)
        self.assertFalse(page.has_more)

    def test_semantic_search_finds_a_concept_without_keyword_matches(
        self,
    ) -> None:
        documents = [
            SearchDocument(
                path="app/runtime.py",
                symbols=("start_server",),
                docstrings=("Boots the live web application.",),
            ),
            SearchDocument(
                path="app/logging.py",
                symbols=("configure_logs",),
                docstrings=("Sets up structured application logs.",),
            ),
        ]
        index = InMemorySearchIndex({"analysis-1": documents})
        index._embeddings["analysis-1"] = {
            "app/runtime.py": [("Boots the live web application.", (1.0, 0.0))],
            "app/logging.py": [
                ("Sets up structured application logs.", (0.0, 1.0))
            ],
        }

        page = SearchService(index, FixedEmbedder()).search(
            "analysis-1", "where should I work on production"
        )

        self.assertEqual("app/runtime.py", page.results[0].path)
        self.assertEqual("semantic", page.results[0].matches[0].kind)
        self.assertIn("Possible semantic match", page.results[0].reason)
        self.assertIn("live web application", page.results[0].reason)

    def test_weak_semantic_matches_do_not_become_results(self) -> None:
        documents = [
            SearchDocument(path="app/matching.py"),
            SearchDocument(path="app/unrelated.py"),
        ]
        index = InMemorySearchIndex({"analysis-1": documents})
        index._embeddings["analysis-1"] = {
            "app/matching.py": [("matching", (0.54, math.sqrt(1 - 0.54**2)))],
            "app/unrelated.py": [("unrelated", (0.3, math.sqrt(1 - 0.3**2)))],
        }
        service = SearchService(index, FixedEmbedder())

        self.assertEqual((), service.search("analysis-1", "concertina").results)
        # A weak embedding must not suppress a real keyword match.
        self.assertEqual(
            ["app/matching.py"],
            [
                result.path
                for result in service.search("analysis-1", "matching").results
            ],
        )

    def test_streamed_semantic_matches_are_filtered_too(self) -> None:
        class StreamingIndex(InMemorySearchIndex):
            """Provide streamed semantic matches for the search test."""

            def semantic_matches(self, analysis_id, query_vector):
                """Return strong and weak matches."""
                return {
                    "app/strong.py": (0.8, "service startup"),
                    "app/weak.py": (0.4, "unrelated"),
                }

        service = SearchService(
            StreamingIndex({"analysis-1": [
                SearchDocument(path="app/strong.py"),
                SearchDocument(path="app/weak.py"),
            ]}),
            FixedEmbedder(),
        )

        self.assertEqual(
            ["app/strong.py"],
            [r.path for r in service.search("analysis-1", "boot").results],
        )

    def test_semantic_order_prefers_strong_match_to_dependency(self) -> None:
        documents = [
            SearchDocument(path="app/start.py"),
            SearchDocument(
                path="app/utility.py", depended_on_by=("app/start.py",)
            ),
        ]
        index = InMemorySearchIndex({"analysis-1": documents})
        index._embeddings["analysis-1"] = {
            "app/start.py": [("start server", (0.8, 0.6))],
            "app/utility.py": [("general utility", (0.6, 0.8))],
        }

        page = SearchService(index, FixedEmbedder()).search(
            "analysis-1", "boot"
        )

        self.assertEqual(
            ["app/start.py", "app/utility.py"], [r.path for r in page.results]
        )
        self.assertIn("stronger starting point", page.results[0].order_reason)

    def test_similarly_relevant_semantic_dependency_is_read_first(self) -> None:
        documents = [
            SearchDocument(path="app/start.py"),
            SearchDocument(
                path="app/utility.py", depended_on_by=("app/start.py",)
            ),
        ]
        index = InMemorySearchIndex({"analysis-1": documents})
        index._embeddings["analysis-1"] = {
            "app/start.py": [("start server", (0.8, 0.6))],
            "app/utility.py": [("server utilities", (0.76, 0.649923))],
        }

        page = SearchService(index, FixedEmbedder()).search(
            "analysis-1", "boot"
        )

        self.assertEqual(
            ["app/utility.py", "app/start.py"], [r.path for r in page.results]
        )
        self.assertIn("which it imports", page.results[1].order_reason)

    def test_keyword_order_prefers_strong_match_to_dependency(self) -> None:
        documents = [
            SearchDocument(
                path="bookshop/search.py",
                symbols=("search_books", "book_title"),
            ),
            SearchDocument(
                path="bookshop/shared.py",
                depended_on_by=("bookshop/search.py",),
            ),
        ]
        index = InMemorySearchIndex({"analysis-1": documents})
        index._embeddings["analysis-1"] = {
            "bookshop/search.py": [("book search title", (1.0, 0.0))],
            "bookshop/shared.py": [("book utility", (0.8, 0.6))],
        }

        page = SearchService(index, FixedEmbedder()).search(
            "analysis-1", "book search title"
        )

        self.assertEqual(
            ["bookshop/search.py", "bookshop/shared.py"],
            [r.path for r in page.results],
        )
        self.assertIn("stronger starting point", page.results[0].order_reason)

    def test_keyword_hits_are_fused_with_semantic_candidates(self) -> None:
        documents = [
            SearchDocument(path="app/prod.py", symbols=("production_mode",)),
            SearchDocument(
                path="app/runtime.py", docstrings=("Boots live services.",)
            ),
        ]
        index = InMemorySearchIndex({"analysis-1": documents})
        index._embeddings["analysis-1"] = {
            "app/prod.py": [("production mode", (0.0, 1.0))],
            "app/runtime.py": [("Boots live services.", (1.0, 0.0))],
        }

        page = SearchService(index, FixedEmbedder()).search(
            "analysis-1", "prod"
        )

        self.assertEqual("app/prod.py", page.results[0].path)
        self.assertEqual(
            {"app/prod.py", "app/runtime.py"},
            {result.path for result in page.results},
        )

    def test_keyword_only_and_hybrid_results_use_the_same_score_scale(
        self,
    ) -> None:
        documents = [
            SearchDocument(path="app/pipeline_a.py"),
            SearchDocument(path="app/pipeline_b.py"),
        ]
        index = InMemorySearchIndex({"analysis-1": documents})
        index._embeddings["analysis-1"] = {
            "app/pipeline_a.py": [("pipeline", (1.0, 0.0))],
        }

        page = SearchService(index, FixedEmbedder()).search(
            "analysis-1", "pipeline"
        )

        assert [result.path for result in page.results] == [
            "app/pipeline_a.py",
            "app/pipeline_b.py",
        ]

    def test_strong_topic_entry_precedes_a_weak_semantic_dependency(
        self,
    ) -> None:
        documents = [
            SearchDocument(path="app/pipeline.py"),
            SearchDocument(
                path="app/util.py", depended_on_by=("app/pipeline.py",)
            ),
        ]
        index = InMemorySearchIndex({"analysis-1": documents})
        index._embeddings["analysis-1"] = {
            "app/util.py": [("general utility", (1.0, 0.0))],
        }

        page = SearchService(index, FixedEmbedder()).search(
            "analysis-1", "pipeline"
        )

        assert [result.path for result in page.results] == [
            "app/pipeline.py",
            "app/util.py",
        ]
        assert "stronger starting point" in page.results[0].order_reason
        assert "which imports it" in page.results[1].order_reason

    def test_searches_only_the_requested_analysis_and_paginates(self) -> None:
        documents = [
            SearchDocument(path=f"src/auth_{index}.py") for index in range(3)
        ]
        index = InMemorySearchIndex(
            {"analysis-1": documents, "analysis-2": []})
        service = SearchService(index)

        first_page = service.search("analysis-1", "auth", limit=2)
        second_page = service.search("analysis-1", "auth", offset=2, limit=2)
        other_analysis = service.search("analysis-2", "auth")

        self.assertEqual(3, first_page.total)
        self.assertTrue(first_page.has_more)
        self.assertEqual(1, len(second_page.results))
        self.assertFalse(second_page.has_more)
        self.assertEqual((), other_analysis.results)

    def test_rejects_invalid_pagination(self) -> None:
        for offset, limit in ((-1, 20), (0, 0), (0, 101)):
            with self.subTest(offset=offset, limit=limit):
                with self.assertRaises(PaginationValidationError):
                    self.service.search(
                        "analysis-1", "auth", offset=offset, limit=limit
                    )

    def test_reasons_are_single_line_and_bound_evidence_length(self) -> None:
        long_symbol = "authentication_" + "context_" * 15
        service = SearchService(
            InMemorySearchIndex(
                {
                    "analysis-1": [
                        SearchDocument(
                            path="src/auth.py", symbols=(long_symbol,)
                        )
                    ]
                }
            )
        )

        page = service.search("analysis-1", "authentication")

        self.assertNotIn("\n", page.results[0].reason)
        self.assertIn("...", page.results[0].reason)


if __name__ == "__main__":
    unittest.main()
