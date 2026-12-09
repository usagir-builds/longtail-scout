#!/usr/bin/env python3
"""Run PoolScout once and write the brief to the selected output directory."""

import argparse
import os
from pathlib import Path
import sys

from src.brief import CREDIT, write_brief
from src.data_source import fetch_live, load_snapshot

ROOT = Path(__file__).resolve().parent


def load_env(path):
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return
    for line in lines:
        key, separator, value = line.partition("=")
        key = key.strip()
        if separator and key.isidentifier():
            os.environ.setdefault(key, value.strip())


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="fetch fresh Solana new and trending pool data")
    parser.add_argument("--output-dir", type=Path, default=Path("docs"),
                        help="brief destination (default: docs)")
    args = parser.parse_args(argv)
    try:
        if args.live:
            load_env(ROOT / ".env")
            dataset = fetch_live(os.environ.get("COINGECKO_API_KEY", "").strip())
        else:
            dataset = load_snapshot(ROOT / "data" / "snapshot")
        day = write_brief(dataset, ROOT / args.output_dir)
    except (KeyError, TypeError, ValueError, OSError) as error:
        message = str(error) if isinstance(error, ValueError) else "could not read or write required files"
        print(f"PoolScout: {message}", file=sys.stderr)
        return 1
    print(f"{dataset.mode} · {len(dataset.pools)} pools · {dataset.tier} · "
          f"{args.output_dir / f'brief-{day}.md'} · {args.output_dir / 'index.html'}")
    print(CREDIT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
