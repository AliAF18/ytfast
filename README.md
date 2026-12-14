# ytfast

[![ci](https://github.com/AliAF18/ytfast/actions/workflows/ci.yml/badge.svg)](https://github.com/AliAF18/ytfast/actions/workflows/ci.yml)

**ytfast is a tiny, zero-dependency command-line launcher for YouTube.** Type a few words, press Enter, and the best match opens in your default browser in about 1.5 seconds — no browser automation, no clicking through a consent wall, no API key.

No API keys. No telemetry. No dependencies outside the Python standard library.

## Why

Asking a browser-automation stack to "search YouTube and play the first result" takes the long way round: launch a browser, dismiss the consent dialog, take a snapshot, find the search box, type, wait, find the result, click. `ytfast` does the same job in a single HTTP request: it reads YouTube's public search results page, picks the result you asked for, and hands the watch URL to your default browser.

## Install

Requires Python 3.9+.

```powershell
pipx install git+https://github.com/AliAF18/ytfast.git
```

Or clone and install it with pip:

```powershell
git clone https://github.com/AliAF18/ytfast.git
cd ytfast
py -m pip install .
```

You can also run the file directly without installing anything:

```powershell
py ytfast.py --help
```

## Quick start

```powershell
# Open the top result for a search
ytfast play the egg kurzgesagt

# 'play' is the default, so this is the same thing
ytfast lofi beats to study to

# Not the first hit? Pick another one (1-based)
ytfast play lofi beats -i 3

# Just show me the URL, don't open a browser
ytfast play "the egg" --no-open

# List the top results instead of opening one
ytfast search lofi beats -n 10
```

Example `search` output:

```text
 1. [3:00] First video title
    Channel One · 1,200,000 views · 2 weeks ago
    https://www.youtube.com/watch?v=xxxxxxxxxxx
 2. [8:12] Second video title
    Channel Two · 30,000,000 views · 9 years ago
    https://www.youtube.com/watch?v=yyyyyyyyyyy
```

## Commands and options

| Command | What it does |
| --- | --- |
| `ytfast play QUERY...` | Open the chosen search result in your default browser (default command) |
| `ytfast search QUERY...` | List search results in the terminal |
| `ytfast QUERY...` | Shorthand for `ytfast play QUERY...` |

| Option | Applies to | Meaning |
| --- | --- | --- |
| `-i N`, `--index N` | `play` | Which result to open, 1-based (default `1`) |
| `-n N` | `search` | How many results to list (default `10`) |
| `--no-open` | `play` | Resolve and print the result, but do not launch the browser |
| `--json` | both | Machine-readable JSON output instead of text |

Exit code `0` on success, `1` on error (no results, network failure, page layout changed, browser could not be launched).

### JSON output

`ytfast search lofi beats --json` prints a list of objects; `ytfast play lofi beats --json` prints the single chosen object:

```json
{
  "id": "xxxxxxxxxxx",
  "title": "First video title",
  "channel": "Channel One",
  "duration": "3:00",
  "views": "1,200,000 views",
  "published": "2 weeks ago",
  "url": "https://www.youtube.com/watch?v=xxxxxxxxxxx"
}
```

Missing fields (for example a live stream without a duration) come back as empty strings, never as `null`.

## How it works

1. `fetch_search_html` requests `https://www.youtube.com/results?search_query=...` once, with a regular desktop browser User-Agent and pre-accepted consent cookies so the EU consent interstitial does not block the request.
2. `extract_initial_data` pulls the embedded `ytInitialData` JSON out of the page, and `parse_results` walks it for `videoRenderer` entries: id, title, channel, duration, views and publish time. Duplicates and entries without a video id are skipped.
3. `play` hands the watch URL to your default browser via Python's `webbrowser` module.

## Limitations

- It reads YouTube's public search results page. If YouTube changes that page's layout, parsing can break until `ytfast` is updated — you will get a clear error instead of a wrong video.
- Search only: `ytfast` does not download, stream, block ads, or log in. Results are whatever YouTube serves at that moment for an `en` locale.
- Respect YouTube's Terms of Service and use it for personal convenience.

## Tests

The test suite runs fully offline — network calls and the browser launch are mocked.

```powershell
python -m unittest discover -s tests -v
```

## License

[MIT](LICENSE)
