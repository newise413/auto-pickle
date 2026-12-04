# Pull request

## What and why

<!-- One paragraph. What changed, and what problem it solves. -->

## How it was tested

- [ ] `pytest -q` passes
- [ ] `ruff check .` and `ruff format --check .` pass
- [ ] Tried on a real machine: <!-- macOS 15 / Windows 11 / Ubuntu 24.04 -->

## Checklist

- [ ] Tests cover the change (success, failure, and the interesting edge case)
- [ ] No new runtime dependency (or it is optional and documented)
- [ ] No `shell=True`, no unguarded path access outside `paths.allowedRoots`
- [ ] Docs updated: README table, `examples/`, `docs/TROUBLESHOOTING.md` if it is a new failure mode
- [ ] No personal paths, tokens, webhook URLs or people's names in the diff

## Related issues

<!-- Closes #123 -->
