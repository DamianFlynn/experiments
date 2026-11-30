#!/usr/bin/env python3
"""Nightly social-post drafts: one note per post and channel, for review.

After the scheduled gather, this step reads each stream's stores, asks
`newsletter.social_candidates` what became postable, writes a NEUTRAL text for
each post from the facts its outline row must state (no model: the text is a
fixed sentence per kind of post), checks it with `newsletter.check_posts`, and
writes one Markdown note per post and channel into a notes folder, with
`status: draft`. Nothing is posted. The owner reviews, edits and approves the
notes; the voice pass and the posting service come after that.

    python3 social_drafts.py --streams streams.json [--stream ID ...]
        [--today YYYY-MM-DD] [--since YYYY-MM-DD] [--dry-run]

Settings come from the streams file (`social`, see docs/SCHEDULING.md §12).
Stores are only read. The notes folder holds finished Markdown only.

Exit: 0 done (also when there was nothing to draft), 1 a stream failed (the
others are still drafted), 2 usage or configuration.
"""
import argparse
import datetime
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import newsletter  # noqa: E402
import schedule  # noqa: E402

VIEW_SCRIPT = os.path.join(HERE, "view.py")
LINK_SCRIPT = os.path.join(HERE, "link.py")
CHANNEL_TITLE = {"x": "X", "linkedin": "LinkedIn"}
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August",
          "September", "October", "November", "December")
DEFAULTS = {"enabled": True, "owner": None, "visibility": "shared",
            "piece": "{stream}-{month}", "channels": list(newsletter.SOCIAL_CHANNELS),
            "hashtags": [], "tags": ["social"],
            # an X post takes the first of the hashtags that fit its length, at
            # most this many (0: none)
            "x_hashtags": 2,
            # kinds of post that are not drafted: each is one line of little use
            # to a follower, and a busy repository has dozens a month
            "skip_kinds": ["closed_not_planned", "closed_after_post",
                           "merged_no_release", "merged_release_unknown"]}


# Kinds of post that are left out, with no note, when the record gives nothing to
# tell (a week in which no person merged anything; an ownership pattern)
NOTHING_TO_TELL = ("weekly_engineered", "owner_added", "deprecated")


class SocialError(ValueError):
    pass


# --- settings ------------------------------------------------------------------

def social_settings(raw, stream=None):
    """The `social` settings of the streams file, with a stream's own `social`
    object laid over them. Returns None when no notes folder is configured."""
    top = (raw or {}).get("social")
    if not isinstance(top, dict) or not top.get("notes_dir"):
        return None
    out = dict(DEFAULTS)
    out.update(top)
    own = next((s.get("social") for s in (raw.get("streams") or [])
                if stream and s.get("id") == stream), None)
    if isinstance(own, dict):
        out.update(own)
    unknown = sorted(set(out) - set(DEFAULTS) - {"notes_dir", "since"})
    if unknown:
        raise SocialError("streams file: social: unknown key(s) {}".format(", ".join(unknown)))
    if not isinstance(out["x_hashtags"], int) or isinstance(out["x_hashtags"], bool) \
            or out["x_hashtags"] < 0:
        raise SocialError("streams file: social.x_hashtags must be a whole number, 0 or more")
    if not isinstance(out["skip_kinds"], list):
        raise SocialError("streams file: social.skip_kinds must be a list")
    bad = [c for c in out["channels"] if c not in newsletter.SOCIAL_CHANNELS]
    if bad:
        raise SocialError("streams file: social: unknown channel(s) {}".format(", ".join(bad)))
    if out["owner"] and not re.match(r"^\[\[.+\]\]$", out["owner"]):
        raise SocialError("streams file: social.owner must be a [[link]]")
    out["notes_dir"] = os.path.expanduser(out["notes_dir"])
    return out


# --- the neutral text ------------------------------------------------------------

