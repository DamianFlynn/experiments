# Handover: continuing the activity-overview work on the workstation

A point-in-time note (28 November 2026) for a new working session that picks this up on
the owner's always-on Mac. It says what exists, what is decided, what is open and what to
do next. Everything the code does is documented elsewhere; this note points there instead
of repeating it. Delete or replace it when it is stale.

## 1. What this is

The `activity-overview` skill (`.claude/skills/activity-overview/`) turns GitHub activity
into reader-facing writing, in separate steps:

1. **Gather** (scripted, nightly): `schedule.py run` → `gather.py` → a SQLite store per
   stream and month, validated before it replaces the previous one.
2. **Read** (on demand): `schedule.py latest` → `view.py` → `link.py` → `newsletter.py`
   outline / work package → written stories → checks.
3. **Outputs**: a monthly (or weekly) newsletter that tells every story, and daily social
   post drafts for LinkedIn and X.

Read first, in this order: `SKILL.md`, `docs/USAGE.md`, `docs/SCHEDULING.md`,
`reference/newsletter.md`, `reference/social.md`, `BUNDLE.md` (view keys, "The relation
API"). Design background: `docs/HLD.md`, `docs/LLD.md`.

## 2. State of the code

Everything is merged on `master` (PRs #119–#123). Unit suite:
`python3 -m unittest discover -s .claude/skills/activity-overview -p 'test_*.py'`
(3,606 tests, 6 environment skips; it also passes as an ordinary user).

| Area | Where | Notes |
|---|---|---|
| Deep gather (every commit of every PR, checks, review threads, ownership, lifecycle) | `gather.py`, `graphstore.py`, `extract.py` | about 25–30 minutes for a month of `Azure/bicep-registry-modules` |
| Linked view: stories grouped landed / in flight / stalled / closed / plumbing, themes, people, releases | `link.py`, `derive.py` | |
| Relations between stories (blocked by, depends on, follow-up, caused by, stacked on, content landed in) | `link.py` "relation API" | one shared parser, evidence per pair, `relation_holds`, stream-wide graph |
| Newsletter outline, work package, checks | `newsletter.py`, `reference/newsletter.md` | every claim checked against the record |
| Daily social posts, ledger, post check, voice-pass check | `newsletter.py --daily`, `reference/social.md` | drafts only; nothing posts |
| Scheduled runner, tokens (app route, weekly fallback), secret-path policy | `schedule.py`, `docs/SCHEDULING.md` §7 | macOS-specific parts untested |

Samples to read (real October 2026 data, `Azure/bicep-registry-modules`):

- `samples/newsletter/avm-bicep-2026-10.md`: the full issue, including "How the work
  connects".
- `samples/social/avm-bicep-2026-10-social.md` and `…-week41.posts.md`: the month as
  posts, one week written out for both channels.

## 3. Decisions the owner has made

**Newsletter**
- Length is irrelevant; it must tell the story. A busy month is a long issue.
- Order: new, then changed, then breaking. All the stories of the period.
- Each story states its state (landed, in flight, stalled, plumbing) and stories are
  grouped by it. Plumbing is told as "what was engineered", per theme.
- Modules, patterns and resources are linked, with versions where known. "Landed" must
  say whether a version was published.
- Automation accounts are credited for what they are. Module ownership (maintainer
  needed, added, removed, orphaned, deprecated) is a section.
- Stories that depend on each other are joined, within a repository and across the
  repositories of a group: "stuff depends on other people and artifacts".

**Social posts**
- Channels: LinkedIn and X. One post per story, at the first event a reader can act on
  (version published; else merged and not published after a three-day hold).
- Text is written neutral; a separate step adjusts the voice; the check runs again after
  it. Drafts are approved by the owner; nothing is auto-published.
- One weekly engineering post per repository. Deprecations post, naming the replacement
  when the record names one. Closed stories post selectively (a story already posted
  about, or a user-facing request closed without merging).
- A posting service is already set up by the owner; nothing is wired to it yet.

**Operations**
- The gather runs as a scheduled job on the always-on Mac (never sleeps, logs in after a
  power failure). The stores live on local disk outside any synced folder and outside the
  notes vault; the owner backs them up to a server (SCHEDULING §8.1). Finished Markdown
  goes into the vault.
- Token: a private GitHub App on the owner's account (one-hour tokens minted per gather);
  the weekly personal token (`token renew`) is the fallback. The target enterprise
  refuses personal tokens that live longer than 8 days.
- Streams (in `examples/streams.json`): AVM Bicep; AVM Terraform (manifest); Bicep;
  deployment stacks; enterprise landing zones (`Azure/Enterprise-Scale`,
  `Azure/alz-bicep-accelerator`); AI landing zones (`Azure/AI-Landing-Zones`,
  `Azure/agent-landing-zone`, `Azure-Samples/ai-hub-gateway-solution-accelerator`).

**People and privacy** (never relax these)
- Never store a company string, bio or email. Display name only. Unknown affiliation is
  never called community. `do_not_name` is respected. People are never characterised.
- No @handle in a post unless the registry marks it confirmed for that channel.

## 4. Rules for working in this repository

- Root `CLAUDE.md`: **no attribution lines in commit messages**, of any kind, including
  commits by helpers. This overrides any tool default.
- Commits are signed. Check: `git cat-file -p HEAD | grep -c "SSH SIGNATURE"` prints 2.
- Never commit, print, log or put on a command line a token or private key.
- No tool, model or vendor names in repository text. In newsletter text an automated
  author is "an automation account (a coding agent)" or "an automated code-review
  account".
- Do not weaken or delete tests to get green.
- A pull request per change; before merge: unit CI green on 3.11 / 3.12 / 3.13, the
  automated review's findings verified, fixed, answered and resolved, and a live run on
  the head commit when gather code changed. Merge only on the owner's say-so.
- One live gather at a time (shared API budget).

## 5. What to do next, in order

1. **Set the scheduled gather up on this Mac.** Follow `docs/SCHEDULING.md` §9 (first-time
   setup), §7.1 (the app route) and §10 (launchd). Workspace `~/activity-data`. The owner
   does the steps on github.com (create the private app, download its key, install it on
   their account). Move the key out of `~/Downloads` into `~/.config/activity-overview`
   before using it, as the steps say.
2. **Run `schedule.py token app-check`.** This answers the main open question: whether
   the target enterprise accepts an installation token of an app installed on a personal
   account, by REST and by GraphQL. If it says NOT USABLE, switch `token.store` to
   `keychain` and use `token renew` (§7.2).
3. **One real gather**, smallest stream first (deployment stacks, current month), then
   AVM Bicep. Record duration, store size and any failure text. Then install the nightly
   schedule when the owner says so.
4. **Note every macOS-specific path as worked or failed** with the exact message; none
   has run on a Mac: signing with the system `openssl`, the keychain write through
   `security -i` and its read-back, `launchctl kickstart`, the notification, the
   secret-path checks on a real macOS layout (ACLs are not read).
5. **Backfill October 2026 for AVM Bicep** on this Mac, so the sample issue can be
   regenerated from a store that lives here (the store used so far lived in a temporary
   work area and is gone; the last CI run of the workflow on `master` uploads a
   `journey.db` artifact that can be downloaded instead, while it is retained).
6. **First group gather** (a landing-zone group). It is the first real multi-repository
   store: check the cross-repository relation join, the per-repository weekly post and
   the group newsletter on it. So far these are tested on synthetic fixtures only.
7. **Owner's reading.** The owner has read the October issue in an earlier version and
   has not yet commented on the current one or on the social-post sample. Ask for
   comments; expect changes to wording rules.

## 6. Open items

**Waiting on the owner**
- Comments on the current October issue and the social-post sample.
- Cadence for deployment stacks and the two landing-zone groups (monthly today; weekly
  possible). Whether Bicep and deployment stacks stay separate newsletters.
- Whether the label-only "orphaned" hold of seven days is right.
- The posting service's API or existing integration, to hand approved posts over.
- When to close issue #97.

**Known gaps, not started**
- GitHub's own tracked-by / sub-issue links are not gathered (a small gather change and a
  re-gather); today dependencies come only from text and shared commits.
- A single repository whose gather needs more than an hour cannot refresh an app token
  mid-run; group streams resume per member (SCHEDULING §7.1).
- The whole-issue check does not catch every stale "next move" claim.
- In a group issue, a bare `#N` in a paragraph that spans two repositories under no
  repository heading is not checked; write `owner/repo#N`.
- The wrappers check the token file and then source it by path (documented gap).
- The post for issue #6001 in October is triggered by a breaking item for another module
  and reads awkwardly; undecided whether it should be about that module.

**October 2026 reference numbers** (AVM Bicep, for comparison after a backfill)
- 160 pull requests, 1,284 commits read. Story groups: 14 landed, 10 in flight, 31
  stalled, 3 closed, 72 plumbing. 14 modules without an owner; 12 deprecated; 40 stubs;
  6 proposed modules.
- 191 relations between stories, 166 of them bare mentions; 6 still waiting (all built on
  another open pull request); 34 in-story relations.
- Social: 23 story posts and 4 weekly posts, one weekly post pending past the window.
