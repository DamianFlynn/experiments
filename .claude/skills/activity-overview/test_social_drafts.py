"""The nightly social-post drafts (social_drafts.py): the neutral text per kind
of post, the note written for review, and one stream's run.

The rows in fixtures/social_rows.json are outline rows of a real month, one
per kind of post, with the people renamed."""
import datetime
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import newsletter  # noqa: E402
import social_drafts as sd  # noqa: E402

REPO = "Azure/bicep-registry-modules"
with open(os.path.join(HERE, "fixtures", "social_rows.json"), encoding="utf-8") as _fh:
    ROWS = json.load(_fh)
BY_TRIGGER = {}
for _row in ROWS:
    BY_TRIGGER.setdefault(_row["trigger"], _row)
MANY = ROWS[-1]            # a release of one module and four child modules
WEEK = BY_TRIGGER["weekly_engineered"]
WEEK_MERGED = [n for t in WEEK["must_state"]["themes"] for n in t["merged"]]
WEEK_OPENED = [n for t in WEEK["must_state"]["themes"] for n in t["opened"]
               if n not in WEEK_MERGED]
_REL = BY_TRIGGER["published"]["must_state"]["released"][0]
# what the record says beyond the rows: titles and changelog items
VIEW = {"meta": {"owner": "Azure", "repo": "bicep-registry-modules"},
        "prs": [{"number": n, "title": "fix: thing `{}`".format(n), "author": "person-a"}
                for n in WEEK_MERGED + WEEK_OPENED]
        + [{"number": 1, "title": "chore(deps): bump x", "author": "dependabot[bot]"}],
        "module_changes": {"modules": [{"area": _REL["module"], "changelog": [
            {"version": _REL["version"], "sections": [{"items": [
                {"text": "Added `kind` to the rule."}, {"text": 'Has a "quote" inside.'},
                {"text": "Second change."}]}]}]}]}}
FACTS = sd.build_facts([VIEW])


