---
title: RepoLens
emoji: 🔍
colorFrom: blue
colorTo: indigo
sdk: docker
app_port: 8000
pinned: false
short_description: Map and search an unfamiliar Python codebase
---

# RepoLens

RepoLens helps you get oriented in an unfamiliar Python codebase. Enter a
public GitHub repository and a branch, tag, or commit: RepoLens analyzes the
source statically, draws file and module dependencies on an interactive map,
and turns a question like "where is a signature checked?" into a ranked
reading list. It never imports, runs, or builds the code it analyzes.

This Space runs the image published from
[github.com/Amogh-Babu/RepoLens](https://github.com/Amogh-Babu/RepoLens),
and is redeployed from there on every push to `main`. Edit the files in
`deploy/huggingface/` in that repository, not here: changes made here are
overwritten on the next deploy.

This Space has no persistent storage, so analyses are lost when it restarts
or goes to sleep after a period without visitors.
