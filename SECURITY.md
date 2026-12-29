# Security policy

## Reporting a vulnerability

Please report security problems privately through
[GitHub private vulnerability reporting](https://github.com/Marcobm1/townhall/security/advisories/new)
instead of opening a public issue. Include the Town Hall version, the command or
API you used and what happened. Do not include real credentials or private
repository contents.

## Supported versions

Only the latest released version receives security fixes.

## Security model

Town Hall asks participants to review without editing. For repositories with
a commit, the default review runs in a disposable Git worktree. Some tools,
including `agy`, can write files. When a workspace is requested, the engine
refuses to dispatch if a selected adapter requires isolation and the worktree
is unavailable. The worktree keeps ordinary edits separate
from your checkout but does not restrict access to the rest of the machine.

Town Hall filters [specific environment variables](docs/release.md#6-secrets)
before launching a CLI. Other variables may pass through. The local web UI
binds to `127.0.0.1` by default and has no login.

The [GitHub picker](docs/integrate.md#optional-github-source) uses the local
GitHub CLI session only on loopback. GitHub Pages has no connection to it.
Use trusted repositories. Archive filters do not guarantee secret removal.
Selected providers may receive code and audience comments. Full transcripts
include comments. Do not share secrets or expose the local server to others.

See [docs/release.md](docs/release.md) for permissions, the threat model,
secrets handling, known limitations and rollback.
