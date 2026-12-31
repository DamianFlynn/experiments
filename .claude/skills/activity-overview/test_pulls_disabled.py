"""A member whose pull requests are turned off is gathered, not failed.

GitHub answers 404 on /pulls of a repository with pull requests turned off
(`has_pull_requests` false) while the repository itself reads. gather then
gathers the member without PRs and records the per-window fact `repository`
(pull requests off, archived, last push), which the store keeps, the view
carries and the newsletter outline states in By the numbers. A 404 on the
repository itself, a repository that says its pull requests are on, and any
other failure of the PR listing still fail the member. No network: REST is
stubbed.
"""

import contextlib
import copy
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(__file__))
import extract  # noqa: E402
import gather  # noqa: E402
import graphstore  # noqa: E402
import link  # noqa: E402
import newsletter  # noqa: E402
import validate  # noqa: E402

FROM, TO = "2026-12-01", "2026-12-31"
API = "https://api.github.com/repos/o/r"
REPO = {"default_branch": "main", "has_pull_requests": False, "has_issues": False,
        "archived": False, "disabled": False, "visibility": "public",
        "created_at": "2025-07-07T11:09:07Z", "pushed_at": "2026-12-19T01:09:53Z"}
RELEASE = {"tag_name": "v0.2.0", "name": "v0.2.0", "draft": False,
           "prerelease": False, "published_at": "2026-12-16T10:21:04Z",
           "created_at": "2026-12-16T09:38:21Z", "author": {"login": "bot"},
           "html_url": "https://github.com/o/r/releases/tag/v0.2.0", "body": ""}


def _not_found(url):
    return SystemExit("error: GitHub API 404 for {}\n  message: Not Found".format(url))


class _Api:
    """REST stub: /pulls answers `pulls_error`, the repository answers `repo`
    (None: a 404 on the repository itself)."""

    def __init__(self, repo=REPO, pulls_error=_not_found):
        self.repo, self.pulls_error, self.fetched = repo, pulls_error, []

    def get_page(self, url):
        self.fetched.append(url)
        if url == API:
            if self.repo is None:
                raise _not_found(url)
            return copy.deepcopy(self.repo), None
        if url.startswith(API + "/pulls?"):
            raise self.pulls_error(url)
        if url.startswith(API + "/releases"):
            return [copy.deepcopy(RELEASE)], None
        return [], None

    def get_json(self, url, token, allow_404=False, **_kw):
        self.fetched.append(url)
        if url == API:
            if self.repo is None:
                if allow_404:
                    return None, 404
                raise _not_found(url)
            return copy.deepcopy(self.repo), None
        raise AssertionError("unexpected single GET {}".format(url))


def _acquire(api):
    tmp = tempfile.mkdtemp()
    args = gather.parse_args([
        "--owner", "o", "--repo", "r", "--from", FROM, "--to", TO,
        "--clone-dir", os.path.join(tmp, "clone"),
        "--store", os.path.join(tmp, "s.db"), "--no-clone",
        "--no-workflows", "--no-project-board"])
    err = io.StringIO()
    with mock.patch.object(gather, "_paginated", lambda token: api.get_page), \
            mock.patch.object(gather, "http_get_json", api.get_json), \
            mock.patch.object(gather, "_graphql_client", lambda token: None), \
            contextlib.redirect_stderr(err):
        bundle = gather.acquire(args, {"GITHUB_TOKEN": "dummy"})
    return bundle, err.getvalue()


def _store(bundle):
    conn = graphstore.open_store(":memory:")
    graphstore.init_schema(conn)
    gather.fold_bundle(conn, copy.deepcopy(bundle))
    return conn


def _view(conn):
    return link.enrich(extract.extract(conn, "o", "r", FROM, TO,
                                       warn=lambda _m: None))


