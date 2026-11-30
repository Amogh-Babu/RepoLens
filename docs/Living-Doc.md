# RepoLens: Living Document

## Shashank Giridharan, Austin Elenzano, Levi Lenin, Abhinav Damarla, Amogh Babu, Dylan Maring

**Team Info:**

* **Ingestion Engineer (Austin):** Implements the ability to download a public GitHub repo at a given commit, without executing any code. Also designs the filtering of the auto-generated files and the caching of results based on the repo information.  
* **Analysis Engineer (Shashank):** Implements the Python ᴀꜱᴛ parser for imports and symbol analysis in order to work out whether an import is to a library in the same library or an external library.  
* **Graph Engineer (Amogh):** Backend design for the initial dependency graph schema. Owns the storage of files, modules, imports and other symbols in the graph database.   
* **Search Engineer (Abhinav):** Builds the Python API for searching filenames, symbols and comments. Designs the query ranking order, reading order suggestion and all the other associated logic.  
* **Frontend Engineer (Levi):** Builds the React app (file explorer, interactive dependency graph, search bar etc) with links into the code.  
* **Product Manager & Evaluation Lead (Dylan):** Sets up the milestones and progress reporting. Keeps this document/ʀᴇᴀᴅᴍᴇ up to date. During the testing phases he'll be responsible for writing the test plans, managing the deployment and the evaluation with the test participants.

**Project Artifacts:**

* **GitHub repo:** Amogh-Babu/RepoLens  
* **Task tracker:** GitHub Issues   
* **Deployed demo:** https://repolens.redbush-60009948.canadacentral.azurecontainerapps.io/  
* **Communication:** Meet Tue/Thu 1.30-2.20pm. WhatsApp. Code management and task assignment via GitHub issues and ᴘʀs (merge to main requires a teammate review). Documentation here\!

**Product Description:**

RepoLens is a web app which helps you get to grips with a GitHub repo by producing an interactive visual dependency map and then recommending readings for any particular feature. A new contributor can search for a term of interest, read the relevant files and follow the links to the source. The map and the recommendations will guide you to the right bits of code.

