"""Facts held before the window, publish dates, and module counts.

Reported on the November 2026 AVM Bicep record (2026-12-09):
- a changelog entry AMENDED in the window (a deprecation note added to the
  last version, `avm/ptn/ai-platform/baseline` 0.8.0, tagged 2026-01-20) was
  written "declared in the changelog, not yet published", because the reader
  compared the window's changelog with the window's tags only. An audit of
  the January to December 2026 stores found 10 such versions, misreported
  11 times in 6 months (virtual-machine 0.22.2 in July and in August);
- the last version of a module before the month was not in the record
  (`avm/res/kubernetes-configuration/extension` 0.3.8, tagged 2025-09-25,
  before the stores' first window);
- every tag date was the tagged commit's (lightweight tags; the repository
  has no GitHub releases): the public registry's catalog has the push time;
- 128 "version tags" counted child modules (64) with top-level ones (64).
"""
import io
import json
import os
import sys
import unittest
import unittest.mock
import urllib.error

sys.path.insert(0, os.path.dirname(__file__))
import extract  # noqa: E402
import gather  # noqa: E402
import link  # noqa: E402
import newsletter  # noqa: E402
import test_module_changes as tmc  # noqa: E402

BASE = "avm/ptn/ai-platform/baseline"
EXT = "avm/res/kubernetes-configuration/extension"


def raw(*rows):
    return "\n".join("\x1f".join(r) for r in rows)


TAGS = raw(
    (f"{BASE}/0.7.1", "commit", "2025-07-29T16:17:17+02:00", "b71", ""),
    (f"{BASE}/0.8.0", "commit", "2026-01-20T15:38:05Z", "b80", ""),
    (f"{EXT}/0.3.7", "commit", "2025-08-20T12:03:17+02:00", "e37", ""),
    (f"{EXT}/0.3.8", "commit", "2025-09-25T08:52:45+02:00", "e38", ""),
    (f"{EXT}/0.4.0", "commit", "2026-11-26T08:00:05Z", "e40", ""),
    (f"{EXT}/child/0.1.0", "commit", "2026-11-26T08:00:05Z", "c10", ""),
    ("avm/res/untouched/thing/0.1.0", "commit", "2026-01-01T00:00:00Z", "u1", ""),
)


class TestBeforeWindow(unittest.TestCase):

    def parse(self, paths=()):
        return gather.parse_version_tags(TAGS, "2026-11-01", "2026-11-30",
                                         interest_paths=paths)

    def test_window_modules_get_their_last_earlier_version(self):
        got = self.parse()
        self.assertEqual([t["tag"] for t in got["items"]],
                         [f"{EXT}/0.4.0", f"{EXT}/child/0.1.0"])
        last = got["before"][EXT]["last"]
        self.assertEqual((last["version"], last["date"], last["date_source"]),
                         ("0.3.8", "2025-09-25T06:52:45Z", "commit"))
        self.assertEqual(got["before"][EXT]["versions"], ["0.3.7", "0.3.8"])
        # a child released for the first time has nothing before
        self.assertNotIn(f"{EXT}/child", got["before"])

    def test_a_module_touched_but_not_released_gets_its_last_version(self):
        got = self.parse([f"{BASE}/DEPRECATED.md", f"{BASE}/CHANGELOG.md"])
        self.assertEqual(got["before"][BASE]["last"]["version"], "0.8.0")
        self.assertEqual(got["before"][BASE]["versions"], ["0.7.1", "0.8.0"])
        # only the modules of interest: not the whole clone
        self.assertNotIn("avm/res/untouched/thing", got["before"])

    def test_last_is_the_highest_earlier_version_not_the_newest_tag(self):
        # storage-account 0.12.1 (a backport) was tagged after 0.13.0
        sa = "avm/res/storage/storage-account"
        got = gather.parse_version_tags(raw(
            (f"{sa}/0.12.0", "commit", "2026-03-01T00:00:00Z", "a", ""),
            (f"{sa}/0.13.0", "commit", "2026-04-01T00:00:00Z", "b", ""),
            (f"{sa}/0.12.1", "commit", "2026-05-01T00:00:00Z", "c", ""),
            (f"{sa}/0.14.0", "commit", "2026-11-03T00:00:00Z", "d", "")),
            "2026-11-01", "2026-11-30")
        self.assertEqual(got["before"][sa]["last"]["version"], "0.13.0")
        self.assertEqual(got["before"][sa]["versions"], ["0.12.0", "0.13.0", "0.12.1"])

    def test_collect_module_notes_keeps_before(self):
        repo = type("R", (), {"read_blob": lambda self, r, p: None,
                              "list_tags": lambda self: TAGS})()
        notes = gather.collect_module_notes(
            [{"commit": "x", "date": "2026-11-26", "change": "add",
              "path": f"{BASE}/DEPRECATED.md"}],
            repo.read_blob, repo.list_tags, "2026-11-01", "2026-11-30")
        self.assertEqual(notes["tags"]["before"][BASE]["last"]["version"], "0.8.0")
        self.assertNotIn("publish_dates", notes["tags"])


