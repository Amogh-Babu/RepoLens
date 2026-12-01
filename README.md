# RepoLens

RepoLens is a web-based code exploration tool that helps onboarding developers get oriented in an unfamiliar codebase.

Given a public GitHub repository and a branch, tag, or commit, RepoLens statically analyzes the source, graphs file and module dependencies on an interactive map, and lists files related to a specific feature. You can quickly find entry points, trace code workflows, and understand file relationships without manually sifting through the directories.

RepoLens does not import, execute, or build code from analyzed repositories.

![RepoLens home page](docs/images/index.png)

![Screenshot of RepoLens graph view and search](docs/images/search.png)

## Try RepoLens

### Try now!

**[https://repolens.redbush-60009948.canadacentral.azurecontainerapps.io/](https://repolens.redbush-60009948.canadacentral.azurecontainerapps.io/)**

### Run locally with Docker

If you'd prefer to run RepoLens locally, you need **Docker Desktop** (Windows/macOS) or **Docker Engine with Compose** (Linux). From the repository root, run:

```bash
docker compose up --build
```

Then open **http://localhost:8000**. Press `Ctrl+C` to stop.

- **Pre-built image:** `docker compose pull && docker compose up`
- **Higher GitHub rate limit:** `GITHUB_TOKEN=your_token_here docker compose up`
- **Health check:** `http://localhost:8000/api/health`

For step-by-step setup and usage instructions, see the **[User Guide](REPOLENS_USER_GUIDE.md)**. To host the public demo on a free Hugging Face Space, see **[docs/hosting.md](docs/hosting.md)**.

### System requirements

- **Minimum:** 2 CPU cores, 2 GB RAM (4 cores / 4 GB recommended). Plan for **1 GB of free memory** for the server.
- **Repository limits:** Up to 5,000 analyzable Python files and 128 MiB of analyzable source.

See [docs/system-requirements.md](docs/system-requirements.md) and the [User Guide](REPOLENS_USER_GUIDE.md) for resource tuning (`REPOLENS_*` variables) and benchmark numbers.

### Using RepoLens in the browser

1. Open the **[live app](https://repolens.redbush-60009948.canadacentral.azurecontainerapps.io/)** (or **http://localhost:8000** if running locally).
2. Paste a public Python GitHub repository URL (e.g., `https://github.com/pallets/click`) and optionally a branch, tag, or commit SHA, then click **Analyze**.
3. Use the **Search Bar** to describe a task in your own words and get a ranked reading list with **Read first**, **Edit here**, and **Tests to run** suggestions.
4. Click any file on the **Dependency Map** or **File Explorer** to inspect its symbols, imports, and pinned GitHub source link.

See the **[User Guide](REPOLENS_USER_GUIDE.md)** for a full walkthrough.

## Optional: AI file summaries and search overviews

RepoLens can generate AI summaries for individual files and search overviews using an OpenAI API key. This feature is **off by default**. To enable it, pass `REPOLENS_AI_ENABLED=true` and `OPENAI_API_KEY` when starting Docker (or set them in a `.env` file at the repository root):

```bash
REPOLENS_AI_ENABLED=true OPENAI_API_KEY=sk-... docker compose up --build
```

For setup details, cost controls, and public hosting limits, see the [User Guide](REPOLENS_USER_GUIDE.md#optional-enabling-ai-summaries), [`backend/README.md`](backend/README.md#ai-file-summaries-repolensai), and [`backend/.env.example`](backend/.env.example).

## Use Cases

- **Analyze a public repository by URL and commit:** Download, parse, classify, and index Python modules into an interactive dependency map.
- **Search for a feature:** Combine keyword matching with local semantic embeddings to get a ranked reading tour.
- **Explore the dependency map:** Inspect module/file relationships, extracted symbols, and pinned GitHub source links.
- **Optional AI summaries & overviews:** Generate source-grounded file summaries and search overviews when enabled.

See **[docs/DEVELOPERS.md](docs/DEVELOPERS.md#operational-use-cases)** for component details and verification steps.

## Develop RepoLens

Running with Docker (`docker compose up --build`) is the preferred way to run RepoLens locally. Changes merged to `main` are automatically built, tested, and deployed to the live app via GitHub Actions (see [docs/DEVELOPERS.md](docs/DEVELOPERS.md#continuous-integration-and-delivery-cicd)). For local development, testing (`uv run pytest`, `npm --prefix frontend test`), architecture, and dependency updates, see:

- **[docs/DEVELOPERS.md](docs/DEVELOPERS.md)** — Architecture, setup, tests, and operational use cases
- **[backend/README.md](backend/README.md)** — Backend configuration and AI options
- **[frontend/README.md](frontend/README.md)** — Frontend dev server and mock mode

### Testing

- **Docker image:** `docker build --target test .` (runs the backend suite in the production environment)
- **Backend:** `cd backend && uv run pytest`
- **Frontend:** `npm --prefix frontend test` (also `run lint`, `run format:check`, `run typecheck`)

See **[TESTING.md](TESTING.md)** for the full testing guide, and **[docs/DEVELOPERS.md](docs/DEVELOPERS.md#tests-and-quality-checks)** for targeted and end-to-end test runs.

## Contributing

Interested in improving RepoLens? Start with [docs/DEVELOPERS.md](docs/DEVELOPERS.md), review [coding-guidelines.md](coding-guidelines.md), and check the [issue tracker](https://github.com/Amogh-Babu/RepoLens/issues).

## Reporting issues

Found a bug or have an idea for RepoLens? Open an issue on the [issue tracker](https://github.com/Amogh-Babu/RepoLens/issues) using the template below:

```markdown
**Summary**
A one-sentence description of the problem or request.

**Type**
Bug / Feature request / Question / Documentation

**Steps to reproduce** (for bugs)
1.
2.
3.

**Expected behavior**
What you expected to happen.

**Actual behavior**
What actually happened, including any error messages.

**Repository analyzed** (if relevant)
A link to the public Python repository, and the branch, tag, or commit if you used one.

**Environment**
- OS:
- Docker version:
- Browser:

**Screenshots or logs** (optional)
```