def long_date(day):
    """`2026-10-06` (or a timestamp starting with it) as `6 October 2026`."""
    d = datetime.date.fromisoformat(str(day)[:10])
    return "{} {} {}".format(d.day, MONTHS[d.month - 1], d.year)


def _module_name(info, area):
    name = (info or {}).get("display_name")
    return "the {} module ({})".format(name, area) if name else "the module {}".format(area)


def _first_module(ms):
    mods = ms.get("modules") or []
    return mods[0] if mods else {}


def _names(people):
    names = [p if isinstance(p, str) else (p or {}).get("name") for p in people or []]
    names = [n for n in names if n]
    if not names:
        return None
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _pr(ms):
    """The pull request a post is about: the merged one when there is one."""
    prs = ms.get("prs") or []
    return next((p for p in prs if p.get("state") == "merged"), prs[0] if prs else {})


def _tail(channel, link, hashtags):
    """How a post ends: the link on the same line for X; its own paragraph and
    the hashtags for LinkedIn."""
    if channel == "x":
        return " " + link
    tags = " ".join("#" + t.lstrip("#") for t in hashtags[:newsletter.LINKEDIN_HASHTAGS])   # [:None] is every one
    return "\n\n" + link + ("\n\n" + tags if tags else "")


def _quoted_title(title):
    """A title of the record as a quote in plain text: code spans lose their
    backticks (the check compares it the same way), inner quotes become single."""
    return '"{}"'.format(str(title or "").replace("`", "").replace('"', "'").strip())


def build_facts(views):
    """What the record says beyond an outline row, for a post that tells what
    happened: the changelog items of each published version, and the title of
    each pull request. {"changelog": {(module, version): [text]},
    "titles": {(owner/repo, number): title}}."""
    facts = {"changelog": {}, "titles": {}}
    for view in views:
        slug = newsletter._slug(view)
        for pr in view.get("prs") or []:
            # a dependency update by an automation account is not told by title
            if pr.get("title") and not str(pr.get("author") or "").endswith("[bot]"):
                facts["titles"][(slug, pr.get("number"))] = pr["title"]
        for mod in (view.get("module_changes") or {}).get("modules") or []:
            for entry in mod.get("changelog") or []:
                items = [i.get("text") for sec in entry.get("sections") or []
                         for i in sec.get("items") or [] if i.get("text")]
                if items:
                    facts["changelog"][(mod.get("area"), entry.get("version"))] = items
    return facts


def _quotable(text):
    """A record text as it is quoted in a post, or None when it cannot be
    (it holds a double quote, or a line break)."""
    text = str(text or "").replace("`", "").strip()
    return None if not text or '"' in text or "\n" in text else '"{}"'.format(text)


def _add_while_fits(body, lead, pieces, tail, channel, most, sep=" "):
    """`body` with `lead` and as many of `pieces` as keep the post within its
    channel's limit (at most `most`); `body` unchanged when not even one fits."""
    limit = newsletter.X_LIMIT if channel == "x" else newsletter.LINKEDIN_LIMIT
    size = newsletter.x_length if channel == "x" else len
    out, taken = body, []
    for piece in pieces:
        if len(taken) >= most:
            break
        cand = body + lead + sep.join(taken + [piece])
        if size(cand + tail) > limit:
            break
        taken.append(piece)
        out = cand
    return out


def draft_text(row, channel, repo, hashtags=(), x_hashtags=0, facts=None):
    """The neutral text of one post for one channel, from what its outline row
    must state; None for a kind of post this step has no sentence for (the
    note then says so and carries the facts). Plain text, facts only. On X a
    text over the limit is written again in a compact form (the module by its
    path alone)."""
    facts = facts or {"changelog": {}, "titles": {}}
    text = _draft_text(row, channel, repo, hashtags, False, facts)
    if text and channel == "x" and newsletter.x_length(text) > newsletter.X_LIMIT:
        text = _draft_text(row, channel, repo, hashtags, True, facts)
    if text and channel == "x":
        # the first hashtags, in the settings' order, while the post still fits
        for tag in list(hashtags)[:max(0, int(x_hashtags or 0))]:
            longer = "{} #{}".format(text, tag.lstrip("#"))
            if newsletter.x_length(longer) > newsletter.X_LIMIT:
                break
            text = longer
    return text