**Goal:** To help the new coder on the team/newcomer to the open source project to get a feel for how the files are related and where to start. (e.g. If you're looking at the app’s login flow then Repolens will suggest and justify that you look at the authentication flow, the services that are involved and the user model that the framework is reliant upon.) RepoLens will suggest an order in which to study the files and will show you the details of the imports and dependencies.

**Current practice**: The established methods of navigation, search and onboarding are via the ʀᴇᴀᴅᴍᴇ files, repo wide searches and manual code inspection. GitHub enables a user to find the definition of a symbol and where it's used. Prior art: Sourcegraph provides a much more extensive set of search and navigation capabilities including across repositories. CodeBoarding has interactive code structure maps using static analysis and LLMs.

**Novelty**: We're focusing on onboarding assistance for a particular feature in a large repository (i.e. helping you work out the order in which to analyse files and the techniques you should use for reading/studying them). Search returns a list of files ranked by relevance to the topic, info on dependencies, a suggested order in which to read them and the reasoning behind that. Much better for gathering the information and context you need than the very brief, black box explanations provided by other tools.

**Effectiveness and evidence of value**: To test the reading order output we run a user study with our classmates in weeks 7–8. Participants will do two tasks on unfamiliar repos, one using the prior tools (e.g. GitHub code search, manual inspection) and one using RepoLens. We'll measure identification time (time in seconds to get to the right file/dependencies) and path efficiency (number of irrelevant files you have to go through before getting to the file you want) against the baseline and then survey the users on their understanding of the features and their perceived cognitive load to see if we've improved both speed and understanding.

**Technical approach and scope:** Our MVP takes a public Git repo URL and analyses a specific commit. A built in Python AST will parse the imports and symbol names via a language neutral analyser interface. A resolver will determine whether each import is an internal or external library. The symbols and artefacts will be stored in a graph database. A Python API will feed the frontend with a file explorer, an interactive graph and a search bar to search the repo (e.g. for a specific filename or symbol). An algorithm will determine the priority ranking of each file and justify each suggestion. The order of output is a suggestion and not the order in which the repo would execute. The cached data will be determined by the URL and the commit that is provided. We will be implementing ingestion, parsing, graph schemas and a general purpose API in weeks 1-2. We will then go on to implement and iterate on the codebase analyser, the mapping, the search feature and the source data linking in weeks 3-6. We will then carry out user evaluation, error cleanup and deployment in weeks 7–9. Git history and broader summaries are stretch goals. Potential problems will be cross layout imports, graph sync and creation and UI design.

**Major features:**

1. Repository ingestion via ᴜʀʟ and commit (P0): If the user provides a public Git repository ᴜʀʟ and a commit then RepoLens will process that without actually running the code. All auto-generated files are stripped out of the analysis and the pertinent information is cached.  
2. Python import and symbol extraction (P0): For each file in the codebase we'll be classifying all the imports as either internal or external libraries and creating a list of symbols.  
3. Interactive dependency map (P0): The ᴜɪ will enable much easier file browsing by providing an interactive graph of all the files, with the files grouped by module name and similarity.  
4. Feature search with ranked reading list (P0): user enters a keyword and RepoLens queries the codebase for that term (looking at filenames, symbols, class members, imports, docstrings and comments). The frontend then presents the highest priority results first.  
5. Source code links (P1): each file/symbol has a link to the exact file in the repository.  
6. Proper handling of unsupported inputs (P1): Invalid inputs (e.g. large non-public/non-Python codebases, invalid URLS) will result in meaningful and useful error messages rather than the app crashing.

**Test plan**

* *Test-automation infrastructure*  
  * Frontend: Vitest with React Testing Library. The tests live next to the code that they're testing and use a mocked API so there's no need for a backend.  
  * Backend: pytest. Tests are in backend/tests and cover search, the graph store and the API routes.  
* *Justification*  
  * Pytest is the standard Python test tool (tests are plain functions with assert and it works with the FastAPI test client).  
  * Vitest uses the exact same Vite setup as the app (no additional config required) and the React Testing Library tests the UI the way a user would see it.  
* *How to add a test*  
  * Backend: Create backend/tests/test\_\<feature\>.py with test\_\* functions and run python \-m pytest in the backend/ directory.  
  * Frontend: Create \<Name\> .test.tsx adjacent to the component; run 'npm test' in frontend/.  
* *CI service and how it's all linked:* GitHub Actions. GitHub will automatically run the workflow files that are committed into .github/workflows/ (frontend.yml, backend.yml and release.yml) so no other account or setup is required. The results appear as checks on each PR.  
* *Why GitHub Actions:* Our code's already on GitHub, it's free for public repos and unlike Travis or CircleCI it doesn't require a separate account.  
* Tests run in CI  
  * Frontend: lint, format check, typecheck, all Vitest tests and the build  
  * Backend: all pytest tests on the pinned Python 3.12 with locked dependencies, plus a compatibility run on 3.11 (the minimum) and 3.14  
  * Image: build the Docker image, run the backend tests inside it, and smoke-test the running container  
* *What triggers CI:* Opening/updating a PR or pushing to main when the change is to frontend/ or backend/. Workflows can also be run manually from the Actions tab. The release workflow runs on every push to main and on PRS that change the image; on main it also publishes the image to the GitHub Container Registry and automatically redeploys the hosted demo at https://repolens.redbush-60009948.canadacentral.azurecontainerapps.io/.

**Stretch goals**

* Support a second language (P2)  
* Support other Git hosts e.g. GitLab (P2)  
* Private repos via GitHub sign-in (P2)  
* Git history for version analysis (P2)  
* Generated-text file summaries (P2) \- Implemented

**Use cases**

1. Analyze a public repository by ᴜʀʟ and commit   
   1. Actors  
      1. A new contributor (e.g. student, ᴏꜱꜱ newcomer) using RepoLens in a browser  
      2. GitHub, which hosts the repository snapshot and the RepoLens backend, which manages ingestion, analysis and graph storage  
   2. Trigger: User enters a repo URL (optionally with commit branch or tag) and hits Analyse.  
   3. Preconditions  
      1. The user has a browser and a working internet connection.  
      2. The repo is publicly hosted on github.com and contains the Python source files.  
      3. After filtering we're down to ≤ 5,000 Python files (within the MVP limit).  
      4. GitHub can be reached.  
   4. Postconditions  
      1. Repo is analysed at resolved commit ꜱʜᴀ; result is cached under (repository, ꜱʜᴀ) for 24 hours.  
      2. Graph store has every analysed file, module, import (marked as in-/external) and symbol.  
      3. The user sees the file explorer, the dependency map, the search bar and the summary which lists the files that were excluded from analysis and the files that couldn't be parsed.  
      4. There's no code from the repo being run.  
   5. Steps  
      1. The user provides a repository URL and may optionally provide a commit branch or tag.  
      2. Frontend matches it against github.com/\<owner\>/\<repo\> and then enables the Analyze button.  
      3. User presses Analyse. The front end displays a progress indicator.  
      4. The backend does a lookup (repository, commit) in the cache. Doesn't find anything.  
      5. Backend will resolve the requested commit to a sha. If no commit is given it will use the head of the default branch.  
      6. The backend downloads a source snapshot at that sha from GitHub as files and it doesn't run any repository code, hooks or build scripts.  
      7. The backend strips out the auto-generated and vendored files (e.g. the auto-generated protobuf modules, the build output, node\_modules, \_\_pycache\_\_ etc) and treats those as excluded.  
      8. Backend takes each Python file that's left over from the ᴀꜱᴛ parser and parses it, extracting the imports and symbols.  
      9. The Resolver treats each import as internal if it resolves to a file within the repository, or as external if it's part of the library or a third party.  
      10. Backend stores the files, the modules, the imports, the symbols in the graph store and they're cached for 24 hours.  
      11. The frontend swaps out the progress bar for the explorer, map, search and summary.  
   6. Extensions and variations  
      1. If the ᴜʀʟ has a trailing slash, a .git suffix or is of the form /tree/\<branch\> then the frontend will normalise it to the base repo ᴜʀʟ. The branch is used as the requested commit.  
      2. If there's a cache hit for (repository, ꜱʜᴀ) then steps 6–10 are skipped. The result is loaded from the cache. The summary will show the age of the cached analysis.  
      3. If another user is already doing an analysis of the (repository, ꜱʜᴀ) then this request will simply join that analysis rather than initiate a new one.  
      4. If the user has supplied a branch or tag then the backend will resolve that to a sha and the summary will show that sha so the analysis is reproducible.  
      5. If a file has a syntax error it is marked as unparsed, still shows up in the explorer with no dependency edges and is included in the summary. Analysis of the rest of the files proceeds.  
      6. If an import can’t be resolved as internal or as a known library (i.e. a dynamic/relative import that points outside the repo) then mark it as unresolved and display it in the file’s detail panel.  
      7. If the user hits Cancel or closes the tab the backend just throws away the results and caches nothing.  
   7. Exceptions  
      1. Unsupported URL/host: frontend blocks the submission, displays the expected format example and sends nothing to the backend. State remains the same. Input is left for editing.  
      2. Repo not found or private: the backend tells us the repo doesn't exist or is private. It makes it clear that this version of RepoLens only supports public GitHub repos and support for other Git hosts is on the roadmap. The state is unchanged, nothing is cached and the input is as provided.  
      3. Commit, branch or tag not found: the backend will tell you which reference failed and will offer to do a default branch analysis. Nothing is cached.  
      4. No .py files after filtering: the backend makes it clear that RepoLens only supports Python repos in this version. Nothing is cached.  
      5. \> 5,000 files or \>128 MiB: Rejects repo, reports file count / limit, suggests smaller repo. Nothing cached.  
      6. GitHub rate limited: the backend throws away the partial download and returns an error with a Retry button. State: nothing cached.  
      7. Unexpected analysis failure or timeout: the backend tosses the graph data so that no partially analysed repo gets cached and the frontend just shows the generic error with a Retry button. State: nothing cached, details logged for the team.  
2. Search for a feature and get a ranked reading list  
   1. Actors  
      1. New contributor trying to learn how one feature (e.g. authentication) works  
      2. RepoLens backend (search and ranking over the cached graph)  
      3. Trigger: User types a keyword/phrase into the search bar and hits Search.  
   2. Preconditions  
      1. Use case 1 completed for loaded (repository, ꜱʜᴀ); cached analysis has not expired.  
      2. The explorer, the map and the search bar are all there.  
   3. Postconditions  
      1. Show a ranked reading list. Each entry has a position, a file path and a rank rationale, plus a link to the source.  
      2. Files that match the query are highlighted on the map and all the others are dimmed.  
      3. Stored graph and cache are unaltered. The list is as per the loaded commit.  
   4. Steps  
      1. The user types in and submits a query via the search bar (e.g. 'authentication').  
      2. The frontend strips the query and passes it on to the backend with (repository, šha).  
      3. The backend matches it against file names, symbols, class members, imports, docstrings and comments in the graph.  
      4. Backend ranks the matching files by query relevance and by their role in the dependency graph, which is why files that the other results depend on are surfaced earlier. The result is reading order (not execution order).  
      5. For each file the backend produces a one line reason which cites the evidence (e.g. "defines login\_user; imported by 4 other matching files").  
      6. Backend returns an ordered list with the intention of having a response in under 1 second for the repository.  
      7. Frontend renders reading list with highest-priority files  
      8. Frontend highlights the files that match on the dependency map. Dims all the others.  
      9. The user looks at the list and selects an item to view it.  
   5. Extensions and variations  
      1. User enters words: treated as separate terms. Files containing more of the terms rank higher. Stop words (i.e. where, do, the etc) are ignored so a plain question will only search on its topic words.  
      2. User submits a query before the results from the previous query have returned: the frontend simply ignores the late response from the prior query so the list is always in line with the latest query.  
      3. User clears the search bar: the reading list closes, the highlighting disappears and the map view is restored.  
      4. Query matches no files: the frontend displays "No files match '\<query\>'" with suggestions (perhaps you meant a word, a function or a class name). The map retains its default view.  
      5. \> 20 files match: frontend shows the first 20 and a 'Show more' control which loads another 20\.  
      6. User expands the entry reason to see all the matching symbols/imports/comments in that file.  
   6. Exceptions  
      1. Whitespace only query: Don’t send the request, just show the "enter keyword” hint. State: unchanged.  
      2. Query \> 200 chars: Frontend rejects it with a message saying the limit has been reached. Previous results are retained.  
      3. Cached analysis expired/evicted: Backend says so; frontend displays 'Reanalyse with ᴜʀʟ and commit' (Use Case 1). The current view remains on screen. No results are shown for the new query.  
      4. Backend error or no response within 5 seconds: frontend displays an error banner with a Retry button. State: previous results and highlighting are as before. The stored graph is unaltered.  
3. Explore the dependency map and open a file’s source   
   1. Actors  
      1. New contributor trying to understand how files in a repo relate to each other  
      2. GitHub (serves the source file the user opens)  
   2. Trigger: The user clicks on a module group, a file in the map/explorer or a reading list entry.  
   3. Preconditions  
      1. Use case 1 has finished for the loaded repo and sha and the analysis is still cached.  
      2. The map is rendered. Search results (Use Case 2). May not be present.  
   4. Postconditions  
      1. The file in question is selected, together with the files that it imports and the files that import it.  
      2. A detail panel will show the file path, module, symbols, internal imports, external libraries and the files that import it.  
      3. The source of the file is opened in a browser tab at the commit we're looking at on github.com.  
      4. The RepoLens tab keeps the repo, the results and the selection so you can keep going.  
   5. Steps  
      1. The user sees the dependency map with the files grouped into collapsed module nodes.  
      2. User clicks on a module node. It then expands to show its files and the import edges between them.  
      3. User clicks on the file node. The frontend then marks that file as selected, highlights its dependencies and dependents and dims out all the other nodes. (External libraries are listed in the detail panel, not as nodes.)  
      4. The detail panel opens up with the file path, the module, the symbols, the internal imports, the external libraries and an "imported by" list.  
      5. The user clicks "Open source" in the panel.  
      6. The browser opens github.com/\<owner\>/\<repo\>/blob//\<path\> in a new tab, pinned to the commit that was analysed.  
      7. User returns to the RepoLens tab. Selection, expanded modules and results are all still there.  
   6. Extensions and variations  
      1. The user can zoom, pan or drag the nodes. There's a Reset view button which will restore the default layout.  
      2. User selects a file from the explorer tree: the map expands its module, pans to the node and selects it.  
      3. The user selects the file from a reading list entry: again the same selection. The panel shows the file’s position and reason from the list and has a "Next in reading order" button.  
      4. Click the file in the panel’s “imports”/“imported by” list: the selection will move to that list and the panel will update.  
      5. User clicks symbol in panel: Opened GitHub link includes line № of symbol’s definition.  
   7. Exceptions  
      1. Selected file unparsed due to syntax error: Panel warns dependency info’s unavailable, lists no imports; does provide a source link. State: the selection. The file has no edges on the map.  
      2. Selected file has no imports nor importers (Panel says so, map shows the node alone). No error.  
      3. Map can’t render in 10 seconds / browser can’t draw it: frontend falls back to explorer and list view with a message. All files remain selectable and linkable. State: analysis data intact.  
      4. Browser blocks tab: the URL is shown in the frontend as a directly clickable link. State: unchanged.  
      5. GitHub returns 404 (repo deleted/private, commit was removed) \- GitHub’s 404 page is what's shown in the tab. RepoLens can’t anticipate this so the panel just shows the path. Commit ꜱʜᴀ so the user can find the file some other way. State: RepoLens tab is unaffected.  
      6. Cached analysis expires as the user is exploring: the next selection will say 'analysis expired' with a Reanalyse button (Use Case 1). The current map will remain visible but will be read only until reanalysis.

**Non-functional requirements**

*Performance/latency:* Support a Python repo up to 5,000 files (≈ approx 100k lines of code) and 128 MiB to complete the initial ingestion, symbol parsing and dependency construction in 3 minutes. The codebase state is then cached and search results should appear in 1 second with the graph rendering in 2\. You can verify this by running RepoLens on a range of repos of increasing size, and the initial and cached times should be at the baseline.

*Security/privacy*: RepoLens must do all its code analysis via static parsing using ASTS only. It must never actually execute any code from the repos that it's analysing. It must never store any credentials or personal information and any cached repos must be stored for a maximum of 24 hours. We'll go through the code to ensure we're not calling exec or importing on any of the files we're analysing. We'll submit a test repo which contains malicious code that would have the effect of accessing internal data if it were executed and ensure that no such side effect occurs. All malformed/unsupported URLS must be rejected with clear error messages.

*Usability/accuracy:* A new user should be able to intuit all the features (symbol/feature search, reading list, file nav etc) in 2 minutes. The system should be able to classify internal, external and other dependencies 95% of the time and should not crash or otherwise fail on syntax errors. We’ll validate this via user surveys/studies (timing users to see how long it takes them to learn the system) and by running the parser on broken code to ensure it doesn't produce any errors.

**External requirements**

*Robustness*: Anticipate invalid input (malformed URLS, unsupported hosts, non-Python codebases, large or empty repos), deal with it in a way that doesn't crash, and let the user know what they need to do to fix it. Have a list of potential error scenarios, write tests for them and make sure the backend returns a well structured error report.

*Accessibility*: the final project will be accessible to anyone who has a modern browser and an internet connection on any device. No account creation is required and there is no need to download or install an app.

*Development*: Our README will have a comprehensive set of setup and development instructions enabling a new dev to build and run the system locally. It will contain the dependency requirements, server setup and architecture documentation. There will be a Docker image that runs the whole app with a single command (docker compose up) and the dependency versions will be locked.

Scope: We've got a MVP to build in 9 weeks. That's only for Python repos. Version control analysis, the broader summaries and all the other language support are all out of scope for the initial build (i.e. stretch goals). The architecture will be modular so we can work in isolation.

**Team process**

*Tue*: meet to go over the work, raise any issues and assign the weekly tasks. Thu: check progress, discuss any issues. All communication via WhatsApp. Any key decisions in a GitHub issue or this document.

Use GitHub to manage the code, assign tasks and review changes as you go to implement. Each task should have an owner and a list of things to do to complete it. Each member works on their own branch and a colleague will review a pull request before it gets merged.

Python’s ast parser parses code without actually running it. It and the host sit behind interfaces that we can swap out (e.g. to add a language, or GitLab support) without having to re-write any of the other components. FastAPI handles the front and back end and provides API docs. React drives the UI, Flow renders the graph. We'll pick our graph storage in the first week based on our queries and settings.

GitHub Actions do the tests and builds on the PR stage. The README covers installation, execution and the contribution process. A Docker image is built, tested and published by GitHub Actions which then runs the entire app.

**Role choice rationale**

*Austin*: GitHub familiarity will be useful in the respect of ingesting the repos. Will ensure the safe transfer of the requisite files into the rest of the system.

*Shashank*: Python and backend systems experience is very much in line with an analysis role. He can do the import and symbol extraction, parser testing and backend integration.

*Amogh*: Having a background in data structures is relevant to the graph role. We'll be using that to structure the repo relationships and make them searchable and visible.

*Abhinav*: Interest in algorithms is very much in line with the search and reading-rec roles. That's all about developing ranking heuristics and then assessing how well they work.

*Levi*: Frontend dev experience is suitable for the role. Will use that to present the backend’s analysis in a friendly way.

*Dylan*: Experience in project specification and technical writing makes you very much the sort of person who would be suited to a product management and evaluation role.

**Major issues**

*Bad import analysis*: projects use different structures and incorrect relationships can be very confusing to the user. We must be clear about any unresolved imports and we must be clear about any unsupported patterns.

*Uninformed maps or reading paths:* If you've got too many map entries you're just going to be overwhelmed. Search results can point to the wrong file. You've got to modularise the files, show the extra information that's required and explain the recommendations. Need to test externally to catch the confusing results early on.

*Problems with GitHub or with large repos:* These can all impede analysis. Need to deal with timeouts, have repo size limits, cache the results and provide sensible error messages. Local test repos allow us to work in isolation from GitHub.

*Integration*: The components can have different IDS and different responses. Need to agree on the common formats right at the outset, need to discuss any changes and need to do end-to-end testing from week 3\.

**Risk assessment**

* *Keyword search gives us useless lists:* That a graph is of no use if your queries end up returning the wrong set of files. It only matches on filenames, symbols, class members, imports, docstrings and comments. It needs to be tested on actual repos. To measure this at week 4, Abhinav and Shashank will be labelling the correct set of files for a number of queries on 3 different repos and we'll be comparing the precision of our top 5 against a basic grep (filename) baseline. \[Measured: top-5 precision 0.263 (up from 0.211) vs grep at 0.042\]  
* *Import classification fails on real project layouts:* source layouts, namespace packages, re-exports from init.py and dynamic imports can't be resolved statically. We've only tried it on hand crafted examples so far \[now with real repo tests\]. We'll generate test data sets for each source layout and manually check real repos to get an accuracy figure before we measure week 7 against our 95% target. A higher than expected unresolved import rate will mean we've missed some patterns.  
* *Parallel components don’t mesh*: Each dev is going to be coding their module behind a different interface. A small thing like a path format can break the whole pipeline. The OpenAPI schema is our single source of truth. Any change should be initiated via a GitHub issue and agreed upon by a teammate. From week 3 we run our small repo end to end test via ᴄɪ. If that test fails or there's no GitHub issue about the schema change then there's drift\!  
* *GitHub limits or large repos will eat up the time budget*: Rate limit and repos approaching 5,000 files are likely to take over 3 minutes. Rather than download individual files we'll download one archive and then limit the size of the files and the timeouts. Caching will be on (repo, sha). Austin will do a benchmark of ingestion speed for ever larger repos from week 4\. If we fail then we'll either parallelise the parsing, reduce the number of files or use a token from the server side via an environment variable.  
* *Map is too slow or too cluttered:* React is going to have a right old time with that many nodes. Start off collapsed and have the external libraries outside the graph. Levi will be benchmarking a max file repo against the 2 second target by week 5\. If that doesn't work then we fall back to the explorer/list view.

| M1 (wk 2\) 8⁄10 Pipeline prototype | Austin: Download by ꜱʜᴀ Shashank: Parse sample repos Amogh: SQLite schema, save/load Abhinav: Search output format, basic matching Levi: Screen prototypes |
| :---- | :---- |
| M2 (wk 3\) 5⁄10 One use case, end-to-end | Austin: File filtering and size limits Shashank: Relative imports, unparsable files Amogh: Graph, file-detail endpoints Abhinav: Ranked results with reasons Levi: Real repo in explorer and map |
| M3 (wk 4\) 6⁄10 First public version | Austin: Cache reuse Shashank: Import verification Amogh: Module groups, source links Abhinav: Reading paths Levi: File panel, GitHub links Dylan: Walkthrough with outside students |
| M4 (wk 6\) 8⁄10 MVP checklist | Austin: Error, cache-expiry tests Shashank: Real-repo accuracy, syntax-error checks Amogh: Graph, source link validation Abhinav: Comment search, no-result handling, ranking checks Levi: Loading, empty, error screens; map benchmark Dylan: Acceptance checklist |
| M5 (wk 7–8) 8⁄10 Study complete | In Progress Measure timings, accuracy; fix issues Dylan: Comparison study, ʀᴇᴀᴅᴍᴇ build test Everyone: Improve \+ validate search  |
| M6 (wk 9\) 5⁄10 Release | Austin, Shashank: Final tests, limitations Amogh, Abhinav: Interface docs, final tests Levi: Test deployed interface Dylan: Confirm public url, finish docs |

**Test plan and bugs**  
Cover reliability, import/ranking accuracy, safe ingestion, invalid input, timing targets, etc.

* *Unit*: Each owner writes tests for their own component. GitHub Actions runs them on every pull request. A ᴘʀ with a failing check is not merged.  
* *System*: Test the pipeline on two small hand-written reference repos and larger public repos of known size and results, including exceptions in use-cases (private, no Python, \> 5,000 files, rate limited, cache expired). The malicious test repo ensures nothing analyzed is executed. Measure time to ingest, search, and render up to 5,000 files. For each reference repo, write down the expected imports, symbols, and reading order by hand before the first run, then compare with output. So far, ᴄɪ checks search and the ᴀᴘɪ against two small hand-built references; other system tests start once ingestion and the analyzer are built.  
* *Usability*: Unaffiliated students test the product in week 4, trying to perform one task set independently. In weeks 7–8, participants do two tasks with GitHub search and two with RepoLens. Measure time spent to reach the right file and number of irrelevant files opened; also survey. In week 8, a participant clones and builds the project using the README.

Bugs are reported in GitHub Issues, labeled by component affected, with a description of the problem, reproduction steps, triggering repo, and commit hash.

**Documentation plan**

The README describes setup, testing, usage, and contribution (validated with week 8 outside reviewer). A small dev guide in the repo notes architecture and code conventions, referenced to this document. FastAPI auto-generates the API documentation. The app itself includes error messages, searching hints, and a small user guide on the landing page.

**Software architecture**

Client-server system with a pipeline backend. React client talks to a FastAPI backend over ʀᴇꜱᴛ, which analyzes a repo once (ingest, parse, resolve, store for later requests). Each stage sits behind an interface for modularity/extensibility.

**Components**

* *Web client*: UI state for file explorer, interactive dependency map, search bar, ranked reading list, file detail panel, and GitHub source links.  
* *API layer*: FastAPI service that validates input, starts analyses, routes requests, and converts every failure into one structured error report. In the Docker image it also serves the built frontend from the same origin, with the ᴀᴘɪ under /api.  
* *Ingestion service:* Resolves branch or tag to a commit ꜱʜᴀ; downloads snapshot without running repo code; removes generated/vendored files; enforces 5,000-file limit.  
* *Analysis service:* Parses each file into imports (classed as in-/external / unresolved) & symbols, plus class members, docstrings and comments.  
* *Graph store:* Persists files, symbols, imports, and edges; answers neighbor/lookup queries.  
* Search and ranking service: Matches a query against filenames, symbols, class members, imports, docstrings and comments, ranks the results and writes a one-line reason for each file.  
* *Cache manager:* Keys results by (repository, ꜱʜᴀ), expires them after 24 hours and merges duplicate in-flight requests for the same key.

**Interfaces**

Client to API (REST/JSON). All errors use the shape {code, message, hint}. A malformed analysis id gets 404 ANALYSIS\_NOT\_FOUND.

* **POST /analyses with {url, ref?}**: Starts/reuses {analysisId, sha, status}.  
* **GET /analyses/{id}**: Status, progress, summary (files analyzed, excluded, unparsed)  
* **GET /analyses/{id}/graph**: Module groups, file nodes and import edges  
* **GET /analyses/{id}/files/{path}**: Detail panel data (symbols, internal and external imports, importers, source link)  
* **GET /analyses/{id}/search?q=**: Ranked reading list with a reason for each file  
* **GET /health**: {status: "ok"} while the graph store responds; used by the Docker health check

Between backend components, only GraphStore touches the database.

* **RepoSource**: fetch(owner, repo, ref) returns Snapshot(sha, files). (The MVP has only GitHubSource. Git hosts like GitLab can be added without changing other components.)  
* **LanguageAnalyzer**: analyze(file) returns FileAnalysis(imports, symbols, members, comments, parse\_ok). The ᴍᴠᴘ has only PythonAnalyzer. FileAnalysis holds only plain records (imports, symbols, members, comments), so no ᴀꜱᴛ types leave the analyzer.  
* **ImportResolver**: classify(import, file, repoIndex) returns {kind, target}, where kind is internal, external, or unresolved.  
* **GraphStore**: save(analysis), get\_graph(id), get\_file(id, path)  
* **SearchService**: search(id, query) returns a list of RankedFile(path, score, reason) and reads only from GraphStore.  
* **Cache**: get(repo, ꜱʜᴀ), put(…), evict\_expired(). ᴀᴘɪ layer checks it before ingestion.

**Data**

All data lives in one SQLite database (no separate server). The dependency graph is the File rows plus the internal Import rows, which act as edges. Tables are STRICT, with CHECK constraints on columns that have a fixed set of values. A database from another schema version is rebuilt, since it is only a 24-hour cache. In Docker the file sits on a volume, so analyses survive restarts.

* **Analysis**: id, repo, sha, status, created\_at, expires\_at, counts (analyzed, excluded, unparsed)  
* **File**: id, analysis\_id, path, module, parsed, line\_count  
* **Symbol**: id, file\_id, name, kind (function, class, variable), line  
* **Import**: id, file\_id, raw\_name, kind (internal, external, unresolved), target\_file\_id, target\_package  
* **Comment**: id, file\_id, line, text, kind (comment, docstring)  
* **Member**: id, file\_id, owner, name, kind (method, attribute), line  
* **Not stored**: repo source code (delete snapshot after parsing; view source on GitHub); credentials; user data. Delete rows after expires\_at. Don’t save partial/failed analyses.

**Assumptions**

* Input is a public, Python-only Git repo on GitHub with ≤ 5,000 files after filtering.  
* Static analysis of import structure is sufficient. Runtime behavior is out of our scope.  
* Keyword matching over names, symbols, comments is good enough for feature search.  
* One backend instance, so a local SQLite file works as both store and cache.  
* Analysis is a one-time cost (target 3 minutes); all later steps read stored data in seconds.

**Architecture decisions and alternatives**

*SQLite instead of a dedicated graphDB*: No setup; easy to test; one-hop queries (imports and importers) meet our timing targets. GraphStore lets us swap backends later.  
Alternative: Neo4j. Pros: Multi-hop queries (within 3 imports of a file) are simple; graph algorithms are built in. Cons: Separate server to run, deploy, secure; harder for new devs to set up locally; heavy for graphs ≤ 5,000 files.   
*Python AST behind a LanguageAnalyzer interface*: In the standard library; accurate for Python. Set up this way, an extra language needs a new analyzer, not a rewrite. Alternative: Tree-sitter for all parsing. Pros: One approach covers many languages. Tolerates syntax errors better. Cons: Heavier dependency; nodes less convenient than Python's typed AST; import resolution still needs lang-specific rules, so it saves less than it seems.

**Software design**

***Shared types:***

* RepoLensError: Every failure is raised as this. Carries data on how and why the failure exists, like the error code. Shared across the whole codebase.  
* Data types (Snapshot, SourceFile, FileAnalysis, ImportRecord, SymbolRecord, ResolvedImport, RankedFile): Passed between components for modularity. Holds plain data (no ᴀꜱᴛ nodes), so parser can change without touching other components.

***Backend layout***

backend/repolens/  
├─	api/	FastAPI routes, request validation, error handling, production server  
├─	pipeline/	orchestrates one analysis from start to finish  
├─	ingestion/	repository download, filtering, limits  
├─	analysis/	parsing, import classification  
├─	graph/	SQLite persistence, graph queries  
├─	search/	matching, ranking, reason text  
├─	cache/	(repository, ꜱʜᴀ) cache, expiry, in-flight merging  
└─	common/	shared data types, error model

**api (API layer)**

* *Routes*: Defines the 5 endpoints (POST /analyses, GET /analyses/{id}, /graph, /files/{path}, /search). Contains no logic, only delegates to the proper service.  
* *URLValidator*: Checks input against github.com/\<owner\>/\<repo\> (or other supported platforms) and normalizes it. Run before any network calls.  
* *QueryValidator*: Trims searches; rejects empty, large, and whitespace-only input.  
* ErrorHandler: A FastAPI exception handler; takes an error, creates a RepoLensError.

**pipeline (orchestration)**

* *AnalysisPipeline*: Runs one analysis in this order: cache lookup, resolve hash, download snapshot, filter, parse, handle imports, store/cache. Reports status continuously; failure at any stage discards partial data. Deletes snapshot when done.  
* *AnalysisStatus*: Tracks any queued, running, completed, or failed analysis. Read with an ᴀᴘɪ, GET /analyses/{id}.

**ingestion (file ingestion)**

* *RepoSource*: Interface holding the data about a repo. You can get a snapshot of the codebase from an instance of this. (Designed as an interface to support future Git hosts.)  
* *GitHubSource*: Implements RepoSource. Takes a branch/tag, matches it to a commit hash, and downloads the code at that hash. Never runs or builds that code. Enforces timeouts and size caps. Throws RepoLensError (e.g. rate limits, 404s).  
* *FileFilter*: Removes auto-generated files; keeps only necessary files in the snapshot.  
* *SizeGuard*: Enforces the 5,000-Python-file limit after filter by raising RepoLensError.  
* *SnapshotCleaner*: Deletes snapshot directory after a completion (success or error).

**analysis**

* *LanguageAnalyzer*: Interface, for potential future language support.  
* *PythonAnalyzer*: Implements LanguageAnalyzer for Python, using the built-in ast module. Extracts imports, nested functions, classes, variables, class members, docstrings, comments. Any error marks the parse as false so that one bad file doesn’t halt analysis. Never runs any code.  
* *RepoIndex*: Built once per analysis. Maps module names and paths to files, to maximize lookup speed.  
* *ImportResolver*: Analyzes imports and marks if it is internal, external, or otherwise.  
* StdlibCatalog: List of standard module imports (to know if imports are external).

**graph**

* *GraphStore*: This interface saves repo data post-analysis to the database.  
* *SqliteGraphStore*: Implements GraphStore on a single file. Write the analysis in one process, so that a failed analysis doesn’t lead to partial data.  
* *Schema/Migrations*: Defines schema tables: Analysis, File, Symbol, Import, Comment, Member. No migrations: a version mismatch rebuilds the database.  
* *ModuleGrouper*: Groups files into module nodes by proximity for a smaller map view.

**search**

* *SearchService*: Interface lists RankedFile types, reading from GraphStore.  
* *QueryParser*: Splits a query into tokens, so multi-word queries can match on files.  
* *Matcher*: Finds response files by filename, symbol name, class member, import name, docstrings, or comments.  
* *Ranker*: Ranks candidate files based on the match with the query, and also accounts for each file’s position in the dependency graph. Produces a reading order.  
* *ReasonBuilder*: Justifies each result in one line, citing evidence. Gives a full match list.

**cache (cache manager)**

* *Cache*: Stores past results, logged by (repo, ꜱʜᴀ). Treats expired entries as a cache miss. Logs any corrupted or unavailable data as a miss.  
* *Registry*: Keeps a map of running analyses on the same repo/ꜱʜᴀ.  
* *ExpiryJob*: Scheduled clearing, calling evict\_expired() on repo data cached for \> 24 hr.

**Frontend layout**

frontend/src/  
├─	api/	typed ʀᴇꜱᴛ client  
├─	state/	app state (analysis, selection, search)  
├─	components/	ᴜɪ pieces  
└─	pages/	landing page, analysis page

* *ApiClient*: Wraps ᴀᴘɪ endpoints; handles errors. Can cancel in-flight requests.  
* *AnalysisStore*: Holds the client’s status, including current repo, ꜱʜᴀ, analysis status, summary, selected file, module, and search results.  
* *RepoInputForm*: ᴜʀʟ input, which validates the ᴜʀʟ format before enabling analysis.  
* *ProgressIndicator*: Shows the current stage of analysis, with a cancel button.  
* *SummaryBar*: Shows files analyzed, excluded, and to-be-analyzed.  
* *FileExplorer*: A tree view of the analyzed files. Selecting a file syncs the map.  
* *DependencyMap*: Map/graph with modules that expand into file area on click. Can highlight files selected and dims unclicked or unrelated nodes.  
* *ListFallback*: A list format used when the dependency map cannot render in time.  
* *SearchBar*: Trims or rejects inputs.  
* *ReadingList*: Gives ranked file results by position. Also provides a link to the source code.  
* *FileDetailPanel*: Outputs file details, including paths, modules, symbols, important, etc. Also provides a link to the source code in the repo.  
* *ErrorBanner*: Displays the hint or message from expected errors.

**Coding guidelines**

*Google Python Style Guide*: Maintained by an autolinter which will be applied periodically. This parses each file into an AST to check any code style violations, including naming conventions, docstrings, and complexity.

