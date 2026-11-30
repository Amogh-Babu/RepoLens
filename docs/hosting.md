# Hosting the RepoLens demo

The hosted demo runs on a free
[Hugging Face Space](https://huggingface.co/docs/hub/spaces-sdks-docker)
(2 vCPU and 16 GB of memory on the free CPU basic hardware, no credit card).
The Space doesn't build RepoLens:
[`deploy/huggingface/Dockerfile`](../deploy/huggingface/Dockerfile) starts
from the image the release workflow publishes to GitHub Container Registry,
so that image must stay public.

## One-time setup

1. On Hugging Face, create a new Space with the **Docker** SDK and the
   **Blank** template, on the free **CPU basic** hardware.
2. Create a Hugging Face access token with **write** permission (Settings →
   Access Tokens).
3. In this GitHub repository (Settings → Secrets and variables → Actions),
   add a secret `HF_TOKEN` with that token and a variable `HF_SPACE` with
   the Space's name, such as `your-name/repolens`.
4. Optional, in the Space's settings: add `GITHUB_TOKEN` as a secret to raise
   GitHub's API limit, and for AI, `OPENAI_API_KEY` as a secret and
   `REPOLENS_AI_ENABLED=true` as a variable. Read
   [Hosting publicly](../backend/README.md#hosting-publicly) first: every
   visitor's AI calls are billed to that key.
5. Run the **Release** workflow by hand from the Actions tab, or push to
   `main`.

## How deploys work

On every push to `main` that passes the release workflow, its last step
copies `deploy/huggingface/` into the Space repository, with the `FROM` line
pinned to that commit's image tag. The new commit makes the Space rebuild.
Without `HF_TOKEN` and `HF_SPACE` the step is skipped. Edit
`deploy/huggingface/` here, not the Space: the next deploy overwrites the
Space's files.

## Limits of the free Space

- **No persistent storage.** The Space keeps its SQLite store in `/tmp`, so
  analyses are lost when the Space restarts or wakes up. They would expire
  after 24 hours anyway.
- **Sleep.** A Space without visitors for about two days goes to sleep; the
  first visit after that waits for it to start again.
- **One instance.** The per-visitor AI limits are counted in memory, which
  works because a Space runs a single container. They reset on a restart.
