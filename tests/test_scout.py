from datetime import timedelta
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from run_scout import load_env
from scripts import capture_snapshot
from src.brief import render, write_brief
from src.data_source import (PRO_BASE, PUBLIC_BASE, PUBLIC_URL, collect, fetch_live,
                             load_snapshot, source_urls)
from src.rules import evaluate, number

ROOT = Path(__file__).resolve().parents[1]
AS_OF = "2026-12-09T12:00:00Z"


def pool(address="1" * 32, **overrides):
    attributes = {
        "address": address,
        "pool_created_at": "2026-12-09T11:00:00Z",
        "reserve_in_usd": "5000",
        "volume_usd": {"h24": "125000"},
        "transactions": {"h24": {"buys": 10, "sells": 10, "buyers": 17, "sellers": 3, "unique_traders": 10}},
    }
    attributes.update(overrides)
    return {"id": f"solana_{address}", "attributes": attributes}


def stage_snapshot(directory):
    directory.mkdir(parents=True)
    page = {"data": [pool(), pool("2" * 32, reserve_in_usd="4999")]}
    (directory / "page-1.json").write_text(json.dumps(page), encoding="utf-8")
    (directory / "manifest.json").write_text(json.dumps({
        "fetched_at_utc": AS_OF,
        "pool_count": 2,
        "source_url": PUBLIC_URL,
        "capture_requests": {"pages": ["page-1.json"]},
    }), encoding="utf-8")


