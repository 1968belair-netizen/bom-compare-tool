# Working rules for Claude sessions in this repository

## PRs and CI
- When a PR's acceptance items are met, add the label `automerge`. Don't merge by hand.
  `.github/workflows/automerge.yml` squash-merges it once every check run on the head
  commit is green, deletes the branch, and starts the tests and build workflows on main.
  If a check fails it removes the label and comments the failing check name.
- Never end a turn while your PR's checks are running. Poll them every 60 seconds, up to
  20 minutes: `gh api repos/{owner}/{repo}/commits/{head_sha}/check-runs`.
  - Green: confirm the PR merged (`gh api repos/{owner}/{repo}/pulls/{n}` shows `merged: true`) and report.
  - Red: read the log (`gh run view --log-failed`, or where only `gh api` works:
    `gh api repos/{owner}/{repo}/actions/jobs/{job_id}/logs`), fix, push, add the label
    again if it was removed, and keep polling.
- If it's still not merged 5 minutes after going green, say "STUCK: PR #n green, not merged" in your report.

## Laptop safety
- No thread ever launches, self-tests or rebuilds an .exe on the laptop. Only jacob double-clicks built apps. Threads run the tool from source (`python -m bom_compare`) on the laptop.
- No ctypes or unusual Windows API calls in the app (fonts: use installed fonts only; fall back to Arial).
- Releases are deliberate and versioned. Don't produce new release builds unless jacob asks.

## What may go in the repo (jacob, 2026-12-03)
- Allowed: the Macola server name and database (`BITZERSQL`, `010`). They are the tool's built-in defaults;
  the connection uses Windows authentication, so there are no credentials.
- Never in the repo: passwords, credentials, real BOM exports, real reports, discovery output.
- `config.local.ini` is optional (an override only, gitignored). Nothing may require it.
