# Scheduled gathering

> **Audience:** the operator who wants the data gathered every night on an always-on
> machine, so that writing a newsletter or digest only **reads** stores that are already
> there. Tool: [`../schedule.py`](../schedule.py). Example inputs:
> [`../examples/streams.json`](../examples/streams.json),
> [`../examples/launchd/`](../examples/launchd/), [`../examples/cron/`](../examples/cron/).

## 1. Two concerns, kept apart

| Concern | Who runs it | What it does | Network |
|---|---|---|---|
| **Gathering** | a nightly job: `schedule.py run` | for every followed stream, folds the current month into `<stream>/stores/YYYY-MM.db` with the existing `gather.py` CLI, audits it with `validate.py`, swaps it in only when both pass, writes `status.json` | only the gather it starts |
| **Reading / writing** | the skill, when you ask for a newsletter or digest | asks `schedule.py latest` which store holds the period and whether it is fresh, then `view.py` → `link.py` → `newsletter.py --outline` → write → checks | none |

The runner has no model and makes no network call of its own: it builds the same gather
command you would type (USAGE §4), runs it as a subprocess, and runs `validate.py` on the
result. A scheduled store is therefore exactly the store a manual gather of the same
window would give. When there is no scheduled workspace, the skill falls back to gathering
on demand (SKILL.md step 1).

## 2. The workspace on disk

Everything the runner writes lives under the **workspace** named in the streams file. The
skill directory is only read (it can be read-only); the workspace can be anywhere.

```
~/activity-data/                    the workspace (local disk, NOT a synced folder: §8)
  streams.json                      the streams file (§3); may live elsewhere
  people.json                       the ONE people registry every stream shares (USAGE 2.1, 5.7)
  people-activity.json              generated beside it by gather
  status.json                       roll-up of the last run (§6)
  .schedule.lock                    present only while a run is going (§5)
  logs/run-20261127T024000Z.log     one log per run (kept retention.log_days)
  logs/launchd.out.log  launchd.err.log   (macOS: what the wrapper itself prints)
  bin/activity-gather.sh            the wrapper the schedule calls (§9)
  .tfcache/                         shared TF_PLUGIN_CACHE_DIR (if the streams file sets it)
  avm-bicep/
    status.json                     this stream's per-month results (§6)
    stores/2026-11.db               the month store the skill reads
    stores/2026-11.db.prev          the store before the last successful run (one generation)
    clone/                          gather's reused clone (manifest streams: clone/<owner>/<repo>)
  avm-tf/  enterprise-lz/  ai-lz/   manifest streams:
    manifest.json                   your manifest (members; its window is ignored)
    run/manifest.2026-11-01_2026-11-30.json   the manifest with the window filled in
    stores/  clone/  status.json
  bicep/  deployment-stacks/        single-repository streams, laid out like avm-bicep/
```

No secret is in the workspace. The app's private key is `~/.config/activity-overview/app.pem`
(or a keychain item); a fallback personal token lives in the keychain item
`activity-gh-token` or in `~/.config/activity-overview/token.env` (§7).

Reports and views are not part of the schedule: write them wherever you like (the notes
vault is fine for finished Markdown).

## 3. The streams file

JSON, like a manifest. Relative paths: `workspace` is relative to the streams file's own
directory; every other path is relative to the workspace. `~` is expanded.

| Key | Type | Default | Meaning |
|---|---|---|---|
| `version` | `1` | `1` | schema version |
| `workspace` | path | **required** | the data directory (§2); resolved once to its real path when the file is loaded (symlinks followed as the kernel does), and that one directory is used by the runner and by every check (§7) |
| `people` | path | `people.json` | the shared people registry, passed to every gather as `--people` |
| `regather_previous_month_days` | int ≥ 0 | `7` | during the first N days of a month the previous month is gathered again, so a closed month ends in its final state (0: never) |
| `stale_after_hours` | int ≥ 1 | `36` | `latest` refuses an open month whose last success is older |
| `lock_stale_hours` | int ≥ 1 | `12` | a lock older than this is reported as stale (never silently broken) |
| `retention.log_days` | int ≥ 1 | `60` | run logs older than this are deleted |
| `retention.store_months` | int ≥ 1 or `null` | `null` | keep only the newest N month stores (`null`: keep all) |
| `env` | object | `{}` | env for every gather: `ACTIVITY_*` knobs (REFERENCE.md) and `TF_PLUGIN_CACHE_DIR` (made workspace-relative, created); never a credential |
| `token` | object | `{}` | where the token comes from; ids and paths only, never a token or key. `store`: `app` (§7.1), or for a personal token `auto` (keychain on macOS, env file elsewhere), `keychain`, `env-file` (§7.2). App route: `client_id` (or `app_id`), optional `installation_id`, `private_key_file` (a mode-600 PEM outside the workspace; a relative path is relative to the workspace) and/or `private_key_keychain_service`. Personal token: `env_file` (default `~/.config/activity-overview/token.env`; a relative path is relative to the workspace, like the file's other paths), `keychain_service` (default `activity-gh-token`). Both: `probe_repo` (`owner/repo` read to prove a token; default the first enabled single-repository stream). Top level only: a `token` key inside a stream is refused |
| `streams[]` | list | **required** | one entry per newsletter stream |

Per stream:

| Key | Type | Default | Meaning |
|---|---|---|---|
| `id` | `[a-z0-9][a-z0-9_-]*` | **required** | names the stream's directory |
| `title` | string | the id | for status and the reader |
| `kind` | `repo` / `manifest` | **required** | one repository, or a multi-repo manifest |
| `owner`, `repo` | strings | (kind `repo`) | the repository |
| `manifest` | path | (kind `manifest`) | the manifest (its `window` and `people` are replaced per run) |
| `home.orgs` / `home.names` / `home.email_domains` | lists | `[]` | `--home-org` / `--home-name` / `--home-email-domain` |
| `cadence` | `["weekly"]`, `["monthly"]` or both | `["monthly"]` | a hint for the writer; `weekly` turns on `carry_previous_days` |
| `carry_previous_days` | int 0–27 | `6` when weekly, else `0` | also fold the last N days of the previous month into each month's store (§4) |
| `gather_flags` | list | `[]` | extra gather flags: `--structural-iac`, `--no-iac-build`, `--no-pr-history`, `--no-pr-checks`, `--no-project-board`, `--no-newcomers`, `--no-affiliation`, `--no-workflows`, `--no-releases`, `--people-offline`, `--no-clone`, or `--branches=X`, `--people-refresh-days=N`, `--affiliation=LOGIN=VALUE`. Target, window, store, clone dir and registry are the runner's and are refused |
| `env` | object | `{}` | per-stream env overrides (caps), same rules as the global `env` |
| `stale_after_hours` | int | global | per-stream staleness threshold |
| `enabled` | bool | `true` | a disabled stream is skipped unless named with `--stream` |

[`examples/streams.json`](../examples/streams.json) is the owner's list, all enabled:

| Stream | Kind | Repositories | Cadence | Newsletter |
|---|---|---|---|---|
| `avm-bicep` — AVM Bicep | repo, `--structural-iac` | `Azure/bicep-registry-modules` | weekly + monthly | one |
| `avm-tf` — AVM Terraform | manifest (`avm-tf/manifest.json`, from `manifest_from_index.py`) | the AVM Terraform module repositories | monthly | one, all members |
| `bicep` — Bicep | repo | `Azure/bicep` | weekly + monthly | one |
| `deployment-stacks` — Deployment stacks | repo | `Azure/deployment-stacks` | monthly | one |
| `enterprise-lz` — Enterprise Landing Zones | manifest ([`examples/manifests/enterprise-lz.json`](../examples/manifests/enterprise-lz.json)) | `Azure/Enterprise-Scale`, `Azure/alz-bicep-accelerator`, `Azure/Azure-Landing-Zones` (the issues), `Azure/Azure-Landing-Zones-Library` (the policy library between the first two) | monthly | one per group |
| `ai-lz` — AI Landing Zones | manifest ([`examples/manifests/ai-lz.json`](../examples/manifests/ai-lz.json)) | `Azure/AI-Landing-Zones`, `Azure/agent-landing-zone`, `Azure-Samples/ai-hub-gateway-solution-accelerator` | monthly | one per group |

All nine new repositories' default branch is `main`, which the group manifests also name.
The AI group's home organisations include `Azure-Samples` (stream `home` and manifest
`affiliation`).