class ScoutTests(unittest.TestCase):
    def setUp(self):
        workspace = TemporaryDirectory(dir=ROOT)
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name)
        self.snapshot = self.root / "data" / "snapshot"
        stage_snapshot(self.snapshot)
        self.dataset = load_snapshot(self.snapshot)

    def test_boundary_pool_passes(self):
        verdict = evaluate(pool(), self.dataset.as_of)
        self.assertTrue(verdict.watchlist)
        self.assertIn("Volume USD 125000", verdict.checks[2].evidence)

    def test_failures_record_metrics_and_missing_data(self):
        row = pool(reserve_in_usd="20", pool_created_at=None, transactions={"h24": {
            "buys": 7, "sells": 1, "buyers": 6, "sellers": 1,
        }})
        verdict = evaluate(row, self.dataset.as_of)
        self.assertFalse(verdict.watchlist)
        self.assertEqual([check.passed for check in verdict.checks], [False] * 6)
        self.assertIn("Reserve USD 20", verdict.checks[0].evidence)
        self.assertIn("missing/invalid", verdict.checks[1].evidence)
        self.assertIn("Buys 7 · sells 1", verdict.checks[3].evidence)

    def test_snapshot_load(self):
        self.assertEqual(self.dataset.mode, "Snapshot")
        self.assertEqual(self.dataset.sources["new"], PUBLIC_URL)
        self.assertEqual(self.dataset.as_of.isoformat(), "2026-12-09T12:00:00+00:00")
        self.assertEqual(len(self.dataset.pools), 2)

    def test_briefs_are_byte_identical(self):
        first, second = self.root / "first", self.root / "second"
        for output in (first, second):
            write_brief(self.dataset, output)
        expected = {"index.html", "brief-2026-12-09.md", "brief-2026-12-09.html"}
        self.assertEqual({path.name for path in first.iterdir()}, expected)
        for name in expected:
            self.assertEqual((first / name).read_bytes(), (second / name).read_bytes())
        self.assertIn("Data by CoinGecko API", (first / "index.html").read_text())
        self.assertIn("Reserve USD 4999", (first / "brief-2026-12-09.md").read_text())

    def test_cli_snapshot_smoke(self):
        for name in ("__init__.py", "brief.py", "data_source.py", "rules.py"):
            (self.root / "src").mkdir(exist_ok=True)
            shutil.copyfile(ROOT / "src" / name, self.root / "src" / name)
        shutil.copyfile(ROOT / "run_scout.py", self.root / "run_scout.py")
        result = subprocess.run([sys.executable, "run_scout.py"], cwd=self.root,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Snapshot · 2 pools", result.stdout)
        self.assertIn("keyless GeckoTerminal", result.stdout)
        self.assertTrue((self.root / "docs" / "index.html").is_file())
        result = subprocess.run(
            [sys.executable, "run_scout.py", "--output-dir", "out"], cwd=self.root,
            capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("out/index.html", result.stdout)
        self.assertTrue((self.root / "out" / "index.html").is_file())

    @patch("src.data_source.time.sleep")
    @patch("src.data_source.build_opener")
    def test_live_pages_and_auth(self, build_opener, sleep):
        for key, base in (("", PUBLIC_BASE), ("fixture", PRO_BASE)):
            with self.subTest(source=base):
                opener = build_opener.return_value
                opener.open.reset_mock()
                opener.open.return_value.__enter__.return_value.read.return_value = json.dumps(
                    {"data": [pool()]}
                )
                dataset = fetch_live(key)
                self.assertEqual(dataset.page_count, 6)
                self.assertEqual(len(dataset.pools), 1)
                requests = [call.args[0] for call in opener.open.call_args_list]
                self.assertEqual([request.full_url for request in requests],
                                 [f"{url}?page={i}" for url in source_urls(base).values()
                                  for i in range(1, 4)])
                self.assertTrue(all(req.get_header("X-cg-pro-api-key") == (key or None)
                                    for req in requests))
        self.assertEqual(sleep.call_count, 5)


    def test_bundled_snapshot_matches_published_brief(self):
        dataset = load_snapshot(ROOT / "data" / "snapshot")
        markdown, html = render(dataset)
        day = dataset.as_of.date().isoformat()
        for filename, content in ((f"brief-{day}.md", markdown),
                                  (f"brief-{day}.html", html), ("index.html", html)):
            with self.subTest(filename=filename):
                self.assertEqual((ROOT / "docs" / filename).read_bytes(), content.encode("utf-8"))

    def test_first_occurrence_across_pages_and_feeds(self):
        pages = {
            "trending": [{"data": [pool(reserve_in_usd="7000"), pool("2" * 32)]}],
            "new": [{"data": [pool()]}, {"data": [pool(reserve_in_usd="6000")]}],
        }
        feeds = {}
        for feed, feed_pages in pages.items():
            prefix = "page" if feed == "new" else feed
            filenames = []
            for i, payload in enumerate(feed_pages, 1):
                filename = f"{prefix}-{i}.json"
                (self.snapshot / filename).write_text(json.dumps(payload), encoding="utf-8")
                filenames.append(filename)
            feeds[feed] = {"source_url": source_urls(PUBLIC_BASE)[feed], "pages": filenames}
        (self.snapshot / "manifest.json").write_text(json.dumps({
            "fetched_at_utc": AS_OF, "pool_count": 2, "feeds": feeds,
        }), encoding="utf-8")
        dataset = load_snapshot(self.snapshot)
        self.assertEqual(len(dataset.pools), 2)
        first, second = dataset.pools
        self.assertEqual(first["attributes"]["reserve_in_usd"], "5000")
        self.assertEqual(first["source_feed"], "new")
        self.assertEqual(second["source_feed"], "trending")

    def test_invalid_numbers(self):
        for value in (True, False, float("nan"), float("inf"), "NaN", "Infinity", -1, "-0.01"):
            with self.subTest(value=value):
                self.assertIsNone(number(value))

    def test_rule_threshold_failures(self):
        cases = (
            ("Turnover", {"reserve_in_usd": "0"}, "ratio unavailable"),
            ("Turnover", {"volume_usd": {"h24": "125001"}}, "reserve USD 5000"),
            ("Participant balance", {"buyers": 0, "sellers": 0}, "smaller share unavailable"),
            ("Participant balance", {"buyers": 18, "sellers": 2}, "smaller share 10.00%"),
            ("Trades", {"buys": 10.5}, "Buys missing/invalid"),
            ("Unique traders", {"unique_traders": 9}, "Unique traders 9"),
            ("Unique traders", {"unique_traders": True}, "Unique traders missing/invalid"),
        )
        for name, overrides, evidence in cases:
            with self.subTest(name=name, overrides=overrides):
                row = pool()
                attrs = row["attributes"]
                if name == "Turnover":
                    attrs.update(overrides)
                else:
                    attrs["transactions"]["h24"].update(overrides)
                verdict = evaluate(row, self.dataset.as_of)
                check = next(check for check in verdict.checks if check.name == name)
                self.assertFalse(check.passed)
                self.assertIn(evidence, check.evidence)

    def test_age_boundaries(self):
        for age, passed in ((timedelta(minutes=5), True), (timedelta(hours=48), True),
                            (timedelta(hours=48, seconds=1), False),
                            (timedelta(seconds=-1), False)):
            with self.subTest(age=age):
                created = (self.dataset.as_of - age).isoformat()
                verdict = evaluate(pool(pool_created_at=created), self.dataset.as_of)
                self.assertEqual(verdict.watchlist, passed)
                self.assertFalse(verdict.pending)

    def test_pending_maturity_in_rendered_groups(self):
        created = "2026-12-09T11:57:08Z"
        pending = pool(pool_created_at=created)
        dropped = pool("2" * 32, pool_created_at=created, reserve_in_usd="4999")
        pending["relationships"] = {"dex": {"data": {"id": "pumpswap"}}}
        pages = {"new": [{"data": [pending, dropped]}]}
        dataset = collect(pages, self.dataset.as_of, self.dataset.sources, "Snapshot")
        markdown, html = render(dataset)
        self.assertIn("0 Watchlist · 1 Pending maturity · 1 Dropped", markdown)
        pending_section, dropped_section = markdown.split("## Pending maturity (1)")[1].split("## Dropped (1)")
        self.assertIn("1" * 32, pending_section)
        self.assertIn("2" * 32, dropped_section)
        self.assertIn("age 172.0s (2m 52s)", pending_section)
        self.assertIn("Feed: new · DEX: pumpswap", pending_section)
        self.assertIn("Feed: new · DEX: pumpswap", html)

    def test_capture_preserves_raw_pages_and_records_both_feeds(self):
        directory = self.root / "capture" / "data" / "snapshot"
        new_body = json.dumps({"data": [pool()]}).encode("utf-8") + b"\n"
        trending_body = json.dumps({"data": [pool(), pool("2" * 32)]}).encode("utf-8")
        with patch.object(capture_snapshot, "ROOT", self.root / "capture"), \
                patch.object(capture_snapshot.time, "sleep"), \
                patch.object(capture_snapshot.subprocess, "check_output",
                             side_effect=[new_body] * 3 + [trending_body] * 3), \
                patch("builtins.print"):
            capture_snapshot.main()

        manifest = json.loads((directory / "manifest.json").read_bytes())
        self.assertEqual(manifest["pool_count"], 2)
        for feed, prefix, body in (("new", "page", new_body),
                                   ("trending", "trending", trending_body)):
            entry = manifest["feeds"][feed]
            self.assertEqual(entry["source_url"], source_urls(PUBLIC_BASE)[feed])
            self.assertEqual(entry["pool_count"], 1)
            self.assertEqual(entry["pages"], [f"{prefix}-{i}.json" for i in range(1, 4)])
            for filename in entry["pages"]:
                self.assertEqual((directory / filename).read_bytes(), body)
        self.assertEqual(len(load_snapshot(directory).pools), 2)

    def test_dotenv_keeps_existing_environment(self):
        fixture = self.root / "env.fixture"
        fixture.write_text("# comment\nEXISTING=from-file\nNEW = a=b\ninvalid line\n", encoding="utf-8")
        with patch.dict(os.environ, {"EXISTING": ""}, clear=True):
            load_env(fixture)
            self.assertEqual(dict(os.environ), {"EXISTING": "", "NEW": "a=b"})


if __name__ == "__main__":
    unittest.main()
