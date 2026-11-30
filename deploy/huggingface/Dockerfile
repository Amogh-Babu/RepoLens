# The Hugging Face Space for the hosted RepoLens demo.
#
# The Space builds nothing itself: it runs the image that CI already built,
# tested and published to GitHub Container Registry. On every push to main,
# the release workflow copies this file into the Space repository with the
# `FROM` line pinned to that commit's image tag, which makes the Space
# rebuild. See docs/hosting.md.
FROM ghcr.io/amogh-babu/repolens:latest

# Free Spaces have no persistent disk, and the container may not run as the
# user that owns /data, so keep the store in /tmp. Analyses are lost when the
# Space restarts or goes to sleep; they would expire after 24 hours anyway.
ENV REPOLENS_DB_PATH=/tmp/repolens.db

# The image already listens on 8000; README.md sets `app_port: 8000` so the
# Space routes traffic there.
EXPOSE 8000
