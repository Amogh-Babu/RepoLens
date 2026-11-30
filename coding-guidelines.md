# Coding Guidelines

## Python (Backend)

RepoLens follows the [Google Python Style Guide](https://google.github.io/styleguide/pyguide.html). We chose it because it is a widely adopted standard with clear conventions for naming, docstrings, import ordering, and readability, and it pairs naturally with the TypeScript guide used on the frontend.

There is no automated Python style linter in CI yet; pull requests are checked with `pytest` and lockfile checks via [`.github/workflows/backend.yml`](.github/workflows/backend.yml) (see [TESTING.md](TESTING.md#backend-python)).

## TypeScript (Frontend)

The React frontend follows the [Google TypeScript Style Guide](https://google.github.io/styleguide/tsguide.html). It provides clear rules on choices like named exports instead of default exports, `const` and `let` instead of `var`, and avoiding `any`, keeping both halves of the codebase consistent.

These rules are enforced automatically with ESLint ([`frontend/eslint.config.js`](frontend/eslint.config.js)) and Prettier ([`frontend/.prettierrc.json`](frontend/.prettierrc.json)) in GitHub Actions on every pull request ([`.github/workflows/frontend.yml`](.github/workflows/frontend.yml)). See [`frontend/README.md`](frontend/README.md#code-style) and [TESTING.md](TESTING.md#frontend-typescript) for the local lint and format commands.
