# Security policy

## The threat model, in one sentence

**Anyone who can write to the queue repository can run code on the machine that runs the worker,
with that user's permissions.** That is the product, not a bug — which is why the queue must be
private and reviewed.

## If your queue or webhook leaked

1. Stop the worker: kill the process or `systemctl --user stop auto-pickle`.
2. **Remove the worker's credentials** from that machine (`gh auth logout`, revoke tokens,
   remove deploy keys), and rotate any secret that lived in `.env`.
3. Audit `git log dispatch/pending` for anything you did not write. Results of those jobs are
   in `dispatch/done`; their `stdoutTail` may show what ran.
4. Rotate the webhook URL (delete and recreate it in Slack/Discord).
5. Delete `.auto-pickle/browser-profile/` and log in again by hand — the profile holds live
   sessions.
6. Only then re-enable the worker, on a clean machine if you are unsure.

## Supported versions

| Version | Supported |
|---|---|
| 0.1.x | ✅ |

## Reporting a vulnerability

Please **do not open a public issue** for a vulnerability. Use GitHub's private reporting:
*Security → Report a vulnerability* in this repository, or email the maintainers listed in
`pyproject.toml`. Include the version, platform, a minimal reproduction, and what an attacker
gains. We aim to acknowledge within 72 hours.

Good reports for this project look like: a job JSON that escapes `paths.allowedRoots`, a way to
make `shell_task` start a binary that is not allow-listed, a redaction pattern that misses a
common token shape, or a race that lets two workers run the same deploy.

## What is explicitly out of scope

- Running untrusted jobs on purpose, then complaining that they ran.
- The worker doing what the queue says while the queue itself is public.
- Sites blocking automation. `auto-pickle` runs on your connection and your profile; it does not
  defeat CAPTCHAs, and using it may violate a site's terms. Follow the terms.

## Hardening checklist

- [ ] Queue repository is **private**; only people you trust can push.
- [ ] Branch protection on `main`; `dispatch/pending` changes arrive as pull requests.
- [ ] `exec.shellAllowlist` contains only what you need. Never `bash`, `sh`, `curl`, `powershell`, `cmd`.
- [ ] `paths.allowedRoots` is the repository (or a narrower directory), never `~` or `/`.
- [ ] `exec.claudeArgs` uses the least permission mode you can live with.
- [ ] Secrets live in `.env` (`env:NAME` references in `config.json`), never in the repo.
- [ ] The worker runs as a normal user, never as root/Administrator.
- [ ] The machine is one you control; shared or family computers are a bad host for a profile
      that holds live logins.
- [ ] `auto-pickle doctor` is clean, and `logs/auto-pickle.log` is reviewed occasionally.

## Built-in controls

| Control | Implementation |
|---|---|
| No shell | `subprocess` with `shell=False` and argv lists only |
| Metacharacter rejection | `platform_utils.split_command` |
| Path confinement | `handlers.base.ensure_allowed` against `paths.allowedRoots` |
| Kind whitelist | `queue.validate_job` + `handlers.REGISTRY` |
| Command allow-list | `handlers/shell_task` |
| Job size / timeout caps | 256 KiB / 24 h |
| Single worker | pid lock with staleness takeover |
| Atomic results | temp file + `os.replace` |
| Secret masking | `redact` patterns + explicit known secrets in logs and results |
| No force push | `git pull --ff-only`, `git pull --rebase` on push |

These reduce the blast radius of mistakes. They do not replace keeping the queue private.