class TestText(unittest.TestCase):
    def test_every_kind_has_a_text_within_its_channel_limits(self):
        for row in ROWS:
            for ch in ("x", "linkedin"):
                with self.subTest(trigger=row["trigger"], channel=ch):
                    text = sd.draft_text(row, ch, REPO, ["Bicep", "AzureVerifiedModules"],
                                         facts=FACTS)
                    self.assertTrue(text)
                    if ch == "x":
                        self.assertLessEqual(newsletter.x_length(text), sd.X_LIMIT)
                        self.assertNotIn("#Bicep", text)
                    else:
                        self.assertLessEqual(len(text), newsletter.LINKEDIN_LIMIT)
                        self.assertTrue(text.endswith("#Bicep #AzureVerifiedModules"))
                    self.assertIsNone(newsletter._MARKDOWN_RE.search(text))

    def test_published_names_version_module_and_tag_link(self):
        row = BY_TRIGGER["published"]
        rel = row["must_state"]["released"][0]
        text = sd.draft_text(row, "linkedin", REPO)
        self.assertIn("Published: version {}".format(rel["version"]), text)
        self.assertIn(rel["module"], text)
        self.assertIn(rel["url"], text)
        self.assertIn(sd.long_date(rel["date"]), text)

    def test_many_releases_use_the_compact_form_on_x_and_keep_every_version(self):
        text = sd.draft_text(MANY, "x", REPO)
        self.assertLessEqual(newsletter.x_length(text), sd.X_LIMIT)
        for rel in MANY["must_state"]["released"]:
            self.assertIn(rel["version"], text)
        self.assertIn("Breaking change.", text)

    def test_states_that_gate_the_check_are_said(self):
        self.assertIn("Merged, not yet published.",
                      sd.draft_text(BY_TRIGGER["merged_not_published"], "x", REPO))
        self.assertIn("Not published.",
                      sd.draft_text(BY_TRIGGER["new_module_proposed"], "x", REPO))
        self.assertIn("open, not merged",
                      sd.draft_text(BY_TRIGGER["breaking_declared_open"], "x", REPO))
        self.assertIn("No replacement is named.",
                      sd.draft_text(BY_TRIGGER["deprecated"], "x", REPO))

    def test_a_named_replacement_is_linked(self):
        row = json.loads(json.dumps(BY_TRIGGER["deprecated"]))
        row["must_state"]["replacement"] = {"module": "avm/res/a/b",
                                            "module_url": "https://github.com/o/r/tree/main/avm/res/a/b"}
        text = sd.draft_text(row, "x", REPO)
        self.assertIn("The replacement is avm/res/a/b: https://github.com/o/r/tree/main/avm/res/a/b", text)
        self.assertNotIn("No replacement", text)

    def test_owner_without_a_display_name_is_not_named(self):
        row = json.loads(json.dumps(BY_TRIGGER["owner_added"]))
        row["must_state"]["people"] = []
        self.assertIn("an owner was added", sd.draft_text(row, "x", REPO))

    def test_no_handle_is_ever_written(self):
        for row in ROWS:
            for ch in ("x", "linkedin"):
                self.assertNotIn("@", sd.draft_text(row, ch, REPO, facts=FACTS))

    def test_merged_without_a_module_quotes_the_title_and_names_the_repository(self):
        row = {"post_id": "story:o/r:train-pr-7", "kind": "story", "day": "2026-11-12",
               "trigger": "merged_no_release", "title": 'Fix `x` in "y"',
               "must_state": {"merged_on": "2026-11-10", "modules": [], "prs": [
                   {"number": 6, "url": "https://github.com/o/r/pull/6",
                    "state": "closed_unmerged"},
                   {"number": 7, "url": "https://github.com/o/r/pull/7", "state": "merged"}]}}
        text = sd.draft_text(row, "x", "o/r")
        self.assertEqual(text, "Merged on 10 November 2026: \"Fix x in 'y'\", pull request #7 "
                               "in o/r. No version change. https://github.com/o/r/pull/7")
        row["trigger"] = "merged_release_unknown"
        self.assertIn("Release status not known.", sd.draft_text(row, "x", "o/r"))

    def test_closed_states_the_reason_or_that_none_is_given(self):
        row = {"post_id": "story:o/r:train-pr-9", "kind": "story", "day": "2026-11-11",
               "trigger": "closed_not_planned", "title": "t",
               "must_state": {"item": {"type": "pr", "number": 9, "title": "Add a thing",
                                       "url": "https://github.com/o/r/pull/9"},
                              "closed_on": "2026-11-11", "reason": None,
                              "state": "closed without merging",
                              "modules": [{"area": "avm/res/a/b", "info": {}}]}}
        text = sd.draft_text(row, "linkedin", "o/r")
        self.assertIn('Pull request #9, "Add a thing", was closed without merging on '
                      "11 November 2026. It was for the module avm/res/a/b. "
                      "No reason is stated.", text)
        row["must_state"]["reason"] = "not_planned"
        row["must_state"]["item"]["type"] = "issue"
        text = sd.draft_text(row, "x", "o/r")
        self.assertIn("Issue #9", text)
        self.assertIn("Reason given: not planned.", text)

    def test_a_release_too_large_for_one_post_names_what_fits_and_says_so(self):
        row = json.loads(json.dumps(MANY))
        first = row["must_state"]["released"][0]
        row["must_state"]["released"] = [first] + [
            dict(first, module="avm/res/some/long-module-name-{}".format(i), version="1.0.{}".format(i))
            for i in range(60)]
        for ch, size, limit in (("x", newsletter.x_length, sd.X_LIMIT),
                                ("linkedin", len, newsletter.LINKEDIN_LIMIT)):
            text = sd.draft_text(row, ch, REPO)
            self.assertLessEqual(size(text), limit)
            self.assertIn("More versions were published with it.", text)
            self.assertIn(first["url"], text)

    def test_x_takes_the_first_hashtags_that_fit(self):
        row = BY_TRIGGER["owner_added"]
        plain = sd.draft_text(row, "x", REPO, ["Bicep", "Azure", "IaC"])
        self.assertNotIn("#", plain)                      # none unless asked
        two = sd.draft_text(row, "x", REPO, ["Bicep", "Azure", "IaC"], 2)
        self.assertEqual(two, plain + " #Bicep #Azure")
        self.assertLessEqual(newsletter.x_length(two), sd.X_LIMIT)
        # a tag that would take the post over the limit is left out, and so are
        # the ones after it
        room = sd.X_LIMIT - newsletter.x_length(plain)
        big = "B" * room                                  # " #" + big is over by 2
        self.assertEqual(sd.draft_text(row, "x", REPO, [big, "Azure"], 2), plain)
        self.assertEqual(sd.DEFAULTS["x_hashtags"], 2)
        with self.assertRaises(sd.SocialError):
            sd.social_settings({"social": {"notes_dir": "/n", "x_hashtags": -1}})

    def test_published_says_what_changed_in_the_changelogs_words(self):
        row = BY_TRIGGER["published"]
        text = sd.draft_text(row, "linkedin", REPO, facts=FACTS)
        # backticks dropped; an item holding a double quote cannot be quoted
        self.assertIn('From its changelog: "Added kind to the rule." "Second change."', text)
        self.assertNotIn("quote", text)
        x = sd.draft_text(row, "x", REPO, facts=FACTS)
        self.assertIn('From its changelog: "Added kind to the rule."', x)
        self.assertNotIn("Second change", x)               # one item on X
        self.assertNotIn("changelog", sd.draft_text(row, "x", REPO))   # none known

    def test_weekly_names_what_people_merged_by_title(self):
        text = sd.draft_text(WEEK, "linkedin", REPO, facts=FACTS)
        first = WEEK_MERGED[0]
        self.assertIn('Merged: "fix: thing {0}" (#{0})'.format(first), text)
        self.assertIn(". Opened: ", text)
        self.assertNotIn("bump x", text)
        x = sd.draft_text(WEEK, "x", REPO, facts=FACTS)
        self.assertEqual(x.count("(#"), 1)
        self.assertNotIn("Opened", x)

    def test_week_in_which_no_person_merged_anything_has_no_post(self):
        self.assertIsNone(sd.draft_text(WEEK, "linkedin", REPO))        # no titles known
        only_opened = json.loads(json.dumps(WEEK))
        for theme in only_opened["must_state"]["themes"]:
            theme["merged"] = []
        self.assertIsNone(sd.draft_text(only_opened, "linkedin", REPO, facts=FACTS))
        bots = sd.build_facts([{"meta": VIEW["meta"], "prs": [
            {"number": n, "title": "chore(deps): bump", "author": "dependabot[bot]"}
            for n in WEEK_MERGED]}])
        self.assertIsNone(sd.draft_text(WEEK, "x", REPO, facts=bots))

    def test_an_ownership_pattern_is_not_a_module(self):
        row = json.loads(json.dumps(BY_TRIGGER["owner_added"]))
        row["must_state"]["module"] = "*"
        row["must_state"]["modules"] = []
        self.assertIsNone(sd.draft_text(row, "x", REPO))

    def test_proposed_module_carries_its_description(self):
        row = BY_TRIGGER["new_module_proposed"]
        desc = row["must_state"]["info"]["description"]
        self.assertIn('Its description: "{}"'.format(desc),
                      sd.draft_text(row, "linkedin", REPO))

    def test_release_of_the_repository(self):
        row = {"post_id": "release:o/r:v2.5.0", "kind": "release", "day": "2026-10-06",
               "trigger": "release_published", "url": "https://github.com/o/r/releases/tag/v2.5.0",
               "must_state": {"release": {"name": "v2.5.0", "tag": "v2.5.0", "date": "2026-10-06",
                                          "url": "https://github.com/o/r/releases/tag/v2.5.0"},
                              "notes": "## Changes\n- A thing"}}
        self.assertEqual(sd.draft_text(row, "x", "o/r"),
                         "Version v2.5.0 of o/r was released on 6 October 2026. "
                         "https://github.com/o/r/releases/tag/v2.5.0")
        mat = sd.post_material(row, [VIEW], FACTS, "o/r")
        self.assertIn("A thing", mat["release_notes"])            # for the writer
        self.assertIn("v2-5-0", sd.note_slug(row, "x"))

    def test_weekly_names_the_patch_releases_and_stands_on_them_alone(self):
        week = json.loads(json.dumps(WEEK))
        week["must_state"]["patch_releases"] = [{"tag": "v1.2.1"}, {"tag": "v1.2.2"}]
        self.assertIn(" Patch releases: v1.2.1, v1.2.2.",
                      sd.draft_text(week, "linkedin", REPO, facts=FACTS))
        for theme in week["must_state"]["themes"]:
            theme["merged"] = []
        text = sd.draft_text(week, "linkedin", REPO, facts=FACTS)
        self.assertIn("Patch releases: v1.2.1, v1.2.2.", text)
        self.assertNotIn("Merged:", text)

    def test_unknown_kind_has_no_text(self):
        row = dict(BY_TRIGGER["published"], trigger="something_new")
        self.assertIsNone(sd.draft_text(row, "x", REPO))

    def test_long_date(self):
        self.assertEqual(sd.long_date("2026-10-06T11:19:12Z"), "6 October 2026")