def _draft_text(row, channel, repo, hashtags, compact, facts):
    ms, trig = row.get("must_state") or {}, row.get("trigger")
    mod = _first_module(ms)
    area, info = mod.get("area") or ms.get("module"), mod.get("info") or ms.get("info")
    what = _module_name(None if compact else info, area) if area else None
    pr = _pr(ms)
    where = "pull request #{}{}".format(pr.get("number"), " in {}".format(repo)
                                        if repo and not area else "") if pr else None
    if trig == "published" and ms.get("released"):
        rels = ms["released"]
        first = rels[0]
        body = "Published: version {} of {}".format(first["version"], what)
        if channel == "linkedin":
            body += ", on {}".format(long_date(first["date"]))
        body += "."
        # a child module is named by its path below the first module
        root = first["module"].rstrip("/") + "/"
        if rels[1:]:
            body += " Also published: {}.".format(", ".join(
                "{} {}".format(rel["module"][len(root):] if rel["module"].startswith(root)
                               else rel["module"], rel["version"]) for rel in rels[1:]))
        if ms.get("breaking"):
            body += " The release is declared a breaking change: check before upgrading."
        if compact:
            # the path and the versions, nothing else
            body = "Published: {} {}{}.{}".format(
                first["module"], first["version"],
                "".join(", {} {}".format(
                    rel["module"][len(root):] if rel["module"].startswith(root)
                    else rel["module"], rel["version"]) for rel in rels[1:]),
                " Breaking change." if ms.get("breaking") else "")
        tail = _tail(channel, first["url"], hashtags)
        limit = newsletter.X_LIMIT if channel == "x" else newsletter.LINKEDIN_LIMIT
        size = newsletter.x_length if channel == "x" else len
        # what the version changed, in the changelog's own words
        quotes = [q for q in map(_quotable, facts["changelog"].get(
            (first["module"], first["version"])) or []) if q]
        body = _add_while_fits(body, " From its changelog: ", quotes, tail, channel,
                               1 if channel == "x" else 4)
        if size(body + tail) > limit and (compact or channel != "x"):
            # too many versions for one post: name as many as fit and say so; the
            # check then fails on the versions left out, for the owner to decide
            more = " More versions were published with it."
            parts = ["{} {}".format(first["module"], first["version"])]
            for rel in rels[1:]:
                nxt = parts + ["{} {}".format(rel["module"], rel["version"])]
                if size("Published: " + ", ".join(nxt) + "." + more + tail) > limit:
                    break
                parts = nxt
            body = "Published: " + ", ".join(parts) + "." + more
        return body + tail
    if trig in ("merged_not_published", "merged_release_unknown", "merged_no_release") \
            and pr and ms.get("merged_on") and (what or row.get("title")):
        if what:
            body = "Merged on {}: a change to {}, in {}.".format(
                long_date(ms["merged_on"]), what, where)
        else:
            body = "Merged on {}: {}, {}.".format(
                long_date(ms["merged_on"]), _quoted_title(row["title"]), where)
        if trig == "merged_not_published":
            for d in ms.get("declared") or []:
                body += " It declares version {}.".format(d["version"])
            body += " Merged, not yet published."
        elif trig == "merged_no_release":
            body += " No version change."
        else:
            body += " Release status not known."
        if ms.get("breaking"):
            body += " The change is declared breaking."
        return body + _tail(channel, pr["url"], hashtags)
    if trig == "new_module_proposed" and pr and what:
        rtype = (info or {}).get("resource_type")
        body = "Proposed new module: {}{}, in an open pull request. Not published.".format(
            what[4:] if what.startswith("the ") else what,
            ", for {}".format(rtype) if rtype else "")
        tail = _tail(channel, pr["url"], hashtags)
        desc = _quotable((info or {}).get("description"))
        if desc and not compact:
            body = _add_while_fits(body, " Its description: ", [desc], tail, channel, 1)
        return body + tail
    if trig == "breaking_declared_open" and pr and what:
        body = ("Pull request #{} declares a breaking change to {}. It is open, not merged, "
                "and not published.".format(pr["number"], what))
        tail = _tail(channel, pr["url"], hashtags)
        quotes = [q for q in map(_quotable, ms.get("items") or []) if q]
        body = _add_while_fits(body, " Declared breaking: ", quotes, tail, channel,
                               1 if channel == "x" else 4)
        return body + tail
    if trig in ("closed_not_planned", "closed_after_post") and (ms.get("item") or {}).get("url"):
        item = ms["item"]
        body = "{} #{}, {}, was {} on {}.".format(
            "Pull request" if item.get("type") == "pr" else "Issue", item["number"],
            _quoted_title(item.get("title")), ms.get("state") or "closed",
            long_date(ms["closed_on"]))
        if compact:
            body = "{} #{} was {} on {}.".format(
                "Pull request" if item.get("type") == "pr" else "Issue", item["number"],
                ms.get("state") or "closed", long_date(ms["closed_on"]))
        if area:
            body += " It was for the module {}.".format(area)
        body += " Reason given: {}.".format(str(ms["reason"]).replace("_", " ")) \
            if ms.get("reason") else " No reason is stated."
        return body + _tail(channel, item["url"], hashtags)
    if trig in ("owner_added", "deprecated") and "*" in str(area or ""):
        return None            # an ownership pattern, not a module
    if trig == "owner_added" and what and ms.get("module_url"):
        who = _names(ms.get("people"))
        body = "{} has a new owner: {} added to its owner file on {}.".format(
            what[0].upper() + what[1:],
            "{} was".format(who) if who else "an owner was", long_date(row["day"]))
        return body + _tail(channel, ms["module_url"], hashtags)
    if trig == "deprecated" and area and ms.get("module_url"):
        body = "Deprecated on {}: {}.".format(long_date(row["day"]), what)
        link = ms["module_url"]
        rpl = ms.get("replacement") or {}
        if rpl.get("module") and rpl.get("module_url"):
            body += " The replacement is {}: {}".format(rpl["module"], rpl["module_url"])
        else:
            body += " No replacement is named."
        return body + _tail(channel, link, hashtags)
    if trig == "weekly_engineered" and ms.get("themes") and repo:
        tail = _tail(channel, "https://github.com/{}".format(repo), hashtags)
        span = "{} to {}".format(long_date(ms["covers_from"]), long_date(ms["covers_to"]))

        def named(numbers):
            out = []
            for n in numbers or []:
                q = _quotable(facts["titles"].get((repo, n)))
                if q:
                    out.append("{} (#{})".format(q, n))
            return out
        merged = [x for t in ms["themes"] for x in named(t.get("merged"))]
        done = {n for t in ms["themes"] for n in t.get("merged") or []}
        opened = [x for t in ms["themes"]
                  for x in named([n for n in t.get("opened") or [] if n not in done])]
        most = 1 if channel == "x" else 8
        body = "Engineering work in {}, {}.".format(repo, span)
        told = body
        if not merged:
            return None        # nothing a person merged that week: no post
        told = _add_while_fits(told, " Merged: ", merged, tail, channel, most, "; ")
        if told == body:
            return None        # not even one title fits
        told += "."
        if opened and channel != "x":
            more = _add_while_fits(told, " Opened: ", opened, tail, channel, most, "; ")
            told = more + "." if more != told else told
        return told + tail
    return None


