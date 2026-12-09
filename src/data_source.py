"""Load recorded API pages or fetch current Solana pool feeds."""

from dataclasses import dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
import time
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

PUBLIC_BASE = "https://api.geckoterminal.com/api/v2"
PRO_BASE = "https://pro-api.coingecko.com/api/v3/onchain"
FEEDS = {"new": "new_pools", "trending": "trending_pools"}
PAGE_PREFIXES = {"new": "page", "trending": "trending"}
PAGE_COUNT = 3


def source_urls(base):
    return {feed: f"{base}/networks/solana/{endpoint}" for feed, endpoint in FEEDS.items()}


PUBLIC_URL = source_urls(PUBLIC_BASE)["new"]
PRO_URL = source_urls(PRO_BASE)["new"]


@dataclass(frozen=True)
class Dataset:
    as_of: datetime
    sources: dict
    mode: str
    page_count: int
    pools: tuple

    @property
    def tier(self):
        return "CoinGecko Pro" if self.sources["new"] == PRO_URL else "keyless GeckoTerminal"


def utc_timestamp(value):
    if not isinstance(value, str):
        raise ValueError("timestamp must be a string")
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if stamp.utcoffset() is None:
        raise ValueError("timestamp must include a timezone")
    return stamp.astimezone(timezone.utc)


def page_rows(payload):
    rows = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        raise ValueError("expected an API response with a data array")
    for row in rows:
        if not isinstance(row, dict) or not row.get("id") or not isinstance(row["id"], str):
            raise ValueError("pool row is missing its API identifier")
    return rows


def collect(pages, as_of, sources, mode):
    pools = {}
    for feed in FEEDS:
        for page in pages.get(feed, ()):
            for row in page_rows(page):
                pools.setdefault(row["id"], {**row, "source_feed": feed})
    return Dataset(as_of, sources, mode, sum(map(len, pages.values())), tuple(pools.values()))


def load_snapshot(directory: Path):
    try:
        manifest = json.loads((directory / "manifest.json").read_bytes())
    except FileNotFoundError:
        raise ValueError("bundled snapshot is unavailable") from None
    if manifest.get("status") == "capture pending":
        raise ValueError("bundled snapshot capture is pending")

    # The original bundled capture recorded only new_pools.
    if "feeds" in manifest:
        feeds = manifest["feeds"]
        if set(feeds) != set(FEEDS):
            raise ValueError("expected both snapshot feeds")
    else:
        feeds = {"new": {"source_url": manifest["source_url"],
                         "pages": manifest["capture_requests"]["pages"]}}

    sources = {feed: entry["source_url"] for feed, entry in feeds.items()}
    base = PRO_BASE if sources["new"] == PRO_URL else PUBLIC_BASE
    expected_sources = source_urls(base)
    pages = {}
    for feed, entry in feeds.items():
        if sources[feed] != expected_sources[feed]:
            raise ValueError("unexpected snapshot source")
        filenames = entry["pages"]
        prefix = PAGE_PREFIXES[feed]
        if not filenames or filenames != [f"{prefix}-{i}.json" for i in range(1, len(filenames) + 1)]:
            raise ValueError("snapshot pages must be listed in capture order")
        pages[feed] = [json.loads((directory / name).read_bytes()) for name in filenames]
    dataset = collect(pages, utc_timestamp(manifest["fetched_at_utc"]), sources, "Snapshot")
    if len(dataset.pools) != manifest["pool_count"]:
        raise ValueError("snapshot pool count differs from the manifest")
    return dataset


class RejectRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def fetch_live(api_key=""):
    sources = source_urls(PRO_BASE if api_key else PUBLIC_BASE)
    headers = {"Accept": "application/json", "User-Agent": "PoolScout/1.0"}
    if api_key:
        headers["x-cg-pro-api-key"] = api_key
    opener = build_opener(RejectRedirects())
    pages = {}
    for feed, url in sources.items():
        pages[feed] = []
        for page in range(1, PAGE_COUNT + 1):
            if (feed != "new" or page > 1) and not api_key:
                time.sleep(2.5)
            try:
                request = Request(f"{url}?page={page}", headers=headers)
                with opener.open(request, timeout=20) as response:
                    payload = json.load(response)
                page_rows(payload)
            except HTTPError as error:
                raise ValueError(f"live {feed} page {page} returned HTTP {error.code}") from None
            except (URLError, OSError):
                raise ValueError(f"could not connect to live {feed} source on page {page}") from None
            except ValueError:
                raise ValueError(f"invalid response from live {feed} source on page {page}") from None
            pages[feed].append(payload)
    return collect(pages, datetime.now(timezone.utc), sources, "Live")