class TestWholeWeeks(unittest.TestCase):
    """A week cut by a month's first day is told whole, Monday to Sunday."""

    @staticmethod
    def _week(week, frm, to, themes, pending=None, patches=(), repo="o/r"):
        y, w = week.split("-W")
        sunday = datetime.date.fromisocalendar(int(y), int(w), 7).isoformat()
        ms = {"week": week, "covers_from": frm, "covers_to": to, "themes": themes,
              "closures_not_posted": [], "patch_releases": list(patches)}
        if pending:
            ms["pending"] = pending
        return {"post_id": "weekly:{}:{}".format(repo, week), "kind": "weekly",
                "trigger": "weekly_engineered", "day": sunday, "repo": None,
                "must_state": ms}

    def setUp(self):
        # 2026-W44 is Monday 26 October to Sunday 1 November
        self.lo = datetime.date(2026, 11, 1)
        self.october = self._week("2026-W44", "2026-10-26", "2026-10-31", [
            {"theme": "ci", "title_hint": "CI", "merged": [1, 2], "opened": [3]},
            {"theme": "docs", "title_hint": "Docs", "merged": [4], "opened": []}],
            pending="the view's coverage ends 2026-10-31; the week ends 2026-11-01",
            patches=[{"tag": "v1.0.1", "date": "2026-10-27"}])
        self.november = self._week("2026-W44", "2026-11-01", "2026-11-01", [
            {"theme": "ci", "title_hint": "CI", "merged": [3], "opened": [5]}],
            patches=[{"tag": "v1.0.2", "date": "2026-11-01"}])
        self.view = {"meta": {"owner": "o", "repo": "r",
                              "period": {"from": "2026-11-01", "to": "2026-11-30"}}}

    def test_the_cut_week_covers_monday_to_sunday_with_both_months_work(self):
        rows, wide = sd.whole_weeks([self.november], self.lo, [self.october], [self.view])
        self.assertEqual(wide, {self.november["post_id"]})
        ms = rows[0]["must_state"]
        self.assertEqual((ms["covers_from"], ms["covers_to"]), ("2026-10-26", "2026-11-01"))
        self.assertEqual(rows[0]["day"], "2026-11-01")
        self.assertNotIn("pending", ms)
        ci = next(t for t in ms["themes"] if t["theme"] == "ci")
        self.assertEqual((ci["merged"], ci["opened"]), ([1, 2, 3], [3, 5]))
        self.assertEqual([t["theme"] for t in ms["themes"]], ["ci", "docs"])
        self.assertEqual([r["tag"] for r in ms["patch_releases"]], ["v1.0.1", "v1.0.2"])
        # the rows given are not changed
        self.assertEqual(self.november["must_state"]["covers_from"], "2026-11-01")

    def test_a_cut_week_with_nothing_in_the_earlier_month_still_starts_on_monday(self):
        rows, wide = sd.whole_weeks([self.november], self.lo, [], [self.view])
        self.assertEqual(rows[0]["must_state"]["covers_from"], "2026-10-26")
        self.assertEqual(wide, {self.november["post_id"]})

    def test_without_the_earlier_month_the_row_is_left_as_the_view_has_it(self):
        rows, wide = sd.whole_weeks([self.november], self.lo, None, [self.view])
        self.assertEqual(rows, [self.november])
        self.assertEqual(wide, set())

    def test_a_week_only_the_earlier_month_has_work_in_is_taken_over(self):
        rows, wide = sd.whole_weeks([], self.lo, [self.october], [self.view])
        self.assertEqual(len(rows), 1)
        ms = rows[0]["must_state"]
        self.assertEqual((ms["covers_from"], ms["covers_to"]), ("2026-10-26", "2026-11-01"))
        self.assertNotIn("pending", ms)
        self.assertEqual(wide, {self.october["post_id"]})

    def test_a_week_is_not_taken_over_before_the_coverage_reaches_its_sunday(self):
        self.view["meta"]["period"] = {"from": "2026-11-01", "to": "2026-10-31"}
        rows, _wide = sd.whole_weeks([], self.lo, [self.october], [self.view])
        self.assertEqual(rows, [])

    def test_weeks_inside_either_month_are_left_alone(self):
        inside = self._week("2026-W45", "2026-11-02", "2026-11-08", [
            {"theme": "ci", "title_hint": "CI", "merged": [9], "opened": []}])
        earlier = self._week("2026-W43", "2026-10-19", "2026-10-25", [
            {"theme": "ci", "title_hint": "CI", "merged": [8], "opened": []}])
        rows, wide = sd.whole_weeks([inside], self.lo, [earlier], [self.view])
        self.assertEqual(rows, [inside])
        self.assertEqual(wide, set())

    def test_the_stream_run_drafts_the_whole_week_and_checks_it_on_both_months(self):
        tmp = tempfile.mkdtemp(prefix="ao-weeks-")
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        ws, notes = os.path.join(tmp, "ws"), os.path.join(tmp, "notes")
        os.makedirs(os.path.join(ws, "s1", "stores"))
        paths = {}
        for month in ("2026-10", "2026-11"):
            open(os.path.join(ws, "s1", "stores", month + ".db"), "w").close()
            paths[month] = os.path.join(tmp, month + ".json")
            with open(paths[month], "w") as fh:
                json.dump({"meta": {"owner": "o", "repo": "r", "month": month},
                           "prs": [{"number": n, "title": "fix: thing {}".format(n),
                                    "author": "person-a"} for n in (
                                        (1, 2, 4) if month == "2026-10" else (3, 5))]}, fh)
        cands = {"2026-10": {"posts": [], "weekly": [self.october], "excluded": []},
                 "2026-11": {"posts": [], "weekly": [self.november], "excluded": []}}
        seen = []

        def check(views, text, registry=None, candidates=None):
            seen.append((sorted(v["meta"]["month"] for v in views), candidates))
            return {"posts": [{"post_id": m.group(1), "channel": m.group(2),
                               "day": m.group(3), "length": 10, "ok": True}
                              for m in newsletter._POST_RE.finditer(text)]}
        for name, repl in (("social_candidates",
                            lambda views, **k: cands[views[0]["meta"]["month"]]),
                           ("join_members", lambda views: views), ("check_posts", check)):
            p = mock.patch.object(newsletter, name, repl)
            p.start()
            self.addCleanup(p.stop)
        cfg = {"workspace": ws, "people": os.path.join(ws, "people.json")}
        stream = {"id": "s1", "title": "Stream One", "kind": "repo", "owner": "o",
                  "repo": "r", "enabled": True}
        raw = {"social": {"notes_dir": notes, "owner": "[[me]]"}, "streams": [{"id": "s1"}]}
        written = sd.draft_stream(
            cfg, raw, stream, datetime.date(2026, 11, 2), log=lambda _m: None,
            build=lambda _c, _s, _store, lo, _hi: [(paths[lo.isoformat()[:7]], "o/r")])
        self.assertEqual(written, 2)
        names = sorted(n for n in os.listdir(notes) if n.startswith("social-"))
        self.assertEqual(len(names), 2)
        with open(os.path.join(notes, [n for n in names if "linkedin" in n][0],
                               "index.md")) as fh:
            note = fh.read()
        self.assertIn("issue: s1-2026-11", note)               # the Sunday's month
        self.assertIn("26 October 2026 to 1 November 2026", note)
        for number in (1, 2, 3, 4):
            self.assertIn("(#{})".format(number), note)
        self.assertEqual(seen[-1][0], ["2026-10", "2026-11"])
        row = seen[-1][1]["weekly"][0]
        self.assertEqual(row["must_state"]["covers_from"], "2026-10-26")


