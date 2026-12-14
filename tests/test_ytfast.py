from __future__ import annotations

import contextlib
import io
import json
import pathlib
import sys
import unittest
import unittest.mock
import urllib.error

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import ytfast

SAMPLE_DATA = {
    "contents": {
        "twoColumnSearchResultsRenderer": {
            "primaryContents": {
                "sectionListRenderer": {
                    "contents": [
                        {
                            "itemSectionRenderer": {
                                "contents": [
                                    {
                                        "videoRenderer": {
                                            "videoId": "aaaaaaaaaaa",
                                            "title": {
                                                "runs": [
                                                    {"text": "The "},
                                                    {"text": "Egg"},
                                                ]
                                            },
                                            "ownerText": {
                                                "runs": [
                                                    {
                                                        "text": "Kurzgesagt",
                                                        "navigationEndpoint": {},
                                                    }
                                                ]
                                            },
                                            "lengthText": {"simpleText": "8:12"},
                                            "viewCountText": {
                                                "simpleText": "30,000,000 views"
                                            },
                                            "publishedTimeText": {
                                                "simpleText": "9 years ago"
                                            },
                                        }
                                    },
                                    {
                                        "videoRenderer": {
                                            "videoId": "bbbbbbbbbbb",
                                            "title": {"simpleText": "Plain title"},
                                            "longBylineText": {
                                                "runs": [{"text": "Other Channel"}]
                                            },
                                        }
                                    },
                                    {
                                        "videoRenderer": {
                                            "videoId": "aaaaaaaaaaa",
                                            "title": {"simpleText": "Duplicate"},
                                        }
                                    },
                                    {"videoRenderer": {"title": {"simpleText": "No id"}}},
                                    {"adSlotRenderer": {}},
                                ]
                            }
                        },
                        {"continuationItemRenderer": {}},
                    ]
                }
            }
        }
    }
}


def _sample_html(data: dict) -> str:
    return (
        '<html><body><script nonce="n">var ytInitialData = '
        + json.dumps(data)
        + ";</script></body></html>"
    )


def _fake_results() -> list:
    return [
        {
            "id": "vid1",
            "title": "First video",
            "channel": "Chan One",
            "duration": "3:00",
            "views": "1,000 views",
            "published": "1 day ago",
            "url": "https://www.youtube.com/watch?v=vid1",
        },
        {
            "id": "vid2",
            "title": "Second video",
            "channel": "Chan Two",
            "duration": "",
            "views": "",
            "published": "",
            "url": "https://www.youtube.com/watch?v=vid2",
        },
    ]


class _FakeResponse:
    def __init__(self, body: bytes) -> None:
        self._body = body

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> "_FakeResponse":
        return self

    def __exit__(self, *exc) -> bool:
        return False


class _FakeOpener:
    def __init__(self, body: bytes) -> None:
        self.body = body
        self.requests: list = []

    def open(self, req, timeout=None):
        self.requests.append(req)
        return _FakeResponse(self.body)


class ExtractInitialDataTests(unittest.TestCase):
    def test_var_assignment(self):
        self.assertEqual(
            ytfast.extract_initial_data(_sample_html(SAMPLE_DATA)), SAMPLE_DATA
        )

    def test_window_assignment_after_other_scripts(self):
        html = (
            '<script>var x = {"ytInitialData": 1};</script>'
            '<script nonce="abc">window["ytInitialData"] = {"a": 1};</script>'
        )
        self.assertEqual(ytfast.extract_initial_data(html), {"a": 1})

    def test_missing_data_raises(self):
        with self.assertRaises(RuntimeError):
            ytfast.extract_initial_data("<html>consent wall</html>")

    def test_broken_json_raises_runtime_error(self):
        with self.assertRaises(RuntimeError):
            ytfast.extract_initial_data("var ytInitialData = {broken;")


class ParseResultsTests(unittest.TestCase):
    def test_extracts_fields_and_skips_bad_entries(self):
        results = ytfast.parse_results(SAMPLE_DATA)
        self.assertEqual([r["id"] for r in results], ["aaaaaaaaaaa", "bbbbbbbbbbb"])
        self.assertEqual(
            results[0],
            {
                "id": "aaaaaaaaaaa",
                "title": "The Egg",
                "channel": "Kurzgesagt",
                "duration": "8:12",
                "views": "30,000,000 views",
                "published": "9 years ago",
                "url": "https://www.youtube.com/watch?v=aaaaaaaaaaa",
            },
        )

    def test_fallbacks_for_simple_text_and_long_byline(self):
        second = ytfast.parse_results(SAMPLE_DATA)[1]
        self.assertEqual(second["title"], "Plain title")
        self.assertEqual(second["channel"], "Other Channel")
        self.assertEqual(second["duration"], "")
        self.assertEqual(second["views"], "")
        self.assertEqual(second["published"], "")

    def test_empty_data(self):
        self.assertEqual(ytfast.parse_results({}), [])

    def test_text_of_handles_odd_shapes(self):
        self.assertEqual(ytfast._text_of(None), "")
        self.assertEqual(ytfast._text_of({"runs": None}), "")
        self.assertEqual(ytfast._text_of({"runs": [{"text": "a"}, {}]}), "a")


