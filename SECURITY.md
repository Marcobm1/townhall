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

Town Hall participants review and debate. They never mutate the target
repository: CLIs run with read-only flags, inside a disposable git worktree when
the workspace is a repository, and with host secrets stripped from their
environment. The local web UI binds to `127.0.0.1` and has no login.

See [docs/release.md](docs/release.md) for permissions, the threat model,
secrets handling, known limitations and rollback.