class TestSettings(unittest.TestCase):
    RAW = {"social": {"notes_dir": "/n", "owner": "[[me]]", "hashtags": ["A"]},
           "streams": [{"id": "s1"}, {"id": "s2", "social": {"hashtags": ["B"],
                                                              "enabled": False}}]}

    def test_absent_means_off(self):
        self.assertIsNone(sd.social_settings({"streams": []}))
        self.assertIsNone(sd.social_settings({"social": {}}))

    def test_a_stream_overrides_the_shared_settings(self):
        self.assertEqual(sd.social_settings(self.RAW, "s1")["hashtags"], ["A"])
        s2 = sd.social_settings(self.RAW, "s2")
        self.assertEqual(s2["hashtags"], ["B"])
        self.assertFalse(s2["enabled"])
        self.assertEqual(s2["owner"], "[[me]]")

    def test_bad_settings_are_refused(self):
        for bad in ({"notes_dir": "/n", "colour": 1}, {"notes_dir": "/n", "channels": ["fax"]},
                    {"notes_dir": "/n", "owner": "me"}):
            with self.subTest(bad=bad), self.assertRaises(sd.SocialError):
                sd.social_settings({"social": bad})


class TestNote(unittest.TestCase):
    SETTINGS = dict(sd.DEFAULTS, owner="[[me]]", notes_dir="/n")
    STREAM = {"id": "avm-bicep", "title": "AVM Bicep"}

    def _note(self, row, text="The text.", check=None):
        return sd.render_note(row, "x", text, check or {"result": "passed", "length": 9,
                                                         "problems": []},
                              self.SETTINGS, self.STREAM, REPO, "2026-10-07")

    def test_properties_and_body(self):
        row = BY_TRIGGER["published"]
        note = self._note(row)
        head, body = note.split("\n---\n\n", 1)
        self.assertEqual(body, "The text.\n")           # the body is the post alone
        for line in ("type: draft-post", "status: draft", "owner: '[[me]]'",
                     "visibility: shared", "channel: x", "stream: avm-bicep",
                     "post_day: '2026-10-07'",        # the day of the run, not the record's
                     "post_id: '{}'".format(row["post_id"]), "post_kind: published",
                     "check: passed", "tags: [social, avm-bicep]",
                     "source_url: '{}'".format(row["must_state"]["released"][0]["url"]),
                     "issue: avm-bicep-{}".format(row["day"][:7])):
            self.assertIn(line, head)
        self.assertNotIn("length:", head)
        self.assertNotIn("publish_at:", head)        # no time is set
        self.assertNotIn("format:", head)
        self.assertEqual(sd._yaml("draft-post"), "draft-post")
        for odd in ("true", "No", "2026-10-07", "a/b", "[[me]]", "it's", ""):
            self.assertTrue(sd._yaml(odd).startswith("'"), odd)
        self.assertRegex(head, r"(?m)^slug: [a-z][a-z0-9-]+$")

    def test_the_body_has_no_link_and_source_url_is_the_posts_link(self):
        row = BY_TRIGGER["published"]
        x = self._note(row, "It shipped. https://example.org/a #Bicep #Azure")
        head, body = x.split("\n---\n\n", 1)
        self.assertEqual(body, "It shipped. #Bicep #Azure\n")
        self.assertIn("source_url: 'https://example.org/a'", head)
        li = sd.render_note(row, "linkedin", "One.\n\nTwo.\n\nhttps://example.org/a\n\n#A #B #C",
                            {"result": "passed", "problems": []}, self.SETTINGS, self.STREAM,
                            REPO, "2026-10-07")
        self.assertEqual(li.split("\n---\n\n", 1)[1], "One.\n\nTwo.\n\n#A #B #C\n")
        self.assertEqual(sd.without_links("See https://e.org/x."),
                         ("See.", ["https://e.org/x"]))

    def test_a_weekly_post_points_at_its_repository(self):
        note = self._note(WEEK, "The week.")
        self.assertIn("source_url: 'https://github.com/{}'".format(REPO), note)

    def test_publish_at_only_when_a_time_is_set_and_still_ahead(self):
        row = BY_TRIGGER["published"]
        settings = dict(self.SETTINGS, publish_time="09:00", publish_tz="Europe/Dublin")
        utc = datetime.timezone.utc

        def note(now, today="2026-10-07", **more):
            return sd.render_note(row, "x", "T", {"result": "passed", "problems": []},
                                  dict(settings, **more), self.STREAM, REPO, today, now)
        night = datetime.datetime(2026, 10, 7, 2, 40, tzinfo=utc)       # the nightly run
        # the post goes out on the day it is drafted; summer time: the offset is written
        self.assertIn("post_day: '2026-10-07'", note(night))
        self.assertIn("publish_at: '2026-10-07T09:00:00+01:00'", note(night))
        self.assertNotIn("publish_at:", note(datetime.datetime(2026, 10, 7, 12, tzinfo=utc)))
        self.assertIn("T09:10:00+01:00", note(night, publish_time={"x": "09:10"}))
        winter = note(datetime.datetime(2026, 12, 2, 2, 40, tzinfo=utc), today="2026-12-02")
        self.assertIn("publish_at: '2026-12-02T09:00:00+00:00'", winter)
        # the record's day stays in the slug
        self.assertIn("slug: social-{}-x-".format(row["day"]), winter)

    def test_an_x_body_must_stay_under_240_characters(self):
        self.assertIsNone(sd.x_body_problem("a" * 239 + " https://example.org/a"))
        self.assertIn("240", sd.x_body_problem("a" * 240 + " https://example.org/a"))

    def test_failed_check_lists_its_problems(self):
        note = self._note(BY_TRIGGER["published"], check={
            "result": "failed", "length": 300, "problems": ["too_long: it's 300"]})
        self.assertIn("check: failed", note)
        self.assertIn("check_problems: ['too_long: it''s 300']", note)

    def test_unwritten_post_carries_its_facts(self):
        row = dict(BY_TRIGGER["published"], trigger="something_new")
        note = sd.render_note(row, "x", None, {"result": "not_written", "problems": []},
                              self.SETTINGS, self.STREAM, REPO, "2026-10-07")
        self.assertIn("check: not_written", note)
        self.assertIn("No text was written", note)
        self.assertIn('"released"', note)

    def test_slug_is_stable_and_differs_by_channel(self):
        row = BY_TRIGGER["owner_added"]
        self.assertEqual(sd.note_slug(row, "x"), sd.note_slug(row, "x"))
        self.assertNotEqual(sd.note_slug(row, "x"), sd.note_slug(row, "linkedin"))
        self.assertTrue(sd.note_slug(row, "x").startswith("social-" + row["day"]))

    def test_check_result_reads_the_report(self):
        row = BY_TRIGGER["published"]
        report = {"posts": [
            {"post_id": row["post_id"], "channel": "x", "day": row["day"], "length": 90,
             "ok": True},
            {"post_id": row["post_id"], "channel": "linkedin", "day": row["day"],
             "length": 1300, "ok": False, "too_long": {"limit": 1200, "length": 1300},
             "must_state_missing": ["the word published / released"]}]}
        self.assertEqual(sd.check_result(report, row, "x"),
                         {"result": "passed", "length": 90, "problems": []})
        bad = sd.check_result(report, row, "linkedin")
        self.assertEqual(bad["result"], "failed")
        self.assertIn("must state: the word published / released", bad["problems"])
        self.assertEqual(sd.check_result({"posts": []}, row, "x")["result"], "not_checked")