class TestRegistryDates(unittest.TestCase):
    CATALOG = json.dumps([
        {"name": "0.3.8", "createdDate": "2025-09-25T07:28:21.0000000+00:00"},
        {"name": "0.4.0", "createdDate": "2026-11-26T08:14:05.0000000+00:00"},
        {"name": "bad", "createdDate": "not a date"}])

    def test_parse_catalog(self):
        self.assertEqual(gather.parse_registry_catalog(self.CATALOG),
                         {"0.3.8": "2025-09-25T07:28:21Z",
                          "0.4.0": "2026-11-26T08:14:05Z"})
        self.assertEqual(gather.parse_registry_catalog("[1, 2]"), {})
        # not a tag list at all: unread, never "no versions"
        for text in ("", "nope", '{"a": 1}', "<html>error</html>"):
            self.assertIsNone(gather.parse_registry_catalog(text), text)

    def test_published_at_beside_the_commit_date(self):
        tags = gather.parse_version_tags(TAGS, "2026-11-01", "2026-11-30")
        tags = {"collected": True, "items": tags["items"], "before": tags["before"]}
        calls = []

        def registry(module):
            calls.append(module)
            if module == EXT:
                return gather.parse_registry_catalog(self.CATALOG)
            raise RuntimeError("HTTP 404")
        gather.add_registry_dates(tags, registry)
        self.assertEqual(calls, [EXT, f"{EXT}/child"])
        ext = next(t for t in tags["items"] if t["module"] == EXT)
        self.assertEqual((ext["date"], ext["date_source"], ext["published_at"]),
                         ("2026-11-26T08:00:05Z", "commit", "2026-11-26T08:14:05Z"))
        self.assertEqual(tags["before"][EXT]["last"]["published_at"],
                         "2025-09-25T07:28:21Z")
        self.assertEqual(ext["registry_created_at"], "2026-11-26T08:14:05Z")
        self.assertEqual(tags["publish_dates"], {
            "source": "registry", "registry": "mcr.microsoft.com", "modules_read": 1,
            "unread": [{"module": f"{EXT}/child", "reason": "HTTP 404"}]})

    def test_production_seam_reads_and_caches(self):
        seen = []

        class Opener:
            def open(self, req, timeout=None):
                seen.append(req.full_url)
                if "missing" in req.full_url:
                    raise urllib.error.HTTPError(req.full_url, 404, "nf", {}, io.BytesIO(b""))
                return io.BytesIO(TestRegistryDates.CATALOG.encode())
        read = gather.bicep_registry_dates(opener=Opener())
        self.assertEqual(read(EXT)["0.4.0"], "2026-11-26T08:14:05Z")
        read(EXT)
        self.assertEqual(seen, ["https://mcr.microsoft.com/api/v1/catalog/bicep/"
                                f"{EXT}/tags?reg=mar"])
        with self.assertRaises(RuntimeError):
            read("avm/res/missing/x")
        with self.assertRaises(RuntimeError):
            read("../etc")
        with self.assertRaises(RuntimeError):
            read("avm/res/../x")

    def test_a_200_that_is_not_a_tag_list_is_unread(self):
        class Opener:
            def open(self, req, timeout=None):
                return io.BytesIO(b"<html>maintenance</html>")
        tags = {"collected": True, "items": [
            {"tag": f"{EXT}/0.4.0", "module": EXT, "version": "0.4.0",
             "date": "2026-11-26T08:00:05Z"}]}
        gather.add_registry_dates(tags, gather.bicep_registry_dates(opener=Opener()))
        self.assertEqual(tags["publish_dates"]["modules_read"], 0)
        self.assertEqual(tags["publish_dates"]["unread"],
                         [{"module": EXT, "reason": "the answer is not a tag list"}])
        self.assertNotIn("not_in_registry", tags["publish_dates"])

    def test_429_stops_every_further_read(self):
        calls = []

        class Opener:
            def open(self, req, timeout=None):
                calls.append(req.full_url)
                raise urllib.error.HTTPError(req.full_url, 429, "slow down", {},
                                             io.BytesIO(b""))
        tags = {"collected": True, "items": [
            {"tag": f"avm/res/m{i}/x/0.1.0", "module": f"avm/res/m{i}/x",
             "version": "0.1.0", "date": "2026-11-02T00:00:00Z"} for i in range(4)]}
        gather.add_registry_dates(tags, gather.bicep_registry_dates(opener=Opener()))
        self.assertEqual(len(calls), 1)
        info = tags["publish_dates"]
        self.assertEqual(info["stopped"], "rate limited (HTTP 429)")
        self.assertEqual(len(info["unread"]), 4)

    def test_timeouts_trip_the_breaker_after_five_in_a_row(self):
        calls = []

        class Opener:
            def open(self, req, timeout=None):
                calls.append(timeout)
                raise urllib.error.URLError("timed out")
        tags = {"collected": True, "items": [
            {"tag": f"avm/res/m{i}/x/0.1.0", "module": f"avm/res/m{i}/x",
             "version": "0.1.0", "date": "2026-11-02T00:00:00Z"} for i in range(9)]}
        gather.add_registry_dates(tags, gather.bicep_registry_dates(opener=Opener()))
        self.assertEqual(len(calls), 5)
        self.assertEqual(set(calls), {gather.REGISTRY_TIMEOUT_SECONDS})
        self.assertEqual(tags["publish_dates"]["stopped"], "5 failures in a row")
        self.assertEqual(len(tags["publish_dates"]["unread"]), 9)

    def test_a_404_is_an_answer_not_a_failure(self):
        # five modules the registry does not hold, then real ones
        calls = []

        class Opener:
            def open(self, req, timeout=None):
                calls.append(req.full_url)
                if "/absent" in req.full_url:
                    raise urllib.error.HTTPError(req.full_url, 404, "nf", {},
                                                 io.BytesIO(b""))
                return io.BytesIO(json.dumps([{"name": "0.1.0", "createdDate":
                                               "2026-11-02T00:10:00Z"}]).encode())
        items = [{"tag": f"avm/res/absent{i}/x/0.1.0", "module": f"avm/res/absent{i}/x",
                  "version": "0.1.0", "date": "2026-11-02T00:00:00Z"} for i in range(6)]
        items += [{"tag": "avm/res/real/x/0.1.0", "module": "avm/res/real/x",
                   "version": "0.1.0", "date": "2026-11-02T00:00:00Z"}]
        tags = {"collected": True, "items": items}
        gather.add_registry_dates(tags, gather.bicep_registry_dates(opener=Opener()))
        self.assertEqual(len(calls), 7)
        self.assertNotIn("stopped", tags["publish_dates"])
        self.assertEqual(tags["items"][-1]["published_at"], "2026-11-02T00:10:00Z")
        self.assertEqual([u["reason"] for u in tags["publish_dates"]["unread"]],
                         ["HTTP 404"] * 6)

    def test_a_success_resets_the_breaker(self):
        n = [0]

        def registry(module):
            n[0] += 1
            if n[0] % 4 == 0:
                return {"0.1.0": "2026-11-02T00:10:00Z"}
            raise RuntimeError("HTTP 500")
        tags = {"collected": True, "items": [
            {"tag": f"avm/res/m{i}/x/0.1.0", "module": f"avm/res/m{i}/x",
             "version": "0.1.0", "date": "2026-11-02T00:00:00Z"} for i in range(12)]}
        gather.add_registry_dates(tags, registry)
        self.assertEqual(n[0], 12)
        self.assertNotIn("stopped", tags["publish_dates"])
        self.assertEqual(tags["publish_dates"]["modules_read"], 3)

    def test_overall_deadline(self):
        t = [0.0]

        def clock():
            return t[0]

        def registry(module):
            t[0] += 100.0          # a stalled registry: 100 s a module
            return {}
        tags = {"collected": True, "items": [
            {"tag": f"avm/res/m{i}/x/0.1.0", "module": f"avm/res/m{i}/x",
             "version": "0.1.0", "date": "2026-11-02T00:00:00Z"} for i in range(10)]}
        gather.add_registry_dates(tags, registry, deadline_seconds=300, clock=clock)
        self.assertEqual(t[0], 300.0)
        self.assertEqual(tags["publish_dates"]["stopped"], "deadline of 300s reached")
        self.assertEqual(tags["publish_dates"]["modules_read"], 3)

    def test_the_cap_never_drops_the_window_own_modules(self):
        read = []

        def registry(module):
            read.append(module)
            return {"0.1.0": "2026-11-02T00:10:00Z"}
        before = {f"avm/res/a{i:03d}/x": {"last": {
            "tag": f"avm/res/a{i:03d}/x/0.0.1", "version": "0.0.1",
            "date": "2026-01-01T00:00:00Z"}, "versions": ["0.0.1"]} for i in range(401)}
        tags = {"collected": True, "before": before, "items": [
            {"tag": "avm/res/zzz/y/0.1.0", "module": "avm/res/zzz/y",
             "version": "0.1.0", "date": "2026-11-02T00:00:00Z"}]}
        gather.add_registry_dates(tags, registry, limit=400)
        self.assertEqual(read[0], "avm/res/zzz/y")
        self.assertEqual(len(read), 400)
        self.assertEqual(tags["items"][0]["published_at"], "2026-11-02T00:10:00Z")
        over = [u for u in tags["publish_dates"]["unread"]
                if u["reason"] == "over the per-window limit"]
        self.assertEqual(len(over), 2)

    def test_a_re_push_is_never_a_publish_date(self):
        # avm/res/key-vault/vault 0.1.0: tagged 2023-10-15, registry 2026-10-19;
        # 0.13.3: committed 2025-08-22 13:05, pushed the next day (within 7 days)
        kv = "avm/res/key-vault/vault"
        tags = {"collected": True, "items": [
            {"tag": f"{kv}/0.13.3", "module": kv, "version": "0.13.3",
             "date": "2025-08-22T13:05:00Z"}],
            "before": {kv: {"last": {"tag": f"{kv}/0.1.0", "version": "0.1.0",
                                     "date": "2023-10-15T10:00:00Z"},
                            "versions": ["0.1.0"]}}}
        gather.add_registry_dates(tags, lambda m: {
            "0.1.0": "2026-10-19T03:00:19Z", "0.13.3": "2025-08-23T11:39:00Z"})
        item, last = tags["items"][0], tags["before"][kv]["last"]
        self.assertEqual(item["published_at"], "2025-08-23T11:39:00Z")
        self.assertNotIn("registry_repushed", item)
        self.assertNotIn("published_at", last)
        self.assertEqual((last["registry_created_at"], last["registry_repushed"]),
                         ("2026-10-19T03:00:19Z", True))
        self.assertEqual(tags["publish_dates"]["repushed"], [f"{kv}/0.1.0"])
        # pushed before the tagging commit (more than an hour): not a publish date
        tags = {"collected": True, "items": [dict(item, date="2025-08-25T00:00:00Z")]}
        for k in ("published_at", "registry_created_at"):
            tags["items"][0].pop(k, None)
        gather.add_registry_dates(tags, lambda m: {"0.13.3": "2025-08-23T11:39:00Z"})
        self.assertTrue(tags["items"][0]["registry_repushed"])

    def test_flag_is_a_stream_gather_flag_of_a_single_repository_only(self):
        import schedule
        base = {"version": 1, "workspace": ".", "streams": [
            {"id": "a", "kind": "repo", "owner": "Azure", "repo": "x",
             "gather_flags": ["--registry-dates"]}]}
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "streams.json")
            with open(path, "w") as fh:
                json.dump(base, fh)
            cfg = schedule.load_streams(path)
            self.assertEqual(cfg["streams"][0]["gather_flags"], ["--registry-dates"])
            base["streams"][0] = {"id": "g", "kind": "manifest", "manifest": "g.json",
                                  "gather_flags": ["--registry-dates"]}
            with open(path, "w") as fh:
                json.dump(base, fh)
            cfg = schedule.load_streams(path)
            self.assertIn("single-repository", cfg["streams"][0]["config_error"])
            self.assertEqual(cfg["streams"][0]["gather_flags"], [])

    def test_gather_refuses_it_with_a_manifest(self):
        with self.assertRaises(SystemExit), \
                unittest.mock.patch("sys.stderr", io.StringIO()):
            gather.parse_args(["--manifest", "m.json", "--store", "s.db",
                               "--registry-dates"])

    def test_the_seam_acquire_passes(self):
        import argparse
        self.assertIsNone(gather.registry_dates_seam(argparse.Namespace()))
        self.assertIsNone(gather.registry_dates_seam(
            argparse.Namespace(registry_dates=False)))
        self.assertTrue(callable(gather.registry_dates_seam(
            argparse.Namespace(registry_dates=True))))
        # a manifest member never reads the registry, whatever the base args say
        base = argparse.Namespace(registry_dates=True, clone_dir=None, owner=None,
                                  repo=None, branches=None)
        ns = gather._member_args(base, {"owner": "Azure", "repo": "r"},
                                 "2026-11-01", "2026-11-30")
        self.assertFalse(ns.registry_dates)
        self.assertIsNone(gather.registry_dates_seam(ns))

    def test_acquire_passes_the_seam_to_collect_module_notes(self):
        src = open(os.path.join(os.path.dirname(gather.__file__), "gather.py")).read()
        call = src[src.index("module_notes = collect_module_notes("):]
        call = call[:call.index(")\n") + 2]
        self.assertIn("registry_dates=registry_dates_seam(args)", call)