class TestPullRequestsTurnedOff(unittest.TestCase):

    def setUp(self):
        self.api = _Api()
        self.bundle, self.err = _acquire(self.api)

    def test_member_is_gathered_without_prs(self):
        self.assertEqual(self.bundle["prs"], [])
        self.assertEqual([r["tag_name"] for r in self.bundle["releases"]], ["v0.2.0"])

    def test_repository_facts_are_recorded(self):
        rp = self.bundle["repository"]
        self.assertIs(rp["pull_requests_enabled"], False)
        self.assertIs(rp["issues_enabled"], False)
        self.assertIs(rp["archived"], False)
        self.assertEqual(rp["pushed_at"], "2026-12-19T01:09:53Z")
        self.assertEqual(rp["created_at"], "2025-07-07T11:09:07Z")
        self.assertIsNone(rp["pull_requests_disabled_since"])
        self.assertRegex(rp["read_at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")

    def test_a_note_says_why(self):
        self.assertIn("note: o/r: pull requests are turned off (has_pull_requests "
                      "false, /pulls answers 404): gathered without PRs; archived "
                      "false, last push 2026-12-19T01:09:53Z", self.err)

    def test_store_keeps_it_and_validates(self):
        conn = _store(self.bundle)
        got = graphstore.get_window_facts(conn, "o", "r", FROM, TO)
        self.assertEqual(got["facts"]["repository"], self.bundle["repository"])
        report = validate.validate(conn, project="o", repo="r")
        bad = [c for c in report.checks if not c["ok"]]
        self.assertEqual(bad, [], json.dumps(bad, indent=1, default=str))

    def test_view_carries_it(self):
        view = _view(_store(self.bundle))
        self.assertEqual(view["repository"], self.bundle["repository"])

    def test_outline_states_it_in_the_numbers(self):
        view = _view(_store(self.bundle))
        out = newsletter.outline([view], cadence="month")
        numbers = [s for s in out["sections"] if s["id"] == "numbers"][0]
        rows = numbers["repositories_without_pull_requests"]
        self.assertEqual([(r["repo"], r["archived"], r["pushed_at"]) for r in rows],
                         [("o/r", False, "2026-12-19T01:09:53Z")])
        self.assertIs(numbers["facts"]["pull_requests_enabled"], False)
        notes = [c for c in numbers["coverage"] if "pull requests are turned off" in c]
        self.assertEqual(len(notes), 1)
        self.assertIn("archived: no; last push 2026-12-19T01:09:53Z", notes[0])
        self.assertIn("when they were turned off is not known", notes[0])


class TestOtherFailuresStillFail(unittest.TestCase):

    def test_404_on_the_repository_itself_fails(self):
        with self.assertRaises(SystemExit) as cm:
            _acquire(_Api(repo=None))
        self.assertIn("404", str(cm.exception))

    def test_repository_saying_pull_requests_are_on_fails(self):
        with self.assertRaises(SystemExit) as cm:
            _acquire(_Api(repo=dict(REPO, has_pull_requests=True)))
        self.assertIn("GitHub API 404 for {}/pulls?".format(API), str(cm.exception))

    def test_repository_without_the_field_fails(self):
        repo = {k: v for k, v in REPO.items() if k != "has_pull_requests"}
        with self.assertRaises(SystemExit):
            _acquire(_Api(repo=repo))

    def test_a_server_error_on_the_listing_fails(self):
        def boom(url):
            return SystemExit("error: GitHub API 502 for {}".format(url))
        with self.assertRaises(SystemExit) as cm:
            _acquire(_Api(pulls_error=boom))
        self.assertIn("502", str(cm.exception))


class TestRepositoryWithPullRequests(unittest.TestCase):

    def test_no_repository_fact_and_no_extra_request(self):
        api = _Api(pulls_error=None)
        api.get_page = lambda url, _g=api.get_page: (
            ([], None) if url.startswith(API + "/pulls?") else _g(url))
        bundle, _err = _acquire(api)
        self.assertNotIn("repository", bundle)
        # only resolve_branches reads the repository (no clone): no extra read
        self.assertEqual(api.fetched.count(API), 1)
        view = _view(_store(bundle))
        self.assertNotIn("repository", view)
        out = newsletter.outline([view], cadence="month")
        numbers = [s for s in out["sections"] if s["id"] == "numbers"][0]
        self.assertNotIn("repositories_without_pull_requests", numbers)
        self.assertNotIn("pull_requests_enabled", numbers["facts"])


class TestValidateShape(unittest.TestCase):

    def test_a_repository_fact_claiming_pulls_on_is_refused(self):
        why = validate._fact_shape_problem(
            "repository", {"pull_requests_enabled": True, "archived": False,
                           "disabled": False})
        self.assertIn("repository is not the fact gather writes", why)

    def test_the_gathered_shape_passes(self):
        bundle, _err = _acquire(_Api())
        self.assertIsNone(validate._fact_shape_problem("repository",
                                                       bundle["repository"]))


if __name__ == "__main__":
    unittest.main()