class FetchTests(unittest.TestCase):
    def test_fetch_builds_search_request(self):
        opener = _FakeOpener(b"<html>ok</html>")
        with unittest.mock.patch.object(ytfast, "_build_opener", return_value=opener):
            html = ytfast.fetch_search_html("the egg")
        self.assertEqual(html, "<html>ok</html>")
        self.assertEqual(len(opener.requests), 1)
        req = opener.requests[0]
        self.assertEqual(
            req.full_url,
            "https://www.youtube.com/results?search_query=the+egg&hl=en",
        )
        headers = {k.lower(): v for k, v in req.headers.items()}
        self.assertIn("Mozilla", headers["user-agent"])
        self.assertIn("SOCS=CAI", headers["cookie"])

    def test_youtube_search_pipeline(self):
        html = _sample_html(SAMPLE_DATA)
        with unittest.mock.patch.object(
            ytfast, "fetch_search_html", return_value=html
        ) as fetch:
            results = ytfast.youtube_search("the egg")
        fetch.assert_called_once_with("the egg")
        self.assertEqual([r["id"] for r in results], ["aaaaaaaaaaa", "bbbbbbbbbbb"])


class CliTests(unittest.TestCase):
    def _run(self, argv, results=None, open_result=True, side_effect=None):
        out, err = io.StringIO(), io.StringIO()
        search_kwargs = {
            "return_value": results if results is not None else _fake_results()
        }
        if side_effect is not None:
            search_kwargs = {"side_effect": side_effect}
        with unittest.mock.patch.object(
            ytfast, "youtube_search", **search_kwargs
        ) as search, unittest.mock.patch.object(
            ytfast.webbrowser, "open", return_value=open_result
        ) as open_browser, contextlib.redirect_stdout(
            out
        ), contextlib.redirect_stderr(err):
            code = ytfast.main(argv)
        return code, out.getvalue(), err.getvalue(), search, open_browser

    def test_search_prints_numbered_list(self):
        code, out, _, search, open_browser = self._run(
            ["search", "lofi", "beats", "-n", "1"]
        )
        self.assertEqual(code, 0)
        search.assert_called_once_with("lofi beats")
        open_browser.assert_not_called()
        self.assertIn("1. [3:00] First video", out)
        self.assertIn("Chan One · 1,000 views · 1 day ago", out)
        self.assertIn("https://www.youtube.com/watch?v=vid1", out)
        self.assertNotIn("Second video", out)

    def test_search_json(self):
        code, out, _, _, _ = self._run(["search", "lofi", "--json"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), _fake_results())

    def test_search_without_results_fails(self):
        code, _, err, _, _ = self._run(["search", "lofi"], results=[])
        self.assertEqual(code, 1)
        self.assertIn("No videos found.", err)

    def test_play_no_open_prints_url_only(self):
        code, out, _, search, open_browser = self._run(
            ["play", "the", "egg", "--no-open"]
        )
        self.assertEqual(code, 0)
        search.assert_called_once_with("the egg")
        open_browser.assert_not_called()
        self.assertIn("▶ [3:00] First video", out)
        self.assertIn("https://www.youtube.com/watch?v=vid1", out)

    def test_play_opens_browser_with_top_result(self):
        code, _, _, _, open_browser = self._run(["play", "lofi", "beats"])
        self.assertEqual(code, 0)
        open_browser.assert_called_once_with("https://www.youtube.com/watch?v=vid1")

    def test_play_index_picks_nth_result(self):
        code, out, _, _, open_browser = self._run(["play", "lofi", "-i", "2"])
        self.assertEqual(code, 0)
        open_browser.assert_called_once_with("https://www.youtube.com/watch?v=vid2")
        self.assertIn("Second video", out)

    def test_play_json_output(self):
        code, out, _, _, open_browser = self._run(
            ["play", "lofi", "-i", "2", "--json", "--no-open"]
        )
        self.assertEqual(code, 0)
        open_browser.assert_not_called()
        self.assertEqual(json.loads(out)["id"], "vid2")

    def test_bare_query_defaults_to_play(self):
        code, _, _, search, open_browser = self._run(["the", "egg"])
        self.assertEqual(code, 0)
        search.assert_called_once_with("the egg")
        open_browser.assert_called_once_with("https://www.youtube.com/watch?v=vid1")

    def test_index_out_of_range(self):
        code, _, err, _, open_browser = self._run(["play", "lofi", "-i", "5"])
        self.assertEqual(code, 1)
        self.assertIn("Only 2 results available", err)
        open_browser.assert_not_called()

    def test_index_below_one_is_rejected_before_searching(self):
        code, _, err, search, _ = self._run(["play", "lofi", "-i", "0"])
        self.assertEqual(code, 1)
        self.assertIn("-i/--index must be >= 1", err)
        search.assert_not_called()

    def test_play_without_results_fails(self):
        code, _, err, _, open_browser = self._run(["play", "lofi"], results=[])
        self.assertEqual(code, 1)
        self.assertIn("No videos found.", err)
        open_browser.assert_not_called()

    def test_browser_launch_failure_is_reported(self):
        code, _, err, _, _ = self._run(["play", "lofi"], open_result=False)
        self.assertEqual(code, 1)
        self.assertIn("Could not launch a browser", err)

    def test_network_error_is_reported(self):
        code, _, err, _, _ = self._run(
            ["search", "lofi"], side_effect=urllib.error.URLError("offline")
        )
        self.assertEqual(code, 1)
        self.assertIn("Network error", err)

    def test_runtime_error_is_reported(self):
        code, _, err, _, _ = self._run(
            ["search", "lofi"], side_effect=RuntimeError("layout changed")
        )
        self.assertEqual(code, 1)
        self.assertIn("Error: layout changed", err)

    def test_help_prints_usage(self):
        for argv in ([], ["--help"]):
            code, out, _, search, open_browser = self._run(argv)
            self.assertEqual(code, 0)
            self.assertIn("Usage:", out)
            self.assertIn("ytfast", out)
            search.assert_not_called()
            open_browser.assert_not_called()


if __name__ == "__main__":
    unittest.main()