def amended_window():
    """The test window, with the key-vault 0.3.0 entry tagged BEFORE the
    window (an amended entry), and the clone's earlier tags."""
    b = tmc.window()
    tags = b["module_notes"]["tags"]
    tags["before"] = {
        tmc.KV: {"last": {"tag": f"{tmc.KV}/0.3.0", "version": "0.3.0",
                          "date": "2026-05-02T10:00:00Z", "date_source": "commit",
                          "commit": "k30", "published_at": "2026-05-02T10:20:00Z"},
                 "versions": ["0.2.0", "0.3.0"]},
        tmc.LAB: {"last": {"tag": f"{tmc.LAB}/0.5.1", "version": "0.5.1",
                           "date": "2026-08-01T10:00:00Z", "date_source": "commit",
                           "commit": "l51"},
                  "versions": ["0.5.0", "0.5.1"]}}
    return b


class TestLinkReadsEarlierTags(unittest.TestCase):

    def test_without_before_the_old_reading_stands(self):
        m = tmc.module(tmc.enriched(), tmc.KV)
        self.assertEqual(m["versions"]["declared_not_published"], ["0.3.0"])
        self.assertNotIn("before_window", m["versions"])

    def test_a_version_tagged_earlier_is_not_declared_not_published(self):
        b = tmc.enriched(amended_window())
        kv = tmc.module(b, tmc.KV)
        self.assertNotIn("declared_not_published", kv["versions"])
        self.assertEqual(kv["versions"]["published_before_window"], ["0.3.0"])
        self.assertEqual(kv["versions"]["before_window"]["version"], "0.3.0")
        lab = tmc.module(b, tmc.LAB)
        self.assertEqual(lab["versions"]["before_window"],
                         {"version": "0.5.1", "tag": f"{tmc.LAB}/0.5.1",
                          "date": "2026-08-01T10:00:00Z", "date_source": "commit"})
        gaps = b["module_changes"]["summary"].get("version_gaps") or []
        self.assertFalse([g for g in gaps if g.get("area") == tmc.KV
                          and g.get("declared_not_published")])

    def test_newsletter_release_rows(self):
        b = tmc.enriched(amended_window())
        kv = tmc.module(b, tmc.KV)
        rows = newsletter.module_release(b, kv)
        self.assertEqual([(r["version"], r["status"]) for r in rows],
                         [("0.3.0", "published_before_window")])
        self.assertEqual((rows[0]["tag"], rows[0]["published_at"]),
                         (f"{tmc.KV}/0.3.0", "2026-05-02"))
        self.assertEqual(newsletter.release_on(b, tmc.KV, "0.3.0", "2026-10-20"),
                         "published")
        row = newsletter._version_row(kv, b)
        self.assertEqual(row["before_window"]["version"], "0.3.0")

    def test_release_on_outside_the_window(self):
        b = tmc.enriched(amended_window())
        # tagged 2026-05-02, the view is October
        self.assertEqual(newsletter.release_on(b, tmc.KV, "0.3.0", "2026-05-02"),
                         "published")
        self.assertEqual(newsletter.release_on(b, tmc.KV, "0.3.0", "2026-09-30"),
                         "published")
        # before the tag existed: not known, never "declared, not published"
        self.assertEqual(newsletter.release_on(b, tmc.KV, "0.3.0", "2026-04-30"),
                         "unknown")
        # an earlier version with no date kept: from the view's start only
        self.assertEqual(newsletter.release_on(b, tmc.KV, "0.2.0", "2026-10-02"),
                         "published")
        self.assertEqual(newsletter.release_on(b, tmc.KV, "0.2.0", "2026-09-02"),
                         "unknown")

    def test_train_release_status(self):
        b = tmc.enriched(amended_window())
        rel = link.train_released(b, {"id": "t105", "prs": [105],
                                      "commits": ["s105"]})
        kv = [r for r in rel if r["module"] == tmc.KV]
        self.assertEqual([(r["version"], r["status"], r["tag"]) for r in kv],
                         [("0.3.0", "published_before_window", f"{tmc.KV}/0.3.0")])
        self.assertEqual(link.released_counts(rel),
                         {"modules": 0, "child_modules": 0, "versions": 0})


