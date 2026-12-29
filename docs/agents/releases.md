# Releases

Read before cutting a release or writing a breaking change. The rules are in
[AGENTS.md](../../AGENTS.md).

- Stable: a manual run of `release.yml`.
- Dev build: every push to `main` carrying a `fix`/`perf`/`feat`/breaking commit
  since the last tag publishes `<next>.dev<commits since the last tag>` (e.g.
  `3.17.0.dev4`) to PyPI, with no commit, tag, changelog entry or GitHub release.
  uv skips it unless pinned exactly (`ipor-fusion==3.17.0.dev4`); pip also takes it
  when no stable release satisfies the specifier (`>=3.17` before 3.17.0).
  `fusion changelog` has no section for a dev version.
- Release notes (CHANGELOG.md and the GitHub release) render only commit subjects.
  python-semantic-release's default template (10.5.3) shows the `BREAKING CHANGE:` /
  `NOTICE:` footers of only the first commit per section, so in practice they do not
  reach the notes. Still write them: the `!` bumps the version, and the release
  author uses the footers to edit the GitHub release notes by hand afterwards.
  `NOTICE:` covers e.g. a migration or a new env var or config key. The migration
  guide and README ship in the wheel.