**Groups are manifest streams.** The owner thinks in groups ("Enterprise Landing Zones",
"AI related Landing Zones") and wants one newsletter per group. A manifest stream is the
skill's existing form for "one logical project, several repositories": one store and one
project per group, so cross-repository references between the members become project trains
(in the digest's project view; the newsletter tells each member's trains as separate stories,
`reference/newsletter.md`) and the people of the group are one project; `latest --stream ai-lz` answers for the whole group and
its `next` commands already view every member and pass all the views to `newsletter.py`
(the documented multi-repository newsletter). One stream per repository with a `group`
label would need a new group reader that collects views from several stores, and would lose
the cross-repository links; so no `group` field was added. What the manifest form costs, and
when to choose otherwise:

- a member that fails to gather blocks that night's swap for the whole group (validate's
  `member_status`); the group keeps the previous store until the member gathers again;
- `schedule.py recompute` works on single-repository streams only;
- `gather_flags` and `home` apply to every member, and manifest members always get the
  whole-tree module scan.

If one repository of a group must be followed on its own (e.g. its own weekly issue), give
it its own `repo` stream as well; the two stores are independent.

`python3 schedule.py check --streams FILE` prints how the file resolves.

## 4. Which windows a run gathers

"Today" is the **UTC** date of the run.

- **Every gather is a whole calendar month**, `--from YYYY-MM-01 --to YYYY-MM-<last>`, into
  `stores/YYYY-MM.db`. While the month is open the gather also passes `--ref-date <today>`:
  records created after today cannot exist yet, so the store holds the month **to date**,
  with forecast / flow framed as of today. Why not `--to <today>`? Each night would add a
  new window to the store (a new per-window fact set every night, and a month view that is
  not exactly any gathered window); with the whole-month window every night re-folds the
  same window, replacing its per-window facts, and the store always holds exactly what a
  manual monthly gather holds.
- **Closing a month:** during the first `regather_previous_month_days` days (default 7) the
  previous month is gathered again (without `--ref-date`), so its store ends with the
  records as they stood a week after it closed, gathered after its end. `latest` calls such
  a month **final**.
- **Carried days** (`carry_previous_days`, default 6 for a weekly stream): before the month
  window, the last N days of the previous month are folded into the month's store as a
  second, older window (folded first: USAGE 2.1 "fold months oldest first"). A 7-day week
  that crosses the month boundary is then one `view.py` over one store. They are gathered
  when the store does not hold them yet and refreshed during the re-gather days; after
  that they stay as they are.
- **Backfill:** `--backfill 2026-08..2026-10` gathers those whole months (oldest first)
  instead of today's windows; a month after the current one is refused.
- `--stream ID` (repeatable) runs only those streams; `--dry-run` prints the plan and the
  exact gather / validate commands and changes nothing; `--today YYYY-MM-DD` plans as of
  another date.

## 5. What a run does, and what happens on failure

For each enabled stream, one after another (streams are independent: one failing never
stops the next), for each planned window:

1. **Copy** the month store to `stores/.YYYY-MM.db.next` with SQLite's online backup (a
   consistent copy even if the store was last closed uncleanly). No store yet: start empty.
2. **Fold**: run gather on the copy (the carried days first, then the month). The fold is
   incremental and idempotent, so folding into a copy of last night's store is the same
   as folding into the store itself.
3. **Validate** the copy: `validate.py <copy> --project … [--repo …]`, which must exit 0
   (`RESULT: OK`). It runs without the token in its environment.
4. **Swap**: hard-link the current store to `YYYY-MM.db.prev` (replacing the older one),
   then rename the copy over `YYYY-MM.db` (an atomic rename on the same disk: a reader
   always finds a complete store). The store is not swapped while someone holds it open
   (its `-wal` / `-shm` files exist): that attempt is `swap_failed` and retried next night.

A gather that exits non-zero, a validate that is not OK, or any error deletes the copy and
**leaves the store as it was**. A manifest run in which one member fails exits 1 and so is
not swapped (validate's `member_status` check would fail it anyway): the whole stream keeps
yesterday's store until the member gathers again or is removed from the manifest. The
people registry is the exception: gather updates it as it goes, also on a run that is then
discarded (its updates are lookups, idempotent, and the next run repeats them).

`.prev` is kept while the month is still gathered (the current month, and the previous
one during its re-gather days); after that it is deleted, as the copy would only double the
month's size. To roll back by hand: `mv stores/2026-11.db.prev stores/2026-11.db`.

**The lock.** `<workspace>/.schedule.lock` (pid, host, start time) is created exclusively
at the start and removed at the end. A second run while it exists stops with exit 3. A lock
older than `lock_stale_hours` (default 12) is reported as **STALE** with its pid, host and
age, and still not removed: check that no run is active, then remove it or pass
`--break-stale-lock`.

**The time budget.** `--max-minutes N` starts no new window after N minutes; the windows not
started are recorded `skipped_time_budget` (in each stream's status and the roll-up's
`last_run.skipped_time_budget`) and the run exits 1. Streams run one at a time, so they
share the token's API budget instead of competing for it. Measured on the main target
(`Azure/bicep-registry-modules`, one month, every commit of every PR read): a gather takes
about **29 minutes** and about **160 GraphQL points** for the check results plus the
linked-items requests. A night therefore costs about 30 minutes for that stream, and about
an hour during the first `regather_previous_month_days` of a month (two months gathered);
backfilling three months takes about an hour and a half. Give `--max-minutes` room for
that: e.g. 180 for the five example streams on a normal night (the other repositories are
smaller), or leave it off when nothing else needs the machine at night. A window already
started is never cut short; the budget only decides whether the next one starts.

Exit codes of `run`: 0 every window ok, 1 a window failed or was skipped, 2 usage or
streams-file error (or no token), 3 locked.

## 6. Status files

`<stream>/status.json` keeps, per month, the last attempt and the last success (a failed
attempt never erases the last success). This one is from the end-to-end test (a tiny local
repository, the real gather and validate CLIs, the API stubbed empty; trimmed):

```json
{
  "schema": 1, "stream": "demo", "title": "demo", "kind": "repo", "target": "o/r",
  "cadence": ["weekly", "monthly"], "carry_previous_days": 6,
  "updated_at": "2026-11-27T12:21:12Z",
  "last_run": {"run_id": "20261127T122112Z", "result": "ok",
               "started_at": "2026-11-27T12:21:12Z", "finished_at": "2026-11-27T12:21:12Z",
               "log": "logs/run-20261127T122112Z.log"},
  "windows": {
    "2026-11": {
      "month": "2026-11", "from": "2026-11-01", "to": "2026-11-30",
      "store": "demo/stores/2026-11.db", "store_prev": "demo/stores/2026-11.db.prev",
      "carried": {"from": "2026-10-26", "to": "2026-10-31", "at": "2026-11-27T12:21:11Z"},
      "last_attempt": { "...": "the same object as last_success here" },
      "last_success": {
        "at": "2026-11-27T12:21:12Z", "finished_at": "2026-11-27T12:21:12Z",
        "result": "ok", "reason": "current", "run_id": "20261127T122112Z",
        "from": "2026-11-01", "to": "2026-11-30", "ref_date": "2026-11-20",
        "duration_s": 0.3,
        "gathers": [{"part": "month", "from": "2026-11-01", "to": "2026-11-30",
                     "ref_date": "2026-11-20", "exit": 0, "duration_s": 0.1}],
        "validate": {"exit": 0, "result": "OK"},
        "counts": {"prs": 0, "issues": 0, "commits": 3, "people": 1, "windows": 2,
                   "bytes": 98304},
        "notes": {"lines": ["note: o/r: base branch 'main' (the repo default branch, from the clone)",
                            "closing issues: GraphQL unavailable (no GraphQL client), using closing keywords only"],
                  "lines_omitted": 0, "warnings": 0, "rate_limit_waits": 0,
                  "api_points": null, "not_checked": 0, "capped": 0, "member_failures": []},
        "code_version": {"sha": "0451f3dd9822514498fcdaed23c558a237d2be2a", "dirty": true},
        "error": null
      }
    }
  }
}
```

- `result`: `ok`, `gather_failed`, `validate_failed`, `swap_failed`, `config_error`
  (e.g. the manifest is missing), `error` (anything else, with the message), or
  `skipped_time_budget`.
- `counts` are store totals after the fold (all windows in it), `bytes` its size.
- `notes` is what gather said about itself: its `warning:` / `note:` lines and summaries
  (capped at 60), rate-limit waits, the GraphQL points it reported (`api_points`; gather
  reports them for the check-results pass only, so this is a lower bound, `null` when it
  reported none), people not checked for affiliation, PRs whose checks were capped, failed
  manifest members.
- `code_version` is the git commit of the skill directory that ran (`dirty`: it had local
  changes), or `null` outside a git checkout.
- `auth_error` (on a `gather_failed` attempt, else `null`) says when GitHub refused the
  token — 401, the lifetime policy, SAML SSO, or no token — read from gather's error lines;
  also on the roll-up's stream entry, and printed by `status` as a `TOKEN:` line (§7.2).
  With the app route a mint that fails ends the attempt as `token_failed`, with the
  reason here (§7.1), and the attempt's `token` records `kind: app`, how many tokens it
  `minted` and the last expiry.
- `last_recompute` (beside `last_attempt`) is the last offline recompute of the month
  (§13a), with the same fields plus `what`.

`<workspace>/status.json` is the roll-up: `last_run` (`run_id`, `today`, `result`,
`exit_code`, `log`, `max_minutes`, `skipped_time_budget`, `backfill`), `code_version`,
`workspace_warnings`, `token` (`{ok, login, expires_at, days_left, error, checked_at}`,
from one identity call at the start of the run; never the token), `token_expires_at`,
`token_days_left`, and per stream `{result, windows: {month: result}, last_success_at,
auth_error, status}`. `python3 schedule.py status --streams FILE` prints the last three months of each
stream; `--json` prints the roll-up.

## 7. The token

gather reads **`GITHUB_TOKEN`**, else **`GH_TOKEN`**, from its environment (USAGE §1.1). There
are two ways to give it one:

- **The app route (recommended, §7.1):** a GitHub App installed on your own account. The
  runner signs a short JWT with the app's private key and gets a fresh **installation
  token** for every gather. There is nothing to renew by hand.
- **The personal-token fallback (§7.2):** a personal access token, replaced every week
  with `schedule.py token renew`. Use it if `token app-check` shows the app route is refused.

`token.store` in the streams file says which (`app`, or `keychain` / `env-file` / `auto`
for a personal token). Whichever route, the runner never writes a token, a JWT or a key to
the streams file, a log, a status file, a manifest or an argument list, strips the token
from validate's environment, and replaces any token value (and anything shaped like a
GitHub token) in captured output with `[REDACTED]`. The streams file refuses `env` names
that look like credentials, and a `token` block holding anything but ids and paths.