class TestClaimsAndSocialPosts(unittest.TestCase):
    """The claim check and the social drafts read published_before_window as
    published: the record may say so, and no "not yet published" post."""

    def test_claim_check(self):
        import test_newsletter as tn
        v = tn.view()
        text_pub = "## Stories\n\n`avm/res/hci/cluster` 0.3.0 was published.\n"
        text_not = "## Stories\n\n`avm/res/hci/cluster` 0.3.0 is not yet published.\n"
        r = newsletter.state_claims([v], text_pub)["release_status_mismatch"]
        self.assertEqual([x["view"] for x in r], ["declared_not_published"])
        v["module_notes"]["tags"]["before"] = {"avm/res/hci/cluster": {
            "last": {"tag": "avm/res/hci/cluster/0.3.0", "version": "0.3.0",
                     "date": "2026-06-01T00:00:00Z"}, "versions": ["0.3.0"]}}
        self.assertEqual(newsletter.state_claims([v], text_pub)
                         ["release_status_mismatch"], [])
        r = newsletter.state_claims([v], text_not)["release_status_mismatch"]
        self.assertEqual([x["view"] for x in r], ["published"])

    def test_social_post_of_a_version_published_earlier(self):
        import test_newsletter as tn
        v = tn.TestSocialPosts.v(None)
        story = next(r for r in v["stories"]["all"] if r["id"] == "train-issue-5")
        story["released"][0]["status"] = "published_before_window"
        c = newsletter.social_candidates([v])
        by = {p["story"]: p for p in c["posts"] if p["kind"] == "story"}
        # no "merged, not yet published" post: it posts on its merge day
        self.assertEqual((by["train-issue-5"]["day"], by["train-issue-5"]["trigger"]),
                         ("2026-10-05", "merged_no_release"))


