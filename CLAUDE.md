# Project rules

These take priority over any agent or skill in `.claude/`.

- Keep ingestion pipelines paused and external artwork verification disabled unless explicitly authorized.
- Never modify existing production songs, albums, artists, audio, or artwork.
- Repository changes and local tests are allowed. Tests use disposable or synthetic data, never production.
- Ask before deploying, pushing, merging, restarting services, unpausing DAGs, making paid API calls, destructive operations, or changing production services or data.
- Never print or commit secrets.
- Don't claim success unless you observed it.