**Never type a token or key into a command.** A value on a command line stays in shell
history (and, for an external program, in the process list), whatever the mode of the
file it is then written to. Every way of entering one below reads a file or prompts; a test
scans the docs and examples so a secret-on-the-command-line instruction cannot come back.

**Secrets on disk: one resolution step, one policy** (the token env file, the app's private
key file). The file's own mode 600 keeps its content private, but whoever can **write** its
folder, or any folder above it, can replace or rename the file. A mode-700 `/shared/private`
under a world-writable `/shared` can be renamed away, with another folder and token put in
its place. So every secret path is first **resolved**, component by component from `/`:
- the path is never normalised first: a relative path is only joined with the working
  directory, so `..` is followed through the real folders after each symlink, as the
  kernel does;
- every symlink is followed with the checks below.

Everything after that applies to the **resolved** location, never to the path as typed or
to a symlink's folder: the real file, its real parent folder, and the open handle. That
holds for every read path and before every write: the env file, the app key, the import
source, and the wrappers through `token where`, which hands them the resolved path.

*Read paths*: nightly runs, `token status`, `token app-check`, `token where` for the
wrappers. *Write paths*: `token renew` (the env file is written fresh). *Import*:
`token app-key --import` (its source bytes are about to be trusted).

| Component | Owner | Group/other **write** | Group/other **read** | Sticky bit |
|---|---|---|---|---|
| A directory on the path, `/` included | yours or root's, else **refuse** | **refuse** (read, write, import), except sticky | accept | a group/other-writable directory with the sticky bit is accepted when the next entry is yours or root's, else **refuse** |
| A symlink on the path (a final one too) | yours or root's, else **refuse** | — (a link's own mode means nothing; its folder is a directory on the path) | — | — |
| The parent folder of the resolved file | yours or root's (as a directory on the path) | read: **refuse**; write: **tighten** to 700 if yours and not shared, else **refuse**; import: **refuse** | read: warn; write and import: **tighten** to 700 if yours and not shared, else warn | no exception: a sticky, group/other-writable parent counts as writable |
| The resolved file | yours, else **refuse**; a regular file only, else **refuse** | **refuse** (read, import; a write replaces it with a fresh mode-600 file) | read: **refuse** (mode 600 required); import: warn | — |

Further rules:
- **One workspace.** The streams file's `workspace` is resolved **once**, when the file is
  loaded, as the kernel resolves it: symlinks are followed component by component and `..`
  after them, never collapsed lexically first. That one real directory is used for
  everything:
  - where the runner writes stores, the lock, logs and status;
  - what relative secret paths are joined to;
  - what the "inside the workspace" refusal and the never-chmod-a-shared-folder rule
    compare with.

  A workspace path that contains a symlink keeps working and points at the same real
  directory as before (`a/hop/..` with `a/hop` → `b/child` is `b`). The people registry,
  manifests and the plugin cache are resolved the same way.
- **Secret paths stay unresolved until the resolver.** `token.env_file`,
  `token.private_key_file`, `--env-file` and `--import` are kept exactly as written:
  joined with the workspace's real path or the working directory, with `..` left as a
  component. No `abspath` or `normpath` ever touches
  them. In the code they travel as a `SecretPath` value that only the resolver accepts.
  Every secret operation refuses a plain string, which a test checks. So
  `a/hop/../token.env` with `a/hop` → `b/child` is `b/token.env` for every command:
  renewal, status, the wrappers, app-check, the import and the runs.
- **The resolver agrees with the kernel.** It may refuse more (the policy), but never
  accepts a path the kernel would reject, and never lands on a different file. A name
  followed by anything, even a trailing `/` or `/.`, must be a directory. So
  `…/token.env/` is refused, as the kernel refuses it (ENOTDIR), for reads and writes
  alike. A differential test compares the resolver with `os.stat` and `os.open` on a table
  of path shapes in a real tree: trailing `/` and `/.`, `//` and `/./` in the middle, `..`
  at the root and through a symlink, a symlink to a file followed by `/`, a file used as a
  directory, the empty path, `/` alone, a dangling symlink and a symlink loop.
- **Lookup errors are refusals.** A folder on the path that you cannot search, a component
  that is not a directory, a name too long, or a symlink loop gives a refusal naming the
  component and the fix (e.g. `… cannot be looked up: Permission denied. Fix: make every
  folder on the path searchable by you`). No secret-path command ends in a traceback: the
  plain reason is printed and the exit status is non-zero.
- **Never chmod-ed:** shared folders (your home directory, `/`, the temporary directories,
  the workspace), a folder that is not yours, and any directory above the parent.
- **Missing folders:** a write creates them mode 700, only inside a folder that passes the
  directory rule (a group/other-writable one only with the sticky bit).
- **Opening:** a secret is opened once, without following a final symlink. The open handle
  must be the file the walk saw (same device and inode), and the file rule is checked again
  on it. The app key's bytes then go to `openssl` through a pipe, so it never reopens the
  path.
- **Every refusal names the component at fault and the fix.** Examples:
  - `/shared is writable by group or others (mode 777) without the sticky bit … Fix: chmod
    go-w /shared …`;
  - `the token is in /tmp, which is writable by group or others (mode 1777) … Fix: chmod 700
    …, or move the file to … ~/.config/activity-overview`;
  - `… is mode 666, writable by group or others: another user can overwrite it`;
  - `… is a symlink owned by uid …`.

On macOS (reasoned from the standard layout, not run on a Mac):
- `/Users` is root-owned, mode 755, and your home is yours: a key under
  `~/.config/activity-overview` passes;
- `/tmp` is a root-owned symlink to `/private/tmp`, which is sticky and world-writable: a
  folder of yours under it passes, but a secret placed directly in it is refused (its
  parent is writable);
- a group-writable folder such as one writable by `staff` or `admin` (e.g. an Intel
  Homebrew prefix) is refused;
- ACLs, which macOS uses more often than Linux, are not read (below).

**What the check does not cover.**
- Access control lists: only the mode bits and owners are read.
- A root-owned directory that someone else administers: root is trusted on the whole path.
- A change made by you or root after the check.
- The wrappers' own read: they source the env file by the resolved path `token where`
  prints (no symlink left in it), so the time between that check and their read remains.