class TestMergedViewKeepsBefore(unittest.TestCase):
    """A view that is not one gathered window (a week, a roll-up) keeps the
    earliest window's `before`, plus the gathered tags dated before it."""

    def test_merge(self):
        import graphstore
        conn = graphstore.open_store()
        graphstore.init_schema(conn)
        carried = {"collected": True, "changelogs": [], "versions": [], "tags": {
            "collected": True, "source": "clone", "items": [
                {"tag": f"{EXT}/0.3.9", "module": EXT, "version": "0.3.9",
                 "date": "2026-10-28T00:00:00Z", "date_source": "commit",
                 "commit": "e39", "first": False}],
            "before": {EXT: {"last": {"tag": f"{EXT}/0.3.8", "version": "0.3.8",
                                      "date": "2025-09-25T06:52:45Z",
                                      "date_source": "commit", "commit": "e38"},
                             "versions": ["0.3.8"]}},
            "publish_dates": {"source": "registry", "registry": "mcr.microsoft.com",
                              "modules_read": 1}}}
        month = {"collected": True, "changelogs": [], "versions": [], "tags": {
            "collected": True, "source": "clone", "items": [
                {"tag": f"{EXT}/0.4.0", "module": EXT, "version": "0.4.0",
                 "date": "2026-11-26T08:00:05Z", "date_source": "commit",
                 "commit": "e40", "first": False}],
            "before": {EXT: {"last": {"tag": f"{EXT}/0.3.9", "version": "0.3.9",
                                      "date": "2026-10-28T00:00:00Z",
                                      "date_source": "commit", "commit": "e39"},
                             "versions": ["0.3.8", "0.3.9"]}}}}
        for frm, to, value in (("2026-10-26", "2026-10-31", carried),
                               ("2026-11-01", "2026-11-30", month)):
            graphstore.set_window_facts(conn, "Azure", "r", frm, to,
                                        {"module_notes": value})
        keys = {("2026-10-26", "2026-10-31"), ("2026-11-01", "2026-11-30")}
        got = extract._merged_module_notes(conn, "Azure", "r", keys, keys,
                                           "2026-11-01", "2026-11-30")
        b = got["tags"]["before"][EXT]
        self.assertEqual(b["last"]["version"], "0.3.9")
        self.assertEqual(b["versions"], ["0.3.8", "0.3.9"])
        self.assertEqual([t["version"] for t in got["tags"]["items"]], ["0.4.0"])
        self.assertEqual(got["tags"]["publish_dates"]["modules_read"], 1)

    def test_a_later_window_never_reports_a_tag_inside_the_view(self):
        import graphstore
        conn = graphstore.open_store()
        graphstore.init_schema(conn)
        x = "avm/res/x/y"
        october = {"collected": True, "changelogs": [], "versions": [], "tags": {
            "collected": True, "source": "clone", "items": [
                {"tag": f"{x}/0.1.0", "module": x, "version": "0.1.0",
                 "date": "2026-10-10T00:00:00Z", "date_source": "commit",
                 "commit": "x1", "first": True}]}}
        november = {"collected": True, "changelogs": [], "versions": [], "tags": {
            "collected": True, "source": "clone", "items": [],
            "before": {x: {"last": {"tag": f"{x}/0.1.0", "version": "0.1.0",
                                    "date": "2026-10-10T00:00:00Z",
                                    "date_source": "commit", "commit": "x1"},
                           "versions": ["0.1.0"]}}}}
        keys = {("2026-10-01", "2026-10-31"), ("2026-11-01", "2026-11-30")}
        for (frm, to), value in zip(sorted(keys), (october, november)):
            graphstore.set_window_facts(conn, "Azure", "r", frm, to,
                                        {"module_notes": value})
        got = extract._merged_module_notes(conn, "Azure", "r", keys, keys,
                                           "2026-10-01", "2026-11-30")
        self.assertEqual([t["version"] for t in got["tags"]["items"]], ["0.1.0"])
        self.assertNotIn(x, got["tags"].get("before") or {})
        # the November-only view still sees October's tag as before
        got = extract._merged_module_notes(conn, "Azure", "r", keys, keys,
                                           "2026-11-01", "2026-11-30")
        self.assertEqual(got["tags"]["before"][x]["last"]["version"], "0.1.0")


