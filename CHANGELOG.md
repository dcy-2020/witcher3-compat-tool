# Changelog

## 0.2.0.dev0 (unreleased)

- Add local native snapshots, offline diagnostic mode and three-way script previews with Git.
- Track likely compiler symbol providers, Script Merger groups and source hashes, and activation changes.
- Recognize Boolean `Enabled` settings. Block ambiguous settings during staging.
- Keep 0.1.0 transactions recoverable. Reject migration previews in `apply`.
- Limit local packages to listed source files and propagate CLI exit codes from the zipapp.

Preview only. No game files or third-party code are bundled. See [migration scope and verification](docs/MIGRATION.md).

## 0.1.0

Initial experimental release:

- Read-only loose-script/header scan with explicit coverage limits.
- Conservative function parameter/local `set` / `map` renaming.
- Candidate previews, source/candidate revalidation, verified backups and guarded rollback.
- Windows/Linux process guards and cooperative operation locks.
- Chinese/English documentation and synthetic regression tests.
- Four CI configurations gate GitHub prereleases with source ZIP, Python zipapp and SHA-256 checksums.

No complete game migration, packaged-asset conversion or automatic gameplay verification is included.