Read paths never change a mode; only the write paths do, and they say so
(`tightened <folder> from mode 775 to 700`).

### 7.1 The app route

**How it works.** For each gather (each stream and window, and each `--resume` pass), the
runner:

1. reads the app's private key: a PEM file, mode 600, outside the workspace and any
   synced folder (`token.private_key_file`), or a macOS keychain item
   (`token.private_key_keychain_service`, filled by `token app-key`);
2. builds the app's JWT: RS256, `iat` 60 seconds in the past and `exp` 9 minutes ahead
   (GitHub: `iat` 60 s back against clock drift, `exp` no more than 10 minutes ahead),
   `iss` the client ID (GitHub recommends it; `app_id` also works). The signature comes
   from the system `openssl` (`openssl dgst -sha256 -sign`, standard input in, signature
   out). The key reaches openssl as the file's path, or for a keychain item through a pipe
   (`/dev/fd/N`), so it is never on a command line or written to another file;
3. finds the installation (`token.installation_id`, else the app's installation list,
   which must hold exactly one);
4. asks for an installation token narrowed to **read** access: every permission the
   installation holds, requested at `read` (GitHub allows narrowing; it never grants
   more than the app has). An installation without permissions is asked for none;
5. starts gather with that token in `GITHUB_TOKEN` (and no `GH_TOKEN`) for that one
   process.

An installation token lasts **one hour** (GitHub's documented lifetime). One is minted per
gather invocation, never one per run.

**One-time setup** (GitHub's web pages; about ten minutes):

1. Create the app: profile picture → **Settings** → **Developer settings** → **GitHub
   Apps** → **New GitHub App**.
   - *GitHub App name*: anything unique (at most 34 characters), e.g. `<you>-activity-reader`.
   - *Homepage URL*: your profile or any repository URL.
   - *Webhook*: clear **Active** (no webhook, no URL).
   - *Permissions*: leave everything at **No access**. The installation then holds no
     permission at all (GitHub adds *Repository → Metadata: Read-only* only once another
     repository permission is chosen), and the runner asks for none: a request for a
     permission the installation does not hold is refused with a 422. The gather reads
     public repositories only.
     Whether an installation token reads public repositories outside the installation is
     the open question `app-check` answers (step 5).
   - *Where can this GitHub App be installed?*: **Only on this account**.
   - Click **Create GitHub App**, then note the **Client ID** shown on the app's page.
2. Generate the private key: on the app's page, **Private keys** → **Generate a private
   key**. GitHub downloads a PEM file. Move it out of Downloads and lock it down:
   ```bash
   mkdir -p ~/.config/activity-overview && chmod 700 ~/.config/activity-overview
   mv ~/Downloads/*.private-key.pem ~/.config/activity-overview/app.pem
   chmod 600 ~/.config/activity-overview/app.pem
   ```
   Optional (macOS): keep it in the login keychain instead of a file. Set
   `"private_key_keychain_service": "activity-app-key"` in the token block, then run
   ```bash
   python3 $AO/schedule.py token app-key --streams $W/streams.json --import ~/.config/activity-overview/app.pem
   ```
   This stores the key base64-encoded through `security -i` (standard input), then reads it
   back and compares. After that, remove `private_key_file` from the token block and
   delete the file.

   What the import requires of the file it reads: the "Import" column of the policy table
   in §7 ("Secrets on disk"), applied to the **resolved** file:
   - every folder from `/` down is yours or root's and writable by nobody else (sticky
     folders excepted as described there);
   - a symlink on the way, a final one included, is yours or root's, and its target passes
     the same check;
   - the key's real parent folder is not writable by group or others. No chmod can make
     bytes someone else could have written trustworthy, so it is refused, never tightened.
     A readable-only parent is tightened to 700 if it is yours and not shared;
   - the file is a regular file of your own, not writable by group or others (refused). If
     only readable by others (a fresh download is often 644), it is imported with a warning
     to `chmod 600` it or delete it. It is read once through the checked handle.

   An unsafe source imports **nothing**, and the message names the component at fault and
   the fix: move the key into a private folder such as `~/.config/activity-overview` and
   `chmod 600` it first. Importing straight from `~/Downloads` therefore works only where
   that folder passes the check, and a readable `~/Downloads` would be tightened to 700.
   That is why the steps above move the key out of Downloads first.
3. Install it: on the app's page, **Install App** → your account → **Only select
   repositories** (any one of your repositories) or **All repositories**. Neither choice
   gives access to the Azure repositories; reading them as public repositories is what
   step 5 checks.
4. Put the ids in the streams file (`examples/streams.json` already has the block):
   ```json
   "token": {
     "store": "app",
     "client_id": "Iv23li…",
     "private_key_file": "~/.config/activity-overview/app.pem",
     "probe_repo": "Azure/bicep-registry-modules"
   }
   ```
   `installation_id` is optional (the app's single installation is found by itself).
   `app_id` (the numeric *App ID*) can replace `client_id`.
5. Prove it against the real target, once, on the Mac:
   ```bash
   python3 $AO/schedule.py token app-check --streams $W/streams.json
   ```
   It mints a token and prints exactly what GitHub answered for:
   - the installation token (app, installation, account, expiry, permissions);
   - `GET /rate_limit` (core, GraphQL and search budgets);
   - a REST read of `Azure/bicep-registry-modules`;
   - a GraphQL read of the same repository;
   - a search (used only by the newcomers check).

   It ends with `RESULT: USABLE` (exit 0; the REST and GraphQL reads succeeded) or
   `RESULT: NOT USABLE` (exit 1). It never prints the token.

**If Azure refuses it.** The open question is whether the enterprise that owns `Azure/*`
lets an installation token of an app installed on a personal account read its public
repositories, by REST and by GraphQL. `app-check` answers it on the first run. If either
read is refused (a 403 naming an organisation policy, or a GraphQL error), go back to the
personal token: set `"store": "keychain"` (or `env-file`) in the token block, run
`python3 $AO/schedule.py token renew --streams $W/streams.json` (§7.2), and keep the app in
case the policy changes. The wrappers ask `schedule.py token where` (below) and fetch a
personal token only when the store is not `app`.

**Where the wrappers look.** Both wrappers (launchd and cron) take every credential
location from the streams file's token block, through
`schedule.py token where --streams FILE --field store|env-file|keychain-service|account`.
That prints one setting, never the token, and they are the settings `token renew` writes
to. Nothing about the location is fixed in a wrapper. Each wrapper handles all three stores:
`app` (reads nothing), `keychain` (the item `token.keychain_service`), and `env-file` (the
mode-600 file `token.env_file`). If `token renew` is pointed elsewhere with `--store` or
`--env-file`, it warns that the wrappers will not look there until the streams file says so.

**Gathers longer than the hour.** The token's hour starts just before its gather starts,
and a long month can need more (AVM Bicep's September 2026 took 64 minutes before its
last requests).
- *A new token mid-gather.* The runner names the streams file to each gather in
  `ACTIVITY_TOKEN_SOURCE`. When GitHub answers 401 to a request that carried the token,
  gather mints a new installation token from that file's token block, in its own process
  (no token is printed, piped or put on a command line), sends every later request with
  it, and repeats the refused request. stderr gets one line: `note: GitHub refused the
  token (401); a new installation token was minted (new token N/12) and the request is
  repeated`. This covers single repositories and manifest members alike.
- *Bounds.* At most 12 new tokens per gather process. A token refused within 60 seconds of
  being minted is a real refusal (wrong app, revoked installation), not an expiry: the
  gather then fails as before. If the mint itself fails, stderr says why (never with a
  token) and the 401 stands.
- *Only the app route.* With a personal token the variable is not set and a 401 fails
  fast: there is nothing to mint.
- *Manifest streams* (AVM Terraform, the landing-zone groups) keep the runner's
  `--resume` as a second line: when a manifest gather still ends with some members
  failed, the runner runs `gather --manifest … --resume` with a **fresh** token.
  `--resume` re-gathers only the members that are not `ok` for the window, with the whole
  member list for cross-repository links. It repeats while each pass leaves fewer members
  failed, up to 4 passes, all on the same working copy, then validates and swaps as usual.
- *When it still fails.* The attempt is `gather_failed` with
  `auth_error: GitHub refused the token (401…); the gather ran N minutes, longer than the
  installation token's hour, and no replacement token worked`, and the store stays as it
  was. Run `schedule.py token app-check` to see what the app answers.

**Status.** The run's roll-up records `token_kind: app` and a `token` entry from one mint at
the start: app / client id, installation id, account, the token's expiry, permissions (all
of them public facts, never the token). Each attempt's `token` holds `minted` (how many
tokens it used) and the last expiry. The 2-day expiry warning does not apply to this kind.
A missing, unreadable or loosely-moded key, an `openssl` failure, a refused JWT, no (or more
than one) installation, and a refused installation token each end the attempt as
`token_failed` with a plain `auth_error`. `status` then prints a `TOKEN:` line that names
`schedule.py token app-check`, and so does `token remind` (the wrappers' notification).
This holds also when the run's first mint succeeded and a later gather's mint failed.
Under the app route the advice is never `token renew`, which refuses while
`token.store` is `app`.

**Rotating and revoking the key.** Keys do not expire, and an app can hold up to 25.
- *Rotate:* generate a new key on the app's page, move it over `~/.config/activity-overview/app.pem`
  (or re-run `token app-key --import`) and keep it mode 600. Run `token app-check`, then
  delete the old key on the app's page (GitHub does not let you delete an app's only key
  before a new one exists).