class TestModuleCounts(unittest.TestCase):

    def test_child_rule(self):
        self.assertFalse(newsletter.is_child_module("avm/res/a/b"))
        self.assertTrue(newsletter.is_child_module("avm/res/a/b/c"))
        self.assertFalse(newsletter.is_child_module("modules/x", {"modules/x"}))
        self.assertTrue(newsletter.is_child_module("modules/x/y", {"modules/x"}))
        self.assertFalse(newsletter.is_child_module(""))
        self.assertTrue(newsletter.is_child_module("avm/ptn/a/b/c/d"))
        self.assertFalse(newsletter.is_child_module("avm/ptn/a/b"))

    def test_a_plain_parent_directory_makes_no_child(self):
        # a non-AVM repository: `modules` is a directory, not a module
        items = [{"module": "modules/storage", "version": "1.0.0"},
                 {"module": "modules/network", "version": "1.1.0"}]
        view = {"module_notes": {"tags": {"collected": True, "items": items}},
                "module_changes": {"modules": [{"area": "modules"},
                                               {"area": "modules/storage"}]}}
        got = newsletter.version_tag_counts(view)
        self.assertEqual((got["modules_released_top_level"],
                          got["child_modules_released"]), (2, 0))
        # a tagged parent (before the window) does make its nested module a child
        view["module_notes"]["tags"]["before"] = {"modules": {"versions": ["0.1.0"]}}
        got = newsletter.version_tag_counts(view)
        self.assertEqual(got["child_modules_released"], 2)

    def test_counts_split(self):
        items = [{"module": EXT, "version": "0.4.0"},
                 {"module": f"{EXT}/child", "version": "0.1.0"},
                 {"module": f"{EXT}/child", "version": "0.1.1"},
                 {"module": BASE, "version": "0.9.0"}]
        view = {"module_notes": {"tags": {"collected": True, "items": items}}}
        self.assertEqual(newsletter.version_tag_counts(view), {
            "version_tags_top_level": 2, "version_tags_child": 2,
            "modules_released": 3, "modules_released_top_level": 2,
            "child_modules_released": 1})

    def test_numbers_section_carries_them(self):
        b = tmc.enriched()
        b["module_notes"]["tags"]["items"].append(
            {"tag": f"{tmc.HUB}/event-hub-endpoint/0.1.0",
             "module": f"{tmc.HUB}/event-hub-endpoint", "version": "0.1.0",
             "date": "2026-10-21T00:00:00Z", "date_source": "commit"})
        f = newsletter.section_numbers([b])
        facts = f["facts"]
        if isinstance(facts, list):
            facts = facts[0]
        facts = facts.get("facts", facts)
        self.assertEqual({k: facts[k] for k in (
            "versions_published", "version_tags_top_level", "version_tags_child",
            "modules_released", "modules_released_top_level",
            "child_modules_released")},
            {"versions_published": 3, "version_tags_top_level": 2,
             "version_tags_child": 1, "modules_released": 3,
             "modules_released_top_level": 2, "child_modules_released": 1})

    def test_released_counts(self):
        rel = [{"module": EXT, "version": "0.4.0", "status": "published"},
               {"module": f"{EXT}/c", "version": "0.1.0", "status": "published",
                "child_of": EXT},
               {"module": f"{EXT}/d", "version": "0.2.0",
                "status": "declared_not_published", "child_of": EXT}]
        self.assertEqual(link.released_counts(rel),
                         {"modules": 1, "child_modules": 1, "versions": 2})


if __name__ == "__main__":
    unittest.main()
