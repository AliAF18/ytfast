#!/usr/bin/env python3
"""ytfast — search YouTube and open the best match in one shot.

Instead of driving a browser through every click, this fetches the search
results page once, extracts the video list, and hands the chosen URL to your
default browser. Typically < 2 seconds.

Usage:
  python ytfast.py play the egg kurzgesagt     # open the top result
  python ytfast.py play lofi beats -i 3        # open the 3rd result
  python ytfast.py play "the egg" --no-open    # print the URL only
  python ytfast.py search lofi beats -n 10     # list top results
  python ytfast.py "the egg"                   # 'play' is the default

Options:
  -n N        number of results to list          (search, default 10)
  -i N        which result to open, 1-based      (play, default 1)
  --json      machine-readable output
  --no-open   resolve and print, but do not launch the browser

No API key, no third-party packages. Exit code 0 on success, 1 on error.
"""

from __future__ import annotations

import argparse
import http.cookiejar
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import webbrowser

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
# Pre-accepted consent cookie so the EU consent interstitial doesn't block us.
COOKIES = "SOCS=CAI; CONSENT=YES+cb"
TIMEOUT = 15

try:  # keep Unicode titles from crashing on legacy consoles
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


def _build_opener() -> urllib.request.OpenerDirector:
    jar = http.cookiejar.CookieJar()
    return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))


def fetch_search_html(query: str) -> str:
    url = "https://www.youtube.com/results?" + urllib.parse.urlencode(
        {"search_query": query, "hl": "en"}
    )
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept-Language": "en-US,en;q=0.9",
            "Cookie": COOKIES,
        },
    )
    opener = _build_opener()
    with opener.open(req, timeout=TIMEOUT) as resp:
        return resp.read().decode("utf-8", "replace")


_JSON_START = re.compile(
    r'(?:var\s+ytInitialData\s*=|window\["ytInitialData"\]\s*=)\s*'
)


def extract_initial_data(html: str) -> dict:
    m = _JSON_START.search(html)
    if not m:
        raise RuntimeError(
            "Could not find search data in the page "
            "(YouTube layout changed or the request was blocked)."
        )
    try:
        data, _ = json.JSONDecoder().raw_decode(html, m.end())
        return data
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Could not parse search data: {exc}") from exc


def _walk_video_renderers(node, out: list) -> None:
    if isinstance(node, dict):
        if "videoRenderer" in node:
            out.append(node["videoRenderer"])
        else:
            for value in node.values():
                _walk_video_renderers(value, out)
    elif isinstance(node, list):
        for value in node:
            _walk_video_renderers(value, out)


def _text_of(node) -> str:
    """YouTube text nodes are either {'simpleText': ...} or {'runs': [...]}."""
    if not isinstance(node, dict):
        return ""
    if "simpleText" in node:
        return node["simpleText"]
    runs = node.get("runs") or []
    return "".join(run.get("text", "") for run in runs)


def parse_results(data: dict) -> list[dict]:
    raw_videos: list = []
    _walk_video_renderers(data, raw_videos)

    results, seen = [], set()
    for vr in raw_videos:
        vid = vr.get("videoId")
        if not vid or vid in seen:
            continue
        seen.add(vid)
        results.append(
            {
                "id": vid,
                "title": _text_of(vr.get("title")),
                "channel": _text_of(vr.get("ownerText"))
                or _text_of(vr.get("longBylineText")),
                "duration": _text_of(vr.get("lengthText")),
                "views": _text_of(vr.get("viewCountText")),
                "published": _text_of(vr.get("publishedTimeText")),
                "url": f"https://www.youtube.com/watch?v={vid}",
            }
        )
    return results


def youtube_search(query: str) -> list[dict]:
    return parse_results(extract_initial_data(fetch_search_html(query)))


def _meta_line(video: dict) -> str:
    bits = [video["channel"], video["views"], video["published"]]
    return " · ".join(b for b in bits if b)


def _print_list(results: list[dict]) -> None:
    for i, video in enumerate(results, 1):
        dur = f"[{video['duration']}] " if video["duration"] else ""
        print(f"{i:2}. {dur}{video['title']}")
        print(f"    {_meta_line(video)}")
        print(f"    {video['url']}")


def cmd_search(args) -> int:
    results = youtube_search(" ".join(args.words))
    results = results[: max(args.n, 0)]
    if not results:
        print("No videos found.", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
    else:
        _print_list(results)
    return 0


def cmd_play(args) -> int:
    query = " ".join(args.words)
    index = args.index
    if index < 1:
        print("-i/--index must be >= 1", file=sys.stderr)
        return 1
    results = youtube_search(query)
    if not results:
        print("No videos found.", file=sys.stderr)
        return 1
    if index > len(results):
        print(
            f"Only {len(results)} results available, cannot pick #{index}.",
            file=sys.stderr,
        )
        return 1

    video = results[index - 1]
    if args.json:
        print(json.dumps(video, ensure_ascii=False, indent=2))
    else:
        dur = f"[{video['duration']}] " if video["duration"] else ""
        print(f"▶ {dur}{video['title']}")
        print(f"  {_meta_line(video)}")
        print(f"  {video['url']}")

    if args.no_open:
        return 0
    opened = webbrowser.open(video["url"])
    if not opened:
        print("Could not launch a browser; open the URL above manually.",
              file=sys.stderr)
        return 1
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ytfast",
        description="Search YouTube and open the best match, fast.",
        epilog='Example: python ytfast.py play lofi beats -i 2',
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_search = sub.add_parser("search", help="list search results")
    p_search.add_argument("words", nargs="+", metavar="query")
    p_search.add_argument("-n", type=int, default=10, help="number of results")
    p_search.add_argument("--json", action="store_true", help="JSON output")
    p_search.set_defaults(func=cmd_search)

    p_play = sub.add_parser("play", help="open a search result in your browser")
    p_play.add_argument("words", nargs="+", metavar="query")
    p_play.add_argument("-i", "--index", type=int, default=1,
                        help="which result to open (1-based, default 1)")
    p_play.add_argument("--json", action="store_true", help="JSON output")
    p_play.add_argument("--no-open", action="store_true",
                        help="print the URL but do not launch the browser")
    p_play.set_defaults(func=cmd_play)

    return parser


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    # Allow `ytfast <query...>` as shorthand for `ytfast play <query...>`.
    if argv[0] not in ("search", "play"):
        argv.insert(0, "play")

    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (urllib.error.URLError, TimeoutError) as exc:
        print(f"Network error: {exc}", file=sys.stderr)
        return 1
    except RuntimeError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