- *Revoke at once* (a key leaked): delete the key on the app's page. Every JWT it signs is
  refused from then on, and the next run records `token_failed`.
- *Stop everything:* suspend or uninstall the installation, or delete the app. Installation
  tokens already issued expire within the hour.

**What is verified, tested here, and only the first Mac run can show.**
- *From GitHub's documentation:*
  - the JWT rules (RS256; `iat` 60 s back; `exp` ≤ 10 minutes; `iss` client ID or app ID;
    Bearer);
  - the endpoints `GET /app/installations`, `GET /app/installations/{id}` and
    `POST /app/installations/{id}/access_tokens`, with its `permissions` narrowing;
  - the one-hour lifetime; installation tokens working with REST and GraphQL;
  - the app registration fields; up to 25 private keys, downloaded as PEM (PKCS#1), deleted
    on the app's page.
  - LibreSSL, which macOS ships, documents `openssl dgst [-digest] -sign file` with
    standard input when no file is given (the OpenBSD manual).
- *Tested here* (Linux, OpenSSL 3.0, the network and `security` replaced by seams; the
  whole suite run both as root and as an ordinary user (uid 1001, on a checkout it owns,
  with `/tmp` sticky and world-writable as on CI). Foreign ownership is simulated through
  one ownership seam, so those cases run as either user. Their real-`chown` twins need
  root and are reported as skipped otherwise, never as passes):
  - JWTs signed with a real throwaway RSA key (PKCS#8, and the PKCS#1 form GitHub
    downloads), from the file and through the pipe; signatures verified with
    `openssl dgst -verify`; claims checked;
  - the key checks (mode, inside the workspace, synced folder, missing, not PEM);
  - installation discovery and its errors; the read-only request body;
  - a fresh token per gather, and none in validate's environment or in any file or output;
  - the manifest `--resume` passes, stopping when no progress is made, and no resume on the
    personal-token path;
  - the over-an-hour `auth_error`; `app-check` output and exit codes; `token kind` and
    `token where`;
  - both wrappers, run by the test suite with a stub runner, finding the token where the
    streams file says: a non-default env file, a non-default keychain item (a stand-in
    `security` on Linux), and nothing on the app route;
  - the keychain write's restore and its messages (a stand-in `security`).
- *Not tested (no Mac, no real app):*
  - whether the Azure enterprise accepts the installation token (`app-check` on the Mac
    answers that);
  - whether an installation token reads public repositories outside the installation at all
    (indirect evidence that it does: this repository's CI reads public `Azure/*`
    repositories with the workflow's built-in token, which is an installation token);
  - LibreSSL actually signing (its manual documents the invocation; it was not run);
  - `/dev/fd/N` key passing on macOS (keychain variant only);
  - `security -i` storing a 2–3 KB base64 line (`token app-key`), and its read-back.

  If the keychain variant misbehaves, use the key file.

### 7.2 The personal-token fallback: keeping the token valid

The usual way to store a personal token, first time and every week, is
`schedule.py token renew` (below), which reads it at a hidden prompt, checks it, and writes
it to the keychain or the env file. By hand:

- **macOS:** keep it in the login keychain; the wrapper reads it for the one process:
  ```bash
  security add-generic-password -a "$USER" -s activity-gh-token -T /usr/bin/security -U -w
  ```
  `-w` given **last, with no value** makes `security` prompt for the password (the manual
  page, security(1), says "Put at end of command to be prompted (recommended)"): paste the
  token at the prompt. Never write the token after `-w`. `-U` updates an existing item;
  `-T` lets the `security` tool read it later without a dialog. A LaunchAgent runs in your
  login session, so the login keychain is available once you have logged in after a reboot
  (enable automatic login, or log in once, on a headless Mac mini).
- **Plain env file** (Linux, or macOS without the keychain): `~/.config/activity-overview/token.env`
  holding one line `GITHUB_TOKEN=…`, mode **600** in a mode-700 directory, outside the
  workspace, any synced folder and any git checkout. Create it from a silent prompt in
  **bash** (type `bash` first if your shell is another one); `printf` is a bash builtin, so
  the value is in no process listing either:
  ```bash
  mkdir -p ~/.config/activity-overview && chmod 700 ~/.config/activity-overview
  ( umask 077; printf 'token: ' >&2; IFS= read -rs t; echo >&2;
    printf 'GITHUB_TOKEN=%s\n' "$t" > ~/.config/activity-overview/token.env )
  ```
  or open the file in an editor, type the line there and `chmod 600` it.
  [`examples/cron/activity-gather.sh`](../examples/cron/activity-gather.sh) refuses a file
  that is not 600.

The enterprise that owns `Azure/*` refuses personal access tokens (classic or fine-grained)
that live longer than **8 days** (USAGE §1.1), so this route needs a new token every week.
A personal access token cannot be created through GitHub's API, so the one manual step,
creating it on the web page, stays manual. `schedule.py token renew` scripts everything
around it (`token renew` refuses to run while `token.store` is `app`, unless `--store` is
given).

**The weekly step** (about two minutes):

```bash
python3 $AO/schedule.py token renew --streams $W/streams.json --kick
```

1. It opens the browser on GitHub's fine-grained new-token page, prefilled through the
   query parameters GitHub documents for that page: `name` (`activity-overview read-only`),
   `description`, `expires_in=7`. No permission is added, and none is needed: GitHub states
   that every token includes read-only access to all public repositories, which is all the
   gather reads. Leave the resource owner as your own account (no organisation approval is
   involved). Check the page and click *Generate token*. Without a browser (or with
   `--no-browser`) it prints the address instead.
   `--classic` opens the classic page instead; GitHub documents no query parameters for
   that page, so nothing is prefilled there (set the note, 7 days, and the scopes
   `public_repo` + `read:project`). Choose classic only if you need the Projects board
   layer, which a public-only fine-grained token may not read (not verified here; without
   it the board layer degrades to empty, SKILL.md step 1).
2. It reads the token at a **hidden prompt** (`getpass`): never an argument, never echoed,
   never logged. Anything that is not letters, digits and `_` is refused before any call.
3. It checks the token with the API before touching the stored one: `GET /user` (the
   login, and the expiry from the `github-authentication-token-expiration` response header;
   GitHub does not document that header's format, so the forms `YYYY-MM-DD HH:MM:SS UTC`,
   `… +0000` (any offset) and ISO are accepted), then a read of `token.probe_repo` (default
   `Azure/bicep-registry-modules`), so the 8-day lifetime policy refuses a wrong token here
   and now rather than at 02:40. A refusal prints GitHub's message and **the old token stays
   in place**.
4. Only then it stores it: in the keychain item `activity-gh-token` (macOS default) or the
   env file (elsewhere, or `--store env-file`). The keychain is written with `security -i`,
   which reads its commands from standard input (security(1): "Run security in interactive
   mode … commands on stdin"), so the token goes through a pipe, not into `security`'s
   argument list or the process listing; the item is then read back with
   `find-generic-password -w` and compared. `add-generic-password -U` replaces the item
   before that read-back can tell whether the write is right, so the previous value is read
   first. If the read-back differs, the previous value is written back the same way (stdin)
   and read back again. The message then says exactly what the item holds:
   - unchanged (security refused before anything changed);
   - restored (the previous token, read back);
   - possibly a different or partial value, to check with `token status`.

   It never claims the old token is still there unless that was read back. `token app-key`
   writes the app's key the same way. The env file is written as a new mode-600 file in its
   directory, fsynced and renamed over the old one: until that rename, the old file is
   untouched. Its directory is made private first, by the rule in §7 ("The folder that
   holds a secret"):
   - a missing directory is created mode 700;
   - an existing one of your own that group or others can read is tightened to 700, and
     `token renew` says so;
   - a group- or other-writable directory that cannot be tightened (a shared location, or
     not yours) is refused before anything is written, and the old token stays.
5. `--kick` then starts a run: on macOS `launchctl kickstart gui/<uid>/local.activity-overview.gather`
   (the scheduled job, which reads the new token where the streams file says). If
   `launchctl` exits non-zero, `token renew` says the job was **not** started (e.g. it is not
   installed) and exits 1. Elsewhere it starts a background `schedule.py run` with the token
   in its environment only.

```bash
python3 $AO/schedule.py token status --streams $W/streams.json   # login, expiry, days left (one API call)
```

**Without a calendar.** Each nightly run makes one identity call and records
`token_expires_at` and `token_days_left` in `status.json`; `schedule.py status` and
`latest` print a warning when **2 days or fewer** remain (or the token has expired) or the
token was refused. They and `token remind` count the days left from `token_expires_at` at
the moment they are run, not from the last run's `token_days_left`. So a token that expires
after the runs stopped is still caught.
`schedule.py token remind` prints that warning as one line (no network, from
`status.json`), and the wrappers call it after every run: the macOS wrapper posts it as a
notification (`osascript … display notification`, the message passed as an argument), the
cron wrapper writes it to the cron log. The identity call is the runner's only API call of
its own; if GitHub cannot be reached the run carries on and records why.

**How an expired token shows.** Each gather fails at its first API call; the attempt is
`gather_failed`, and the runner reads gather's own error lines and records why in
`auth_error` (the attempt, and the roll-up's stream entry): a 401 (expired, revoked or
wrong), a 403 naming the lifetime policy, a 403 for SAML SSO, or no token at all.
`schedule.py status` then prints, under the month,
`TOKEN: GitHub refused the token (403: …): its lifetime is over the organisation's limit
- replace the token (docs/SCHEDULING.md "Keeping the token valid"), then re-run`.
The stores stay as they were (nothing is swapped), and after `stale_after_hours`
`latest` refuses the open month, so a newsletter is never written from silently old data.

**What is verified and what is not.** Verified here (Linux, tests with the network and
`security` replaced by seams): the page address and its parameters (against GitHub's
documentation), the hidden prompt path, that a refused or malformed token leaves the old
one untouched, the env-file write and its modes, that the token never reaches an argv, a
log, a status file or the output, the expiry parsing, the warning thresholds, the reminder
text, and the cron wrapper (with a stub runner). **Not tested on macOS** (no Mac was
available): `security -i` storing the item from standard input (the man page documents
interactive mode reading stdin, not how it quotes; the token's alphabet — letters, digits,
`_` — needs no quoting), the read-back, the keychain dialog behaviour of `-T
/usr/bin/security`, `launchctl kickstart`, and the `osascript` notification. Run
`token renew` once in Terminal and `token status` after it to confirm on the Mac; if
`security -i` misbehaves there, store the token by hand with the prompting
`add-generic-password … -w` command above.

## 8. Where the workspace lives

Keep the workspace on a **local, non-synced disk** (e.g. `~/activity-data`). SQLite stores
under iCloud Drive, Dropbox, OneDrive or a synced notes vault can be uploaded mid-write
(a torn copy on the other machines) or forked into conflict copies. The runner warns, and
carries on, when the workspace path contains `Mobile Documents`, `iCloud`, `Dropbox` or
`OneDrive`, or an ancestor folder holds `.obsidian`; the warning is also in
`status.json` `workspace_warnings`. Write only the finished Markdown into the vault.

### 8.1 Backing the workspace up

A backup that copies files at one point in time (to a server share, a backup disk) is fine;
what must not happen is a copy taken while a run is writing.

- **Back up when no run is going.** Schedule the backup well clear of the nightly run, or
  have the backup job skip (and retry later) while `<workspace>/.schedule.lock` exists. A
  month store is replaced by a rename at the end of a run (§5), so outside a run every
  `stores/YYYY-MM.db` is a complete, consistent file and a plain copy of it is a good
  backup.
- **Worth keeping:** `stores/*.db` (months that have closed cannot be gathered again as
  they stood), `people.json`, `people-activity.json`, `streams.json`, and the status files.
- **Leave out:** `stores/.*.next` and `*.prev` (working copies), `*-wal` / `*-shm`,
  `.schedule.lock`, `logs/`, `.tfcache/` and each stream's `clone/` (all recreated).
- **No secret is in the workspace** (§7): the app's private key and a fallback token live
  elsewhere; do not add them to the workspace backup.
- **Restore** by copying the files back while no run is going, then `schedule.py status`.

## 9. First-time setup on the Mac mini, step by step

Prerequisites: Python **3.11+** (the skill's minimum; `python3 --version`; Homebrew's
`python` or a python.org build — the Xcode command line tools' `python3` may be older),
`git` (Xcode command line tools: `xcode-select --install`, or Homebrew), the skill installed
(USAGE §2; `$AO` below is the skill directory). Full Disk Access is **not** needed for a
workspace in your home directory (it is for `~/Desktop`, `~/Documents`, `~/Downloads`).

```bash
# 1 · the workspace and the streams file
W=~/activity-data
mkdir -p $W/bin $W/logs
cp $AO/examples/streams.json $W/streams.json
#   edit $W/streams.json: "workspace": "." (the file sits in the workspace)
#   the group manifests, and the AVM Terraform one (e.g. from manifest_from_index.py):
mkdir -p $W/enterprise-lz $W/ai-lz $W/avm-tf
cp $AO/examples/manifests/enterprise-lz.json $W/enterprise-lz/manifest.json
cp $AO/examples/manifests/ai-lz.json $W/ai-lz/manifest.json
#   $W/avm-tf/manifest.json: write it before the first run (USAGE §7.3)
python3 $AO/schedule.py check --streams $W/streams.json

# 2 · the token, app route (§7.1): create and install the app on GitHub's pages, then
mkdir -p ~/.config/activity-overview && chmod 700 ~/.config/activity-overview
mv ~/Downloads/*.private-key.pem ~/.config/activity-overview/app.pem
chmod 600 ~/.config/activity-overview/app.pem
#   put the Client ID into the "token" block of $W/streams.json, then:
python3 $AO/schedule.py token app-check --streams $W/streams.json
#   RESULT: NOT USABLE -> the personal-token fallback (§7.2): set "store": "keychain", then
#   python3 $AO/schedule.py token renew --streams $W/streams.json

# 3 · the wrapper
sed -e "s#__SKILL_DIR__#$AO#g" -e "s#__WORKSPACE__#$W#g" \
  $AO/examples/launchd/activity-gather.sh > $W/bin/activity-gather.sh
chmod 700 $W/bin/activity-gather.sh
$W/bin/activity-gather.sh --dry-run             # the plan and the exact commands

# 4 · backfill the last three closed months (and the current month to date), one stream
#     at a time if you want to watch it; the monorepo takes about 30 minutes a month, a manifest longer
$W/bin/activity-gather.sh --backfill 2026-08..2026-11

# 5 · install the schedule (§10) and check the first result the next morning
python3 $AO/schedule.py status --streams $W/streams.json
```

## 10. Install on macOS (launchd)

```bash
W=~/activity-data
sed -e "s#__WORKSPACE__#$W#g" $AO/examples/launchd/local.activity-overview.gather.plist \
  > ~/Library/LaunchAgents/local.activity-overview.gather.plist
plutil -lint ~/Library/LaunchAgents/local.activity-overview.gather.plist

# install (load)
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/local.activity-overview.gather.plist
launchctl print gui/$(id -u)/local.activity-overview.gather | head -30    # loaded? last exit code

# run now (does not wait for the schedule)
launchctl kickstart gui/$(id -u)/local.activity-overview.gather

# see the last result
python3 $AO/schedule.py status --streams $W/streams.json
tail -50 $W/logs/launchd.err.log; ls -t $W/logs/run-*.log | head -1 | xargs tail -50

# change the time: edit the plist, then bootout + bootstrap again
# uninstall (unload)
launchctl bootout gui/$(id -u)/local.activity-overview.gather
rm ~/Library/LaunchAgents/local.activity-overview.gather.plist
```

macOS specifics:

- **The Mac must be awake.** A `StartCalendarInterval` job missed while the Mac slept runs
  at the next wake (one run, not one per missed night); a Mac that is shut down runs
  nothing. On a Mac mini either set *Energy → Prevent automatic sleeping* or schedule a
  wake a few minutes before the job: `sudo pmset repeat wakeorpoweron MTWRFSU 02:35:00`
  (`pmset -g sched` shows it). Power Nap does not run user LaunchAgents: do not rely on it.
- The job runs as you, in your login session: after a reboot it starts once you log in
  (automatic login on a dedicated Mac mini).
- `ProcessType Background`, `LowPriorityIO` and `nice 10` keep it out of the way; the plist
  sets `RunAtLoad` false, so loading it does not start a run.
- launchd gives jobs a minimal `PATH`: the wrapper adds Homebrew's paths and checks for
  `python3` (3.11+) and `git` before it starts.

## 11. Linux (cron)

Copy [`examples/cron/activity-gather.sh`](../examples/cron/activity-gather.sh) to
`$W/bin/` (fill `__SKILL_DIR__` / `__WORKSPACE__` as above) and set up the token. The copied
example selects the app route (`"store": "app"`), which works the same on Linux: the key
file and `token app-check` (§7.1). For the personal-token fallback instead, **first** set
`"store": "env-file"` in the streams file's token block. `token renew` refuses while the
store is `app`, and a `--store env-file` on the command line alone would leave the wrapper,
which follows the streams file, on the app route. Then run
`python3 $AO/schedule.py token renew --streams $W/streams.json`, which writes the mode-600
env file `token.env_file` (§7.2). Then add the line from
[`examples/cron/crontab.txt`](../examples/cron/crontab.txt) with `crontab -e` (absolute
paths). On a machine without a browser, `token renew` prints the page's address to open
elsewhere. The runner is the same file on both systems; cron's time is local, the plan is
by UTC date: keep the run well clear of midnight UTC. After each run the wrapper prints the
`token remind` line (if any) to the cron log.

## 12. In a CI schedule

The same `schedule.py run` works in a scheduled CI job, with two differences: the
workspace must outlive the job (restore it from, and save it back to, durable storage that
is not the repository's git history — an artifact store, a cache keyed by stream and month,
or a mounted volume — because stores are up to about 85 MB a month and hold contributors' activity),
and the token is the job's built-in token (no personal-token lifetime cap; public
repositories only). Run one job at a time per workspace (the lock only protects one
machine's disk). This task changes no workflow.

## 13. The reader: what the skill does now

```bash
python3 $AO/schedule.py latest --streams $W/streams.json --stream avm-bicep --last-days 7
python3 $AO/schedule.py latest --streams $W/streams.json --stream avm-bicep --month 2026-11
python3 $AO/schedule.py latest --streams $W/streams.json --stream avm-bicep --from 2026-11-24 --to 2026-11-30
```

It prints JSON: the `period`, the `stores` to read with their `last_success_at`,
`age_hours`, `final` (gathered after the month closed), `validate` result and last attempt,
and a `read` list with the `view.py` command for each (`--out VIEW.json` is yours to
replace). Exit 0 when the data may be read; **exit 1 with `refusal`** when a store is
missing, its last run failed, it did not validate OK, or an open month's last success is
older than `stale_after_hours` (`--max-age-hours H` changes the threshold for one call;
`--accept-stale` answers anyway and lists the problems under `overridden`, for a report
that then says how old its data is).

**A week across two months** (e.g. 2026-11-28..2026-12-04): the December store also holds
the carried days 2026-11-25..2026-11-30 (§4), so `latest` answers with ONE store and one
`view.py` over the whole week (an accumulated store, USAGE 2.1: views are window-scoped;
a view straddling two months carries no CI statistics, as for any manual store). A period
no single store holds (longer than the carried days, or a stream without them) comes back
as one `read` entry per month with `split_note`: read each month on its own, or gather
the whole period into its own store (USAGE §5.3 *Roll-ups*). Nothing here merges stores.

**The next commands, per cadence.** When one store holds the period, `latest` also returns
`next` (and prints it on stderr): the exact commands for the issue, in order — `view.py`
per repository (each member of a manifest stream, read from the store), `link.py VIEW
--series SERIES --people REGISTRY`, `newsletter.py VIEWS --outline > …outline.json` and
`newsletter.py VIEWS --work-package DIR` (reference/newsletter.md), all under
`<stream>/views/<from>_<to>/`. The layout comes from the streams file: `--month` gives the
**monthly** issue; any other period gives the **weekly** one when the stream's `cadence`
includes `weekly` (adding `--weekly` to the outline and the work package — without it the
outline uses the monthly layout, whatever the window's length), else the monthly one.
`--cadence weekly|monthly` decides for one call. Weekly and monthly issues keep separate
series indexes (`series-weekly.json` / `series.json`; per member under `series/` for a
manifest stream), so "since the last issue" compares like with like.

The skill's flow (SKILL.md): **scheduled job gathers → `schedule.py latest` → `view.py`
→ `link.py --people` → `newsletter.py --outline` (and `--work-package`) → write →
`--check-story` / `--check-newsletter`**. Without a scheduled workspace (no streams file,
or `latest` refuses and you choose not to override), it gathers on demand as before.

## 13b. Nightly social-post drafts

`social_drafts.py` runs after the gather (the wrappers call it) and writes the day's
social posts as **draft notes for review**. Nothing is posted, and no model writes the
text: each post is one fixed, neutral sentence per kind of post, built from what the daily
outline says the post must state (`reference/social.md`), then checked with the same
`--check-post` rules. The owner edits and approves the notes; the voice pass and the
posting service come after.

It is off until the streams file names a notes folder:

```json
"social": {
  "notes_dir": "~/notes/areas/me/content",
  "owner": "[[me]]",
  "visibility": "shared",
  "channels": ["x", "linkedin"],
  "tags": ["social"]
}
```

A stream may carry its own `social` object over these (`"hashtags": ["Bicep"]`,
`"enabled": false`, `"piece": "{stream}-{month}"`). `hashtags` end a LinkedIn post, all of them; an X post takes the first of them that still
fit its length, at most `x_hashtags` (default 2; 0 for none). `skip_kinds` lists the kinds of post that are not drafted; by default the four that are one
line of little use to a follower and that a busy repository has dozens of a month:
`closed_not_planned`, `closed_after_post`, `merged_no_release` and `merged_release_unknown`
(`"skip_kinds": []` drafts every kind). `since` (a day) sets where the first run
starts; without it the first run drafts **yesterday only**, never a month of history.

**What a run does**, per enabled stream, for the previous and the current month's store:

1. builds the month's view per repository under `<stream>/social/views/<YYYY-MM>/` (the
   newsletter's own views are not touched; stores are only read);
2. takes the posts whose day is from the start day up to **yesterday** (UTC), not pending,
   and not drafted before (`<stream>/social/drafted.json`);
3. writes each post's text for each channel, and checks them;
4. writes one note per post and channel as its own bundle, directly under the notes folder:
   `<notes_dir>/social-<day>-<channel>-…/index.md` (the folder's name is the note's
   `slug`; there is no `posts/` folder and no bundle inside another), and an `index.md`
   for that period under `<notes_dir>/<stream>-<YYYY-MM>/` (a blog piece at status `idea`)
   when there is none. An existing note is never overwritten, so an edited draft is safe.

**The note.** The body is the post text alone and holds **no link**: the posting step
adds the link from `source_url` (a reply on X, the first comment on LinkedIn). The text is
written and checked with its link, then the link is taken out. An X body stays under 240
characters; one that is longer fails the check. Everything else is a property:
`type: draft-post` (never `content-piece`, and no `format`, so a publisher that selects
blog pieces leaves it alone), `status: draft` (the only status this step writes),
`channel`, `post_day` (the day the post goes out: the day of the run that drafted it,
not the day of the record, which stays in the slug and the title), `source_url` (always
set; a weekly post's is its repository),
`issue` (the period piece's folder name, a plain string), `post_id` (the outline's id,
the ledger key of `reference/social.md`), `post_kind`, `stream`, `repository`, and
`check`. `publish_at` is written only when the settings name a time
(`"publish_time": "09:00"`, or one per channel as `{"x": "09:00", "default": "09:10"}`,
with `"publish_tz": "Europe/Dublin"`) and that time on `post_day` is still ahead: an
instant with its offset written out. A run after that time writes none.

The period piece's body is one sentence ("The issue for this period is not written yet.")
and names no drafts or folders, because it is public once the piece is published.

| `check` | Meaning |
|---|---|
| `passed` | the text passes the post check |
| `failed` | it does not; `check_problems` lists why (for example a release of twenty versions that cannot fit one post) |
| `not_written` | this step has no sentence for that kind of post; the note carries the facts instead |

**What a text tells.** A fixed sentence alone says that something happened, not what. So
each text also carries the record's own words, as quotes, as far as the channel's length
allows: a published version quotes its changelog items (one on X, up to four on LinkedIn);
a proposed module quotes its description; a breaking change declared in an open pull request
quotes the declared items; the weekly post names the pull requests people merged by title
(one on X, up to eight on LinkedIn, then those opened). A text that cannot be quoted as it
stands (it holds a double quote) is left out.

**Repositories that publish no module versions** (a language, a landing zone) are told by
two kinds of post: one per release of the repository (`release_published`; pre-releases and
patch releases that follow a release of the same line have none), written from the release notes when a writer is set; and the
weekly post, which names the week's merged work by title and its patch releases, since the
single-merge posts are in `skip_kinds`.

**A weekly post covers a whole week**, Monday to Sunday. A store holds one month, so a
month's view cuts the week its first day falls in (1 November 2026 is a Sunday: that view's
week 44 is one day). The step joins the earlier days from the month before's store, and the
post goes with the month its Sunday is in. A week in which only the earlier month had work
is taken over once the later month's coverage reaches its Sunday. Such a post is checked
against both months' views. When the month before has no store, the cut week keeps the days
the view has and says so in its dates.

**Posts with nothing to tell get no note.** A week in which no person merged anything
(only automation's dependency updates, or only opened work) has no weekly post. An
ownership change on a pattern (`*`) is not a module and has no post.

People are named by display name only, where the outline row gives one; no handle is ever
written.

**The writer (optional).** The assembled text states the facts; it does not tell a reader
why they matter. With `social.writer` set, a program of your choice writes each post:

```json
"writer": {"command": ["/path/to/program", "--its", "arguments"], "timeout": 300}
```

For each post the step runs the command once, with a brief on its standard input: the
rules (`social_drafts.WRITER_RULES`: lead with what changed and for whom, only what the
material states, record text in quotes, plain text, the room left in each channel), the
assembled text as the facts that must appear, and the material (the outline row, the pull
requests and issues with their descriptions, the changelog items). It reads the two posts
from the program's standard output, adds the hashtags, and **checks them with the post
check**. A post that fails is asked for once more with the problems listed; if it fails
again, the assembled text is kept. The note says which it holds: `written_by: writer` or
`written_by: assembled` (with `writer_problems`).

- The program gets no token from this step (`GITHUB_TOKEN` and `GH_TOKEN` are removed from
  its environment) and should be given no tools: the material is public record text, and a
  description can contain anything. The brief marks it as data.
- Nothing the writer prints is posted; the owner reviews every note.
- A program that fails, times out or prints nothing costs nothing: the assembled text stays.
- `--dry-run` does not call it.

```bash
python3 social_drafts.py --streams streams.json --dry-run            # list, write no note
python3 social_drafts.py --streams streams.json --since 2026-11-01   # reach back once
```

Exit 0 also when there was nothing to draft; 1 when a stream failed (the others are still
drafted); 2 for a usage or settings error. With `--dry-run` the views are still built.

## 13a. After a code upgrade: offline recompute

Some facts are derived from the clone and can be recomputed without the API when the code
that derives them improves. gather offers this today for module ownership
(`gather.py --recompute-ownership`: the window's `module_ownership` fact only, from the
stored records and the stream's clone; the window's other facts are kept). The runner wraps
it with the same safety as a gather:

```bash
python3 $AO/schedule.py recompute --streams $W/streams.json --stream avm-bicep --month 2026-11 --dry-run
python3 $AO/schedule.py recompute --streams $W/streams.json --stream avm-bicep --month 2026-11 --what ownership
```

It takes the lock, copies the month store, runs the recompute for every window the store
holds (the month and its carried days, oldest first) against the copy with the stream's
clone, validates the copy and swaps it in (`.prev` kept), and records the outcome under the
month's `last_recompute` in the stream's status (the gather's `last_success`, and so the
freshness `latest` reports, is unchanged). It needs no token (none is passed). Single
repository streams only: gather's recompute takes `--owner/--repo`. A failure leaves the
store as it was. `--what` offers what gather offers (`gather.py --help` lists its
`--recompute-*` flags; a test checks every one the runner names exists).

## 14. When a run fails

1. `python3 $AO/schedule.py status --streams $W/streams.json` names the stream, month,
   step and error; the run log (`last_run.log`) has gather's and validate's full output.
2. By step: `gather_failed` — read gather's message in the log (a refused token is named
   on a `TOKEN:` line by `status`: replace it, §7.2; a rate limit is waited out by gather
   itself); `token_failed` — the app could not mint a token: `auth_error` says why, and
   `token app-check` shows what GitHub answers (§7.1);
   `validate_failed` — USAGE §5.5 reads the report; `swap_failed` — something held the
   store open during the run (close it; the next run retries); `config_error` — fix the
   streams file or manifest (`schedule.py check`).
3. Re-run just that stream now: `$W/bin/activity-gather.sh --stream avm-bicep` (or
   `launchctl kickstart …`). The store you had is untouched until a run passes.
4. A month that stayed broken past its re-gather days can be gathered again any time:
   `--backfill 2026-11 --stream avm-bicep`.

## 15. Adding a stream

Add an entry to `streams[]` (for a manifest stream, write the manifest first), run
`schedule.py check`, `--dry-run --stream ID`, then backfill its history with
`--backfill YYYY-MM..YYYY-MM --stream ID`. From the next night it is gathered with the
others. To pause one, set `"enabled": false` (its stores and status stay).

**Adding a repository to a manifest stream.** Add it to the stream's `manifest.json` on the
machine (the copies under `examples/` are not read by the job). From the next night the
current month holds it, and during the re-gather days the previous month does too. Two
things to settle first:

- *Earlier months.* `--backfill` gathers **every** member of the month again, so the
  existing members' records move to today's titles, labels and states. To add only the new
  members to a month that already holds the others, gather with `--manifest … --resume` on a
  copy of the store: members already `ok` for the window are skipped. Leave alone the store
  of a month whose issue is minted and not yet released: a reader that lists the
  repositories from the store would count the new ones too, and disagree with the issue.
- *Social drafts.* A manifest stream's `social` settings apply to every member (§13b), so a
  new member's releases and weeks are drafted from the next night. Set the stream's
  `"social": {"enabled": false}` to prevent that; there is no per-member switch.

## 16. Disk growth

Measured: a month store of `Azure/bicep-registry-modules` is now about **85 MB** (every
commit of every PR is read; it was 14–16 MB before that); the people registry is about
**100 KB** plus about **30 KB per month** for `people-activity.json`. Per stream and month
that means the month store, plus while the month is gathered a `.prev` of the same size and
the `.next` copy during a run, plus for a weekly stream the carried days (about a fifth of a
month's records and one more set of per-window facts, so roughly +15–20 MB). The clone
grows as it is reused (that repository's `.git` was 13.5 MB, 23.1 MB after the first
PR-history fetch, and grows further as more PR heads are fetched; USAGE §5.6: check it
with `du -sh <stream>/clone`).

For the monorepo: about 85–105 MB × 12 ≈ **1.0–1.3 GB a year** of month stores. Working
space on top: during the first days of a month the current and the previous month each
have a `.prev`, and a run holds one `.next` copy, so up to about **3 × 85–105 MB ≈ 250–
320 MB** at the peak. The other streams are smaller repositories. `counts.bytes` in each
status entry gives the real figure per store; set `retention.store_months` to cap the
total.

## 17. Uninstall

```bash
launchctl bootout gui/$(id -u)/local.activity-overview.gather          # macOS
rm ~/Library/LaunchAgents/local.activity-overview.gather.plist
crontab -e                                                             # Linux: delete the line
security delete-generic-password -a "$USER" -s activity-gh-token       # a stored personal token
rm ~/.config/activity-overview/app.pem                                 # the app's key (then delete the
#   key, or the whole app, on the app's page on GitHub: Developer settings > GitHub Apps)
sudo pmset repeat cancel                                               # if you scheduled a wake
# the data: the workspace is self-contained; keep it (stores stay readable) or delete it
rm -r ~/activity-data
```