def post_block(row, channel, text):
    return "<!-- post: {} channel: {} day: {} -->\n{}\n<!-- /post -->\n".format(
        row["post_id"], channel, row["day"], text)


# --- the notes -------------------------------------------------------------------

def _yaml(value):
    """A YAML scalar or flow list that every reader takes as the same value."""
    if isinstance(value, list):
        return "[" + ", ".join(_yaml(v) for v in value) + "]"
    if isinstance(value, bool):
        return "true" if value else "false"
    return "'" + str(value).replace("'", "''") + "'"


def slugify(text, limit=80):
    s = re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")
    return (s[:limit].rstrip("-")) or "post"


def note_slug(row, channel):
    """Stable per post and channel, so a second run finds the note it wrote."""
    pid = row["post_id"]
    kind, _, rest = pid.partition(":")
    tail = rest.split(":", 1)[1] if ":" in rest else rest
    repo = rest.split(":", 1)[0].split("/")[-1]
    # starts with a letter: the notes folder's slug rule
    return slugify("social-{}-{}-{}-{}-{}".format(row["day"], channel, kind, repo, tail))


def post_title(row, channel, stream_title):
    ms = row.get("must_state") or {}
    area = (_first_module(ms).get("area") or ms.get("module") or ms.get("week")
            or row.get("story") or "")
    return "{}: {} {} ({}, {})".format(stream_title, row["trigger"].replace("_", " "), area,
                                       CHANNEL_TITLE.get(channel, channel), row["day"]).replace("  ", " ")


