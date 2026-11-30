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
                        self.assertLessEqual(newsletter.x_length(text), newsletter.X_LIMIT)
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
        self.assertLessEqual(newsletter.x_length(text), newsletter.X_LIMIT)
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
        for ch, size, limit in (("x", newsletter.x_length, newsletter.X_LIMIT),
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
        self.assertLessEqual(newsletter.x_length(two), newsletter.X_LIMIT)
        # a tag that would take the post over the limit is left out, and so are
        # the ones after it
        room = newsletter.X_LIMIT - newsletter.x_length(plain)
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

    def test_unknown_kind_has_no_text(self):
        row = dict(BY_TRIGGER["published"], trigger="something_new")
        self.assertIsNone(sd.draft_text(row, "x", REPO))

    def test_long_date(self):
        self.assertEqual(sd.long_date("2026-10-06T11:19:12Z"), "6 October 2026")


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
        for line in ("type: 'draft-post'", "status: 'draft'", "owner: '[[me]]'",
                     "visibility: 'shared'", "channel: 'x'", "stream: 'avm-bicep'",
                     "post_day: '{}'".format(row["day"]),
                     "post_id: '{}'".format(row["post_id"]), "post_kind: 'published'",
                     "check: 'passed'", "tags: ['social', 'avm-bicep']",
                     "source_url: '{}'".format(row["must_state"]["released"][0]["url"])):
            self.assertIn(line, head)
        self.assertRegex(head, r"(?m)^slug: '[a-z][a-z0-9-]+'$")

    def test_failed_check_lists_its_problems(self):
        note = self._note(BY_TRIGGER["published"], check={
            "result": "failed", "length": 300, "problems": ["too_long: it's 300"]})
        self.assertIn("check: 'failed'", note)
        self.assertIn("check_problems: ['too_long: it''s 300']", note)

    def test_unwritten_post_carries_its_facts(self):
        row = dict(BY_TRIGGER["published"], trigger="something_new")
        note = sd.render_note(row, "x", None, {"result": "not_written", "problems": []},
                              self.SETTINGS, self.STREAM, REPO, "2026-10-07")
        self.assertIn("check: 'not_written'", note)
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
        self.rows = [BY_TRIGGER["published"], BY_TRIGGER["owner_added"],
                     BY_TRIGGER["weekly_engineered"]]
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
        self.assertEqual(len([n for n in notes if "/posts/" in n]), expected)
        self.assertTrue(all(os.path.basename(n).startswith("social-" + day) for n in notes
                            if "/posts/" in n))

    def test_since_reaches_back_and_a_second_run_writes_nothing(self):
        self.assertEqual(self._run("2026-10-31", since="2026-10-01"), 2 * len(self.rows))
        before = self._notes()
        self.assertEqual(self._run("2026-10-31", since="2026-10-01"), 0)
        self.assertEqual(self._notes(), before)

    def test_an_edited_note_is_never_overwritten(self):
        self._run("2026-10-31", since="2026-10-01")
        path = os.path.join(self.notes, [n for n in self._notes() if "/posts/" in n][0])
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
        noisy = {"post_id": "story:o/r:train-pr-7", "kind": "story", "day": "2026-10-10",
                 "trigger": "merged_no_release", "title": "Fix x",
                 "must_state": {"merged_on": "2026-10-10", "modules": [], "prs": [
                     {"number": 7, "url": "https://github.com/o/r/pull/7", "state": "merged"}]}}
        newsletter.social_candidates([])["posts"].append(noisy)
        self.assertEqual(self._run("2026-10-31", since="2026-10-01"), 2 * len(self.rows))
        self.assertFalse([n for n in self._notes() if "train-pr-7" in n])
        self.raw["social"]["skip_kinds"] = []
        self.assertEqual(self._run("2026-10-31", since="2026-10-01"), 2)
        self.assertEqual(len([n for n in self._notes() if "train-pr-7" in n]), 2)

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


if __name__ == "__main__":
    unittest.main()
