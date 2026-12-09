"""Facts held before the window, publish dates, and module counts.

Reported on the November 2026 AVM Bicep record (2026-12-09):
- a changelog entry AMENDED in the window (a deprecation note added to the
  last version, `avm/ptn/ai-platform/baseline` 0.8.0, tagged 2026-01-20) was
  written "declared in the changelog, not yet published", because the reader
  compared the window's changelog with the window's tags only. An audit of
  the January to December stores found 11 such versions in 8 months;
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
        for text in ("", "nope", '{"a": 1}', "[1, 2]"):
            self.assertEqual(gather.parse_registry_catalog(text), {})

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

    def test_flag_is_a_stream_gather_flag(self):
        import schedule
        self.assertIn("--registry-dates", schedule.BOOL_FLAGS)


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

    def test_train_release_status(self):
        b = tmc.enriched(amended_window())
        rel = link.train_released(b, {"id": "t105", "prs": [105],
                                      "commits": ["s105"]})
        kv = [r for r in rel if r["module"] == tmc.KV]
        self.assertEqual([(r["version"], r["status"], r["tag"]) for r in kv],
                         [("0.3.0", "published_before_window", f"{tmc.KV}/0.3.0")])
        self.assertEqual(link.released_counts(rel),
                         {"modules": 0, "child_modules": 0, "versions": 0})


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


class TestModuleCounts(unittest.TestCase):

    def test_child_rule(self):
        self.assertFalse(newsletter.is_child_module("avm/res/a/b"))
        self.assertTrue(newsletter.is_child_module("avm/res/a/b/c"))
        self.assertFalse(newsletter.is_child_module("modules/x", {"modules/x"}))
        self.assertTrue(newsletter.is_child_module("modules/x/y", {"modules/x"}))
        self.assertFalse(newsletter.is_child_module(""))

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
        f = newsletter.section_numbers([b])
        facts = f["facts"] if "facts" in f else f
        text = json.dumps(facts)
        self.assertIn("version_tags_top_level", text)
        self.assertIn("child_modules_released", text)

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