def render_note(row, channel, text, check, settings, stream, repo, today):
    """The Markdown of one draft note. The body is the post text alone, so the
    posting step can take it as it stands; everything else is a property."""
    ms = row.get("must_state") or {}
    link = (ms.get("released") or [{}])[0].get("url") or _pr(ms).get("url") \
        or ms.get("module_url") or row.get("url")
    props = [("type", "draft-post"),
             ("title", post_title(row, channel, stream["title"])),
             ("status", "draft")]
    if settings.get("owner"):
        props.append(("owner", settings["owner"]))
    props += [("visibility", settings["visibility"]),
              ("slug", note_slug(row, channel)),
              ("tags", list(settings["tags"]) + [stream["id"]]),
              ("created", today),
              ("channel", channel),
              ("post_day", row["day"]),
              ("post_id", row["post_id"]),
              ("post_kind", row["trigger"]),
              ("stream", stream["id"]),
              ("repository", repo or ""),
              ("check", check["result"])]
    if link:
        props.append(("source_url", link))
    if check.get("length") is not None:
        props.append(("length", str(check["length"])))
    if check.get("problems"):
        props.append(("check_problems", check["problems"]))
    head = "---\n" + "\n".join("{}: {}".format(k, _yaml(v)) for k, v in props) + "\n---\n\n"
    if text is None:
        body = ("No text was written: this step has no sentence for a post of kind `{}`.\n"
                "Its facts:\n\n```json\n{}\n```\n".format(
                    row["trigger"], json.dumps(ms, indent=1, ensure_ascii=False)))
    else:
        body = text + "\n"
    return head + body


def render_piece_stub(title, settings, stream_id, today):
    props = [("type", "content-piece"), ("title", title), ("format", "blog"),
             ("status", "idea")]
    if settings.get("owner"):
        props.append(("owner", settings["owner"]))
    props += [("visibility", settings["visibility"]),
              ("tags", [stream_id]), ("created", today)]
    return ("---\n" + "\n".join("{}: {}".format(k, _yaml(v)) for k, v in props) + "\n---\n\n"
            "The issue for this period is not written yet. The social-post drafts of the "
            "period are in `posts/`.\n")


