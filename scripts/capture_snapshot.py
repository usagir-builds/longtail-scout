"""Capture unmodified keyless API response bodies from both feeds."""

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data_source import PAGE_COUNT, PAGE_PREFIXES, PUBLIC_BASE, collect, page_rows, source_urls


def main():
    bodies = {}
    sources = source_urls(PUBLIC_BASE)
    pages = {}
    feeds = {}
    for feed, url in sources.items():
        pages[feed] = []
        filenames = []
        for page in range(1, PAGE_COUNT + 1):
            if bodies:
                time.sleep(2.5)
            body = subprocess.check_output([
                "curl", "--disable", "--fail", "--silent", "--show-error", "--max-time", "20",
                f"{url}?page={page}",
            ])
            payload = json.loads(body)
            if not isinstance(payload, dict) or set(payload) != {"data"}:
                raise ValueError(f"unexpected top-level fields in {feed} page {page}")
            for row in page_rows(payload):
                if not re.fullmatch(r"solana_[1-9A-HJ-NP-Za-km-z]{32,44}", row["id"]):
                    raise ValueError(f"unexpected Solana pool identifier in {feed} page {page}")
            filename = f"{PAGE_PREFIXES[feed]}-{page}.json"
            bodies[filename] = body
            filenames.append(filename)
            pages[feed].append(payload)
        feeds[feed] = {"source_url": url, "pages": filenames}
    as_of = datetime.now(timezone.utc)
    dataset = collect(pages, as_of, sources, "Snapshot")
    if not dataset.pools:
        raise ValueError("capture returned no pools")
    for feed, entry in feeds.items():
        entry["pool_count"] = sum(row["source_feed"] == feed for row in dataset.pools)
    manifest = {
        "fetched_at_utc": as_of.isoformat(),
        "feeds": feeds,
        "pool_count": len(dataset.pools),
    }
    directory = ROOT / "data" / "snapshot"
    directory.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=directory) as staging_dir:
        staging = Path(staging_dir)
        for name, body in bodies.items():
            (staging / name).write_bytes(body)
        (staging / "manifest.json").write_text(
            json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        for name in (*bodies, "manifest.json"):
            os.replace(staging / name, directory / name)
    print("Snapshot captured. Data by CoinGecko API")


if __name__ == "__main__":
    try:
        main()
    except (subprocess.CalledProcessError, ValueError, OSError) as error:
        print(f"PoolScout: snapshot capture failed: {error}", file=sys.stderr)
        sys.exit(1)