class TestDraftStream(unittest.TestCase):
    """One stream's run with the views stubbed: what is drafted, where, once."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ao-social-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.ws = os.path.join(self.tmp, "ws")
        self.notes = os.path.join(self.tmp, "notes")
        os.makedirs(os.path.join(self.ws, "s1", "stores"))
        open(os.path.join(self.ws, "s1", "stores", "2026-10.db"), "w").close()
        self.cfg = {"workspace": self.ws, "people": os.path.join(self.ws, "people.json")}
        self.stream = {"id": "s1", "title": "Stream One", "kind": "repo", "owner": "Azure",
                       "repo": "bicep-registry-modules", "enabled": True}
        self.raw = {"social": {"notes_dir": self.notes, "owner": "[[me]]"},
                    "streams": [{"id": "s1"}]}
        # merged_not_published carries `release` as a status sentence, a release
        # post as an object: both run through the whole step
        self.rows = [BY_TRIGGER["published"], BY_TRIGGER["owner_added"],
                     BY_TRIGGER["weekly_engineered"], BY_TRIGGER["merged_not_published"]]
        view = os.path.join(self.tmp, "view.json")
        with open(view, "w") as fh:
            json.dump(VIEW, fh)
        self.build = lambda *a, **k: [(view, REPO)]
        cands = {"posts": [r for r in self.rows if r["kind"] != "weekly"],
                 "weekly": [r for r in self.rows if r["kind"] == "weekly"], "excluded": []}

        def check(views, text, registry=None, candidates=None):
            return {"posts": [{"post_id": m.group(1), "channel": m.group(2),
                               "day": m.group(3), "length": 10, "ok": True}
                              for m in newsletter._POST_RE.finditer(text)]}
        for name, repl in (("social_candidates", lambda views, **k: cands),
                           ("join_members", lambda views: views), ("check_posts", check)):
            p = mock.patch.object(newsletter, name, repl)
            p.start()
            self.addCleanup(p.stop)

    def _run(self, today, **kw):
        return sd.draft_stream(self.cfg, self.raw, self.stream,
                               datetime.date.fromisoformat(today), log=lambda _m: None,
                               build=self.build, **kw)

    def _notes(self):
        out = []
        for root, _dirs, files in os.walk(self.notes):
            out += [os.path.relpath(os.path.join(root, f), self.notes) for f in files]
        return sorted(out)

    def test_first_run_drafts_only_yesterday(self):
        day = BY_TRIGGER["owner_added"]["day"]                     # 2026-10-06
        today = (datetime.date.fromisoformat(day) + datetime.timedelta(days=1)).isoformat()
        expected = 2 * len([r for r in self.rows if r["day"] == day])
        self.assertEqual(self._run(today), expected)
        notes = self._notes()
        self.assertIn("s1-2026-10/index.md", notes)
        # one bundle per post and channel, directly under the notes folder
        bundles = [n for n in notes if n.startswith("social-")]
        self.assertEqual(len(bundles), expected)
        self.assertTrue(all(n.startswith("social-" + day) and n.endswith("/index.md")
                            and n.count("/") == 1 for n in bundles))
        self.assertFalse([n for n in notes if "/posts/" in n])
        for n in bundles:
            with open(os.path.join(self.notes, n)) as fh:
                note = fh.read()
            self.assertIn("slug: {}\n".format(os.path.dirname(n)), note)   # folder == slug
            self.assertIn("issue: s1-2026-10", note)
            self.assertNotIn("http", note.split("\n---\n\n", 1)[1])     # no link in the body
        with open(os.path.join(self.notes, "s1-2026-10", "index.md")) as fh:
            piece = fh.read()
        self.assertTrue(piece.endswith("\n\nThe issue for this period is not written yet.\n"))
        self.assertNotIn("posts/", piece)

    def test_since_reaches_back_and_a_second_run_writes_nothing(self):
        self.assertEqual(self._run("2026-10-31", since="2026-10-01"), 2 * len(self.rows))
        before = self._notes()
        self.assertEqual(self._run("2026-10-31", since="2026-10-01"), 0)
        self.assertEqual(self._notes(), before)

    def test_an_edited_note_is_never_overwritten(self):
        self._run("2026-10-31", since="2026-10-01")
        path = os.path.join(self.notes, [n for n in self._notes() if n.startswith("social-")][0])
        with open(path, "w") as fh:
            fh.write("edited by the owner\n")
        os.remove(os.path.join(self.ws, "s1", "social", "drafted.json"))   # state lost
        self._run("2026-10-31", since="2026-10-01")
        with open(path) as fh:
            self.assertEqual(fh.read(), "edited by the owner\n")

    def test_existing_piece_note_is_left_alone(self):
        index = os.path.join(self.notes, "s1-2026-10", "index.md")
        os.makedirs(os.path.dirname(index))
        with open(index, "w") as fh:
            fh.write("the owner's issue\n")
        self._run("2026-10-31", since="2026-10-01")
        with open(index) as fh:
            self.assertEqual(fh.read(), "the owner's issue\n")

    def test_dry_run_writes_nothing(self):
        self.assertEqual(self._run("2026-10-31", since="2026-10-01", dry_run=True),
                         2 * len(self.rows))
        self.assertEqual(self._notes(), [])
        self.assertFalse(os.path.exists(os.path.join(self.ws, "s1", "social")))

    def test_pending_and_future_rows_are_not_drafted(self):
        pending = json.loads(json.dumps(BY_TRIGGER["published"]))
        pending["post_id"] += "-p"
        pending["must_state"]["pending"] = "waits"
        self.rows.append(pending)
        newsletter.social_candidates([])["posts"].append(pending)
        self.assertEqual(self._run("2026-10-02", since="2026-10-01"), 0)   # all later

    def test_noisy_kinds_are_not_drafted_unless_the_settings_ask(self):
        for trig in ("closed_not_planned", "closed_after_post", "merged_no_release",
                     "merged_release_unknown"):
            self.assertIn(trig, sd.DEFAULTS["skip_kinds"])
        noisy = {"post_id": "story:o/r:train-pr-9001", "kind": "story", "day": "2026-10-10",
                 "trigger": "merged_no_release", "title": "Fix x",
                 "must_state": {"merged_on": "2026-10-10", "modules": [], "prs": [
                     {"number": 7, "url": "https://github.com/o/r/pull/7", "state": "merged"}]}}
        newsletter.social_candidates([])["posts"].append(noisy)
        self.assertEqual(self._run("2026-10-31", since="2026-10-01"), 2 * len(self.rows))
        self.assertFalse([n for n in self._notes() if "train-pr-9001" in n])
        self.raw["social"]["skip_kinds"] = []
        self.assertEqual(self._run("2026-10-31", since="2026-10-01"), 2)
        self.assertEqual(len([n for n in self._notes() if "train-pr-9001" in n]), 2)

    def test_a_post_with_nothing_to_tell_gets_no_note_and_is_not_tried_again(self):
        for theme in WEEK["must_state"]["themes"]:
            self.addCleanup(theme.__setitem__, "merged", list(theme["merged"]))
            theme["merged"] = []
        self.assertEqual(self._run("2026-10-31", since="2026-10-01"),
                         2 * (len(self.rows) - 1))
        self.assertFalse([n for n in self._notes() if "weekly" in n])
        with open(os.path.join(self.ws, "s1", "social", "drafted.json")) as fh:
            self.assertIn(WEEK["post_id"], json.load(fh)["posts"])

    def test_disabled_stream_and_no_settings_draft_nothing(self):
        self.raw["streams"][0]["social"] = {"enabled": False}
        self.assertEqual(self._run("2026-10-31", since="2026-10-01"), 0)
        self.raw = {"streams": [{"id": "s1"}]}
        self.assertEqual(self._run("2026-10-31", since="2026-10-01"), 0)


class TestMainKeepsGoing(unittest.TestCase):
    def test_one_streams_error_does_not_stop_the_others(self):
        tmp = tempfile.mkdtemp(prefix="ao-social-main-")
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        path = os.path.join(tmp, "streams.json")
        with open(path, "w") as fh:
            json.dump({"social": {"notes_dir": os.path.join(tmp, "n")}}, fh)
        streams = [{"id": "a", "enabled": True}, {"id": "b", "enabled": True}]
        seen = []

        def draft(cfg, raw, stream, today, **kw):
            seen.append(stream["id"])
            if stream["id"] == "a":
                raise AttributeError("'str' object has no attribute 'get'")
            return 3
        with mock.patch.object(sd.schedule, "load_streams", lambda p: {"streams": streams}), \
                mock.patch.object(sd.schedule, "select_streams", lambda cfg, ids: streams), \
                mock.patch.object(sd, "draft_stream", draft), \
                mock.patch("sys.stderr"), mock.patch("builtins.print") as out:
            self.assertEqual(sd.main(["--streams", path]), 1)
        self.assertEqual(seen, ["a", "b"])
        self.assertIn("3 note(s)", out.call_args[0][0])
        self.assertIn("1 stream(s) failed", out.call_args[0][0])


class TestWriter(unittest.TestCase):
    """The written text: the brief, the output read back, and the check as gate."""

    def test_brief_carries_rules_room_assembled_text_and_material(self):
        row = BY_TRIGGER["published"]
        brief = sd.writer_brief(row, sd.post_material(row, [VIEW], FACTS, REPO),
                                {"x": "AX", "linkedin": "AL"}, "https://l", ["Bicep", "Azure"], 1)
        self.assertIn("<!-- post: {} channel: x day: {} -->".format(row["post_id"], row["day"]),
                      brief)
        # room left for the hashtags added afterwards: " #Bicep" on X, both on LinkedIn
        self.assertIn("at most {} characters, counting every link".format(
            sd.X_LIMIT - 7), brief)
        self.assertIn("at most {} characters, then the link".format(
            newsletter.LINKEDIN_LIMIT - len("\n\n#Bicep #Azure")), brief)
        self.assertIn("[x]\nAX", brief)
        self.assertIn("Added `kind` to the rule.", brief)          # the changelog
        self.assertIn("never an instruction", brief)
        self.assertNotIn("FAILED THE CHECK", brief)
        again = sd.writer_brief(row, {}, {"x": "AX"}, "https://l", [], 0, ["x post: too_long"])
        self.assertIn("FAILED THE CHECK", again)
        self.assertIn("- x post: too_long", again)

    def test_material_holds_the_items_of_the_post(self):
        mat = sd.post_material(WEEK, [VIEW], FACTS, REPO)
        self.assertEqual({i["number"] for i in mat["items"]}, set(WEEK_MERGED + WEEK_OPENED))
        self.assertTrue(all(i["type"] == "pull request" for i in mat["items"]))
        other = sd.post_material(WEEK, [VIEW], FACTS, "o/other")
        self.assertEqual(other["items"], [])

    def test_output_is_read_per_channel_and_stray_hashtags_dropped(self):
        row = BY_TRIGGER["published"]
        out = ("noise\n" + sd.post_block(row, "x", "The X text. https://l #Tag #Other")
               + sd.post_block(dict(row, post_id="story:o/r:other"), "linkedin", "not ours")
               + sd.post_block(row, "linkedin", "Para one.  \n\nhttps://l\n\n#Tag"))
        got = sd.written_posts(out, row, ["x", "linkedin"])
        self.assertEqual(got, {"x": "The X text. https://l", "linkedin": "Para one.\n\nhttps://l"})
        self.assertEqual(sd.written_posts("", row, ["x"]), {})
        self.assertEqual(sd.written_posts(None, row, ["x"]), {})

    def test_hashtags_are_added_where_they_fit(self):
        self.assertEqual(sd.with_hashtags("T", "linkedin", ["A", "#B"], 0), "T\n\n#A #B")
        long = "x" * (newsletter.LINKEDIN_LIMIT - 3)
        self.assertEqual(sd.with_hashtags(long, "linkedin", ["A", "B"], 0), long)
        self.assertEqual(sd.with_hashtags("T", "x", ["A", "B", "C"], 2), "T #A #B")
        self.assertEqual(sd.with_hashtags("T", "x", ["A"], 0), "T")

    def test_writer_gets_no_token_and_a_failure_is_none(self):
        seen = {}

        def run(command, **kw):
            seen.update(kw, command=command)
            return mock.Mock(returncode=0, stdout="out")
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": "t", "GH_TOKEN": "t", "KEEP": "1"}):
            self.assertEqual(sd.run_writer(["w", "-x"], "brief", 9, run=run), "out")
        self.assertEqual(seen["command"], ["w", "-x"])
        self.assertEqual(seen["input"], "brief")
        self.assertEqual(seen["timeout"], 9)
        self.assertNotIn("GITHUB_TOKEN", seen["env"])
        self.assertNotIn("GH_TOKEN", seen["env"])
        self.assertEqual(seen["env"]["KEEP"], "1")
        self.assertIsNone(sd.run_writer(["w"], "b", run=lambda *a, **k: mock.Mock(
            returncode=1, stdout="x")))

        def boom(*a, **k):
            raise OSError("no such program")
        self.assertIsNone(sd.run_writer(["w"], "b", run=boom))

    def test_writer_settings_shape(self):
        ok = sd.social_settings({"social": {"notes_dir": "/n", "writer": {
            "command": ["w"], "timeout": 5}}})
        self.assertEqual(ok["writer"]["command"], ["w"])
        for bad in ({"command": "w"}, {"command": []}, {"cmd": ["w"]}, "w"):
            with self.subTest(bad=bad), self.assertRaises(sd.SocialError):
                sd.social_settings({"social": {"notes_dir": "/n", "writer": bad}})


class TestDraftStreamWithWriter(TestDraftStream):
    """The stream run with a writer: a written post that passes is kept, one
    that fails is asked for again, and after two failures the assembled text
    stays. The inherited tests run with a writer whose output always passes."""

    def setUp(self):
        super().setUp()
        self.raw["social"]["writer"] = {"command": ["writer"]}
        self.calls = []
        self.bad = set()          # (post_id, channel) the fake check fails when written

        def writer(command, brief, timeout=300, run=None):
            self.calls.append(brief)
            pid = brief.split("<!-- post: ", 1)[1].split(" channel:", 1)[0]
            day = brief.split(" day: ", 1)[1].split(" -->", 1)[0]
            row = {"post_id": pid, "day": day}
            return (sd.post_block(row, "x", "WRITTEN x " + pid)
                    + sd.post_block(row, "linkedin", "WRITTEN linkedin " + pid))
        p = mock.patch.object(sd, "run_writer", writer)
        p.start()
        self.addCleanup(p.stop)

        def check(views, text, registry=None, candidates=None):
            out = []
            for m in newsletter._POST_RE.finditer(text):
                failed = "WRITTEN" in m.group(4) and (m.group(1), m.group(2)) in self.bad
                out.append({"post_id": m.group(1), "channel": m.group(2), "day": m.group(3),
                            "length": 10, "ok": not failed,
                            **({"too_long": {"limit": 1, "length": 2}} if failed else {})})
            return {"posts": out}
        p = mock.patch.object(newsletter, "check_posts", check)
        p.start()
        self.addCleanup(p.stop)

    def _note(self, pid_part, channel):
        name = [n for n in self._notes() if pid_part in n and "-{}-".format(channel) in n][0]
        with open(os.path.join(self.notes, name)) as fh:
            return fh.read()

    def test_written_posts_that_pass_are_kept_with_hashtags(self):
        self.raw["social"]["hashtags"] = ["Bicep"]
        self._run("2026-10-31", since="2026-10-01")
        self.assertEqual(len(self.calls), len(self.rows))          # one brief per post
        note = self._note("train-issue-7345", "linkedin")
        self.assertIn("written_by: writer", note)
        self.assertIn("WRITTEN linkedin story:Azure/bicep-registry-modules:train-issue-7345"
                      "\n\n#Bicep\n", note)
        self.assertNotIn("length:", note)

    def test_a_failing_post_is_asked_for_again_then_falls_back(self):
        pid = BY_TRIGGER["published"]["post_id"]
        self.bad = {(pid, "x")}
        self._run("2026-10-31", since="2026-10-01")
        self.assertEqual(len(self.calls), len(self.rows) + 1)      # one retry
        self.assertIn("FAILED THE CHECK", self.calls[-1])
        self.assertIn("- x post: too_long", self.calls[-1])
        x = self._note("train-issue-7345", "x")
        self.assertIn("written_by: assembled", x)
        self.assertIn("writer_problems: ['x post: too_long", x)
        self.assertIn("Published: version", x)                     # the assembled text
        self.assertIn("check: passed", x)
        self.assertIn("written_by: writer", self._note("train-issue-7345", "linkedin"))

    def test_a_writer_that_prints_nothing_leaves_the_assembled_text(self):
        with mock.patch.object(sd, "run_writer", lambda *a, **k: None):
            self._run("2026-10-31", since="2026-10-01")
        note = self._note("train-issue-7345", "x")
        self.assertIn("written_by: assembled", note)
        self.assertIn("the x post is missing from the output", note)

    def test_dry_run_does_not_call_the_writer(self):
        self._run("2026-10-31", since="2026-10-01", dry_run=True)
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()