def check_result(report, row, channel):
    """One post's check as {result, length, problems}, from check_posts' report."""
    hit = next((r for r in report.get("posts") or []
                if r.get("post_id") == row["post_id"] and r.get("channel") == channel), None)
    if hit is None:
        return {"result": "not_checked", "problems": [report.get("error") or "no result"]}
    skip = {"post_id", "channel", "day", "length", "ok", "facts"}
    problems = []
    for key, value in hit.items():
        if key in skip or not value:
            continue
        if key == "must_state_missing":
            problems += ["must state: {}".format(v) for v in value]
        else:
            problems.append("{}: {}".format(key, json.dumps(value, ensure_ascii=False)[:200]))
    return {"result": "failed" if problems else "passed", "length": hit.get("length"),
            "problems": problems}


# --- one stream --------------------------------------------------------------------

def read_json(path, default):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def write_text(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp, path)


def build_views(cfg, stream, store, lo, hi, run=subprocess.run):
    """view.py and link.py for the store's month, one view per repository, under
    the stream's own `social/views/` (the newsletter's views are not touched)."""
    out_dir = os.path.join(schedule.stream_dir(cfg, stream), "social", "views",
                           lo.isoformat()[:7])
    if stream["kind"] == "repo":
        members = [(["--project", stream["owner"], "--repo", stream["repo"]], "bundle.json",
                    "{}/{}".format(stream["owner"], stream["repo"]))]
    else:
        project = schedule.manifest_project(stream) or ""
        members = [(["--project", project, "--repo", repo],
                    repo.replace("/", "__") + ".json", repo)
                   for repo in schedule.store_repos(store, project)]
    views = []
    for scope, name, repo in members:
        path = os.path.join(out_dir, name)
        os.makedirs(out_dir, exist_ok=True)
        for argv in ([sys.executable, VIEW_SCRIPT, "--store", store, *scope, "--from",
                      lo.isoformat(), "--to", hi.isoformat(), "--out", path],
                     [sys.executable, LINK_SCRIPT, path, "--people", cfg["people"]]):
            done = run(argv, capture_output=True, text=True)
            if done.returncode:
                raise SocialError("{} failed (exit {}): {}".format(
                    os.path.basename(argv[1]), done.returncode,
                    (done.stderr or "").strip()[-400:]))
        views.append((path, repo))
    return views


