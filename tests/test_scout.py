import base64
from dataclasses import replace
from decimal import Decimal
from urllib.error import HTTPError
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
from src.authority import CLASSIC, TOKEN_2022, fetch_authority, parse_authority
from src.deliver import build_post, deliver
from src.brief import POOL_URL, grouped, render, write_brief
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


MINT = "1" * 32


def candidate(**attrs):
    row = pool(**attrs)
    row["relationships"] = {"base_token": {"data": {"id": "solana_" + MINT}}}
    return row


def account(mint=0, freeze=0, owner=CLASSIC, length=82):
    data = bytearray(max(length, 82))
    data[0], data[45], data[46] = mint, 1, freeze
    if owner == TOKEN_2022 and length > 165:
        data[165] = 1
    return {"result": {"value": {"owner": owner, "data": [
        base64.b64encode(data[:length]).decode(), "base64"]}}}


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
        verdict = evaluate(candidate(), self.dataset.as_of, {MINT: account()})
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
        for name in ("__init__.py", "brief.py", "authority.py", "deliver.py", "data_source.py", "rules.py"):
            (self.root / "src").mkdir(exist_ok=True)
            shutil.copyfile(ROOT / "src" / name, self.root / "src" / name)
        shutil.copyfile(ROOT / "run_scout.py", self.root / "run_scout.py")
        result = subprocess.run([sys.executable, "run_scout.py"], cwd=self.root,
                                capture_output=True, text=True, timeout=10, env={})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Snapshot · 2 pools", result.stdout)
        self.assertIn("Delivery: not configured", result.stdout)
        self.assertEqual((self.root / "docs/brief-post.md").read_text(), build_post(self.dataset) + "\n")
        self.assertIn("keyless GeckoTerminal", result.stdout)
        self.assertTrue((self.root / "docs" / "index.html").is_file())
        result = subprocess.run(
            [sys.executable, "run_scout.py", "--output-dir", "out"], cwd=self.root,
            capture_output=True, text=True, timeout=10, env={},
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
                self.assertEqual(dataset.page_count, 9)
                self.assertEqual(len(dataset.pools), 1)
                requests = [call.args[0] for call in opener.open.call_args_list]
                self.assertEqual([request.full_url for request in requests],
                                 [url + ("&" if "?" in url else "?") + f"page={i}" for url in source_urls(base).values()
                                  for i in range(1, 4)])
                self.assertTrue(all(req.get_header("X-cg-pro-api-key") == (key or None)
                                    for req in requests))
        self.assertEqual(sleep.call_count, 8)


    def test_pair_symbol_and_links(self):
        row = candidate(name="TEST / SOL")
        del row["attributes"]["address"]
        dataset = replace(self.dataset, pools=(row,), authority={MINT: account()})
        markdown, html = render(dataset)
        url = POOL_URL + MINT
        self.assertIn(f"### [TEST / SOL]({url})", markdown)
        self.assertIn(f'<a href="{url}">TEST / SOL</a>', html)
        for output in (markdown, html):
            self.assertIn("https://solscan.io/account/" + MINT, output)
        self.assertIn(f"TEST / SOL · {url} · passed all rules", build_post(dataset))

    def test_pending_pool_in_post(self):
        for name in ("TEST / SOL", ""):
            with self.subTest(name=name):
                row = candidate(name=name, pool_created_at="2026-12-09T11:57:08Z")
                dataset = replace(self.dataset, pools=(row,), authority={MINT: account()})
                self.assertIn(f"\n\nPending maturity\n{name or MINT} · {POOL_URL}{MINT} · "
                              "Created 2026-12-09T11:57:08+00:00", build_post(dataset))

    def test_token_link_in_spotlight_and_entry(self):
        row = candidate(address="2" * 32)
        dataset = replace(self.dataset, pools=(row,), authority={MINT: account()})
        markdown, html = render(dataset)
        url = f"https://solscan.io/token/{MINT}"
        for section in markdown.split("## Hard rules"):
            self.assertIn(f"[Token]({url})", section)
        for section in html.split("<summary>Hard rules and coverage limits</summary>"):
            self.assertIn(f'<a href="{url}">Token</a>', section)

    def test_missing_pair_symbol(self):
        markdown, html = render(self.dataset)
        url = POOL_URL + MINT
        self.assertIn(f"### [11111111…1111]({url}) (pair symbol unavailable)", markdown)
        self.assertIn(f'<a href="{url}">11111111…1111</a> (pair symbol unavailable)', html)
        for output in (markdown, html):
            self.assertIn("No pool passed all hard rules in this run.", output)
            self.assertIn("https://solscan.io/account/" + MINT, output)

    def test_bundled_watchlist_spotlight(self):
        directory = ROOT / "data" / "snapshot"
        dataset = load_snapshot(directory)
        survivor, = grouped(dataset)[0][1]
        attrs = next(row["attributes"] for prefix in ("page", "trending", "discovery")
                     for path in sorted(directory.glob(f"{prefix}-*.json"))
                     for row in json.loads(path.read_text())["data"]
                     if row["attributes"]["address"] == survivor.address)
        tx = attrs["transactions"]["h24"]
        buys, sells = tx["buys"], tx["sells"]
        reserve = f"{Decimal(attrs['reserve_in_usd']):,.4f}".rstrip("0").rstrip(".")
        volume = f"{Decimal(attrs['volume_usd']['h24']):,.4f}".rstrip("0").rstrip(".")
        markdown, html = render(dataset)
        for section in (markdown.split("## Watchlist spotlight")[1].split("## Hard rules")[0],
                        html.split("<h2>Watchlist spotlight</h2>")[1].split("</section>")[0]):
            for value in ("UBF / SOL", survivor.address, f"Reserve ${reserve}", f"24h volume ${volume}",
                          f"24h trades {buys + sells:,} ({buys:,} buys, {sells:,} sells)",
                          f"Unique traders {tx['unique_traders']:,}", "Passed all 9 hard rules"):
                self.assertIn(value, section)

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
                verdict = evaluate(candidate(pool_created_at=created), self.dataset.as_of, {MINT: account()})
                self.assertEqual(verdict.watchlist, passed)
                self.assertFalse(verdict.pending)

    def test_pending_maturity_in_rendered_groups(self):
        created = "2026-12-09T11:57:08Z"
        pending = candidate(pool_created_at=created)
        dropped = pool("2" * 32, pool_created_at=created, reserve_in_usd="4999")
        pending["relationships"]["dex"] = {"data": {"id": "pumpswap"}}
        pages = {"new": [{"data": [pending, dropped]}]}
        dataset = collect(pages, self.dataset.as_of, self.dataset.sources, "Snapshot")
        markdown, html = render(replace(dataset, authority={MINT: account(freeze=1)}))
        self.assertIn("0 Watchlist · 1 Pending maturity · 1 Dropped", markdown)
        pending_section, dropped_section = markdown.split("## Pending maturity (1)")[1].split("## Dropped (1)")
        self.assertIn("1" * 32, pending_section)
        self.assertIn("2" * 32, dropped_section)
        self.assertIn("age 172.0s (2m 52s)", pending_section)
        self.assertIn("Feed: new · DEX: pumpswap", pending_section)
        self.assertIn("Feed: new · DEX: pumpswap", html)

    def test_capture_preserves_raw_pages_and_records_three_feeds_and_enrichment(self):
        directory = self.root / "capture" / "data" / "snapshot"
        new_body = json.dumps({"data": [candidate()]}).encode("utf-8") + b"\n"
        trending_body = json.dumps({"data": [pool(), pool("2" * 32)]}).encode("utf-8")
        with patch.object(capture_snapshot, "ROOT", self.root / "capture"), \
                patch.object(capture_snapshot.time, "sleep"), \
                patch.dict(os.environ, {}, clear=True), \
                patch.object(capture_snapshot, "build_opener") as capture_opener, \
                patch("src.data_source.build_opener") as token_opener, \
                patch("src.data_source.fetch_authority") as rpc, patch("builtins.print"):
            discovery_body = json.dumps({"data": [pool(), pool("3" * 32)]}).encode()
            capture_opener.return_value.open.return_value.__enter__.return_value.read.side_effect = (
                [new_body] * 3 + [trending_body] * 3 + [discovery_body] * 3)
            token = {"data": {"attributes": {"decimals": 6, "normalized_total_supply": "123"}}}
            token_opener.return_value.open.return_value.__enter__.return_value.read.return_value = json.dumps(token)
            rpc.return_value.raw = account(freeze=1)
            capture_snapshot.main()

        manifest = json.loads((directory / "manifest.json").read_bytes())
        self.assertEqual(manifest["pool_count"], 3)
        for feed, prefix, body in (("new", "page", new_body),
                                   ("trending", "trending", trending_body),
                                   ("discovery", "discovery", discovery_body)):
            entry = manifest["feeds"][feed]
            self.assertEqual(entry["source_url"], source_urls(PUBLIC_BASE)[feed])
            self.assertEqual(entry["pool_count"], 1)
            self.assertEqual(entry["pages"], [f"{prefix}-{i}.json" for i in range(1, 4)])
            for filename in entry["pages"]:
                self.assertEqual((directory / filename).read_bytes(), body)
        dataset = load_snapshot(directory)
        self.assertEqual(dataset.pools[-1]["source_feed"], "discovery")
        self.assertEqual(dataset.authority[MINT], account(freeze=1))
        self.assertEqual(dataset.token_info[MINT], token)
        self.assertEqual(manifest["enrichment"]["candidate_count"], 3)
        markdown, _ = render(dataset)
        self.assertIn("1 Watchlist", markdown)
        self.assertIn("Token Info (CoinGecko): decimals 6 · total supply 123", markdown)
        self.assertIn("freeze authority live · checked at " + dataset.checked_at, markdown)

    def test_authority_verdicts(self):
        for young in (False, True):
            created = "2026-12-09T11:59:00Z" if young else "2026-12-09T11:00:00Z"
            dataset = replace(self.dataset, pools=(candidate(pool_created_at=created),))
            for raw, reason in ((account(mint=1), "Mint authority live"),
                                (None, "Mint authority could not be verified")):
                dataset = replace(dataset, authority={MINT: raw})
                markdown, html = render(dataset)
                self.assertIn("0 Watchlist · 0 Pending maturity · 1 Dropped", markdown)
                for output in (markdown, html, build_post(dataset)):
                    self.assertIn(reason, output)
            dataset = replace(dataset, authority={MINT: account(freeze=1)})
            group = "1 Pending maturity" if young else "1 Watchlist"
            self.assertIn(group, render(dataset)[0])

    def test_concentrated_candidate_dropped_in_brief_and_post(self):
        for share in ("100.0", "99"):
            with self.subTest(share=share):
                attrs = {"holders": {"distribution_percentage": {"top_10": share}, "count": 323},
                         "gt_score": 40}
                dataset = replace(self.dataset, pools=(candidate(),), authority={MINT: account()},
                                  token_info={MINT: {"data": {"attributes": attrs}}})
                verdict = evaluate(dataset.pools[0], dataset.as_of, dataset.authority, dataset.token_info)
                self.assertFalse(verdict.watchlist)
                self.assertFalse(verdict.pending)
                check = next(c for c in verdict.checks if c.name == "Holder concentration")
                headline = f"Top-10 holders hold {share}% of supply"
                self.assertFalse(check.passed)
                self.assertIn(headline, check.evidence)
                dropped = render(dataset)[0].split("## Dropped (1)")[1]
                self.assertIn(verdict.address, dropped)
                self.assertIn(headline, dropped)
                self.assertIn(f"Dropped by holder concentration\n{verdict.address} · {POOL_URL}{verdict.address} · {headline}",
                              build_post(dataset))

    def test_honeypot_drops_mature_and_young_candidates(self):
        for raw in (True, "true", " TRUE "):
            for created in ("2026-12-09T11:00:00Z", "2026-12-09T11:59:00Z"):
                with self.subTest(raw=raw, created=created):
                    info = {MINT: {"data": {"attributes": {"is_honeypot": raw}}}}
                    dataset = replace(self.dataset, pools=(candidate(pool_created_at=created),),
                                      authority={MINT: account()}, token_info=info)
                    post = build_post(dataset)
                    self.assertIn("0 Watchlist · 0 Pending maturity · 1 Dropped", post)
                    self.assertIn(f"Dropped by honeypot\n{MINT} · {POOL_URL}{MINT} · CoinGecko Token Info flags "
                                  "this token as a honeypot (is_honeypot true)", post)

    def test_missing_token_info_discloses_unverified_concentration(self):
        for kwargs in ({}, {"token_info": {}}):
            with self.subTest(kwargs=kwargs):
                verdict = evaluate(candidate(), self.dataset.as_of, {MINT: account()}, **kwargs)
                self.assertTrue(verdict.watchlist)
                self.assertEqual(verdict.token_note, "Token Info unavailable")
                checks = {c.name: c for c in verdict.checks}
                self.assertIn("not reported", checks["Holder concentration"].evidence)

    def test_null_distribution_and_unknown_honeypot(self):
        attrs = {"holders": {"count": None, "distribution_percentage": None},
                 "is_honeypot": "unknown", "gt_score": 0}
        verdict = evaluate(candidate(), self.dataset.as_of, {MINT: account()},
                           {MINT: {"data": {"attributes": attrs}}})
        self.assertTrue(verdict.watchlist)
        checks = {c.name: c for c in verdict.checks}
        self.assertIn("Holder distribution not reported", checks["Holder concentration"].evidence)
        self.assertIn("GT score 0", checks["Holder concentration"].evidence)
        self.assertIn("is_honeypot unknown", checks["Honeypot"].evidence)

    def test_healthy_holder_distribution_evidence(self):
        attrs = {"holders": {"distribution_percentage": {"top_10": "0.5215"}, "count": 4814},
                 "gt_score": 80}
        verdict = evaluate(candidate(), self.dataset.as_of, {MINT: account()},
                           {MINT: {"data": {"attributes": attrs}}})
        self.assertTrue(verdict.watchlist)
        check = next(c for c in verdict.checks if c.name == "Holder concentration")
        self.assertEqual(check.evidence, "Top-10 holders hold 0.5215% of supply · 4814 holders "
                         "· GT score 80 (CoinGecko Token Info)")

    def test_authority_layouts(self):
        self.assertEqual(parse_authority(account(1)), ("live", "revoked"))
        self.assertEqual(parse_authority(account(0, 1, TOKEN_2022, 200)), ("revoked", "live"))
        for raw in (None, {"result": {"value": None}}, account(length=50),
                    account(length=165), account(mint=2), account(owner="invalid")):
            self.assertEqual(parse_authority(raw), ("unknown", "unknown"))

    @patch("src.authority.time.sleep")
    @patch("src.authority.urlopen", side_effect=TimeoutError)
    def test_rpc_timeout(self, opener, sleep):
        self.assertEqual(fetch_authority(MINT).mint_authority, "unknown")
        self.assertEqual(opener.call_count, 3)
        self.assertEqual(sleep.call_count, 2)

    @patch("src.deliver.build_opener")
    def test_channels(self, opener):
        self.assertEqual(deliver("post", {}), "not configured")
        opener.assert_not_called()
        url = "https://example.invalid/"
        env = {"POOLSCOUT_DISCORD_WEBHOOK_URL": url}
        self.assertEqual(deliver("post", env), "posted to Discord")
        request = opener.return_value.open.call_args.args[0]
        self.assertEqual(request.full_url, url)
        self.assertEqual(json.loads(request.data), {"content": "post"})
        opener.return_value.open.side_effect = HTTPError(url, 403, "", {}, None)
        self.assertEqual(deliver("post", env), "Discord failed: HTTP 403")

    def test_discovery_urls(self):
        self.assertEqual(source_urls(PRO_BASE)["discovery"], PRO_BASE +
                         "/pools/megafilter?networks=solana&reserve_in_usd_min=5000&sort=h24_volume_usd_desc")
        self.assertEqual(source_urls(PUBLIC_BASE)["discovery"], PUBLIC_BASE +
                         "/networks/solana/pools?sort=h24_volume_usd_desc")

    def test_dotenv_keeps_existing_environment(self):
        fixture = self.root / "env.fixture"
        fixture.write_text("# comment\nEXISTING=from-file\nNEW = a=b\ninvalid line\n", encoding="utf-8")
        with patch.dict(os.environ, {"EXISTING": ""}, clear=True):
            load_env(fixture)
            self.assertEqual(dict(os.environ), {"EXISTING": "", "NEW": "a=b"})


if __name__ == "__main__":
    unittest.main()