def draft_stream(cfg, raw, stream, today, since=None, dry_run=False, log=print,
                 build=build_views):
    """Draft what became postable for one stream. Returns the number of notes
    written (or that would be, with dry_run)."""
    settings = social_settings(raw, stream["id"])
    if settings is None or not settings["enabled"]:
        return 0
    sdir = os.path.join(schedule.stream_dir(cfg, stream), "social")
    state_path = os.path.join(sdir, "drafted.json")
    state = read_json(state_path, {}) or {}
    drafted = dict(state.get("posts") or {})
    # the first run drafts from yesterday on, never a whole month of history
    yesterday = (today - datetime.timedelta(days=1)).isoformat()
    start = since or settings.get("since") or state.get("since") or yesterday
    registry = read_json(cfg["people"], None)
    written = 0
    this = today.replace(day=1)
    for first in (schedule.prev_month(this), this):
        store = schedule.store_path(cfg, stream, first)
        if not os.path.exists(store):
            continue
        lo, hi = schedule.month_bounds(first)
        loaded = []
        for path, repo in build(cfg, stream, store, lo, hi):
            loaded.append((read_json(path, None), repo))
        views = [v for v, _r in loaded if v]
        if not views:
            continue
        default_repo = loaded[0][1] if len(loaded) == 1 else None
        cand = newsletter.social_candidates(newsletter.join_members(views))
        facts = build_facts(views)
        rows = [r for r in cand["posts"] + cand["weekly"]
                if start <= r["day"] <= yesterday and not r["must_state"].get("pending")
                and r["post_id"] not in drafted
                and r["trigger"] not in settings["skip_kinds"]]
        if not rows:
            log("{} {}: nothing new to draft".format(stream["id"], first.isoformat()[:7]))
            continue
        texts, blocks, kept = {}, [], []
        for row in rows:
            repo = row.get("repo") or default_repo
            for ch in settings["channels"]:
                text = draft_text(row, ch, repo, settings["hashtags"],
                                  settings["x_hashtags"], facts)
                texts[(row["post_id"], ch)] = text
                if text is not None:
                    blocks.append(post_block(row, ch, text))
            if row["trigger"] in NOTHING_TO_TELL and all(
                    texts[(row["post_id"], ch)] is None for ch in settings["channels"]):
                log("{} {} {}: nothing to tell, not drafted".format(
                    stream["id"], row["day"], row["post_id"]))
                drafted[row["post_id"]] = {"day": row["day"], "drafted": None}
            else:
                kept.append(row)
        rows = kept
        report = newsletter.check_posts(views, "\n".join(blocks), registry=registry,
                                        candidates=cand) if blocks else {"posts": []}
        for row in rows:
            repo = row.get("repo") or default_repo
            month = row["day"][:7]
            piece = os.path.join(settings["notes_dir"], settings["piece"].format(
                stream=stream["id"], month=month))
            index = os.path.join(piece, "index.md")
            if not os.path.exists(index) and not dry_run:
                d = datetime.date.fromisoformat(month + "-01")
                write_text(index, render_piece_stub(
                    "{}: {} {}".format(stream["title"], MONTHS[d.month - 1], d.year),
                    settings, stream["id"], today.isoformat()))
            for ch in settings["channels"]:
                text = texts[(row["post_id"], ch)]
                check = check_result(report, row, ch) if text is not None else \
                    {"result": "not_written", "problems": []}
                path = os.path.join(piece, "posts", note_slug(row, ch) + ".md")
                log("{} {} {} [{}] -> {}".format(stream["id"], row["day"], row["post_id"],
                                                 check["result"], path))
                if not dry_run and not os.path.exists(path):   # never over an edited note
                    write_text(path, render_note(row, ch, text, check, settings, stream,
                                                 repo, today.isoformat()))
                written += 1
            drafted[row["post_id"]] = {"day": row["day"], "drafted": today.isoformat()}
    if not dry_run:
        write_text(state_path, json.dumps(
            {"kind": "social_drafted", "since": start, "posts": drafted},
            indent=1, sort_keys=True) + "\n")
    return written


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--streams", required=True, help="the streams file (JSON)")
    ap.add_argument("--stream", action="append", metavar="ID",
                    help="only this stream (repeatable)")
    ap.add_argument("--today", metavar="YYYY-MM-DD", help="plan as if today (UTC) were this")
    ap.add_argument("--since", metavar="YYYY-MM-DD",
                    help="draft posts from this day on (default: yesterday on the first run)")
    ap.add_argument("--dry-run", action="store_true", help="list what would be drafted")
    args = ap.parse_args(argv)
    try:
        cfg = schedule.load_streams(args.streams)
        raw = read_json(args.streams, {})
        if social_settings(raw) is None:
            raise SocialError("streams file: no `social.notes_dir`: nowhere to write drafts")
        today = datetime.date.fromisoformat(args.today) if args.today else \
            datetime.datetime.now(datetime.timezone.utc).date()
        if args.since:
            datetime.date.fromisoformat(args.since)
        streams = schedule.select_streams(cfg, args.stream or [])
    except (SocialError, schedule.ConfigError, ValueError) as exc:
        sys.stderr.write("error: {}\n".format(exc))
        return 2
    failed = total = 0
    for stream in streams:
        if not stream.get("enabled", True) and not args.stream:
            continue
        try:
            total += draft_stream(cfg, raw, stream, today, since=args.since,
                                  dry_run=args.dry_run)
        except (SocialError, OSError, ValueError, KeyError) as exc:
            failed += 1
            sys.stderr.write("error: {}: {}\n".format(stream["id"], exc))
    print("social drafts: {} note(s){}, {} stream(s) failed".format(
        total, " (dry run)" if args.dry_run else "", failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
