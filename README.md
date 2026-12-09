# PoolScout

PoolScout screens newly created Solana DEX pools for market researchers who want a daily shortlist. It checks reserve, age, turnover and activity, then publishes the values and reasons for each Watchlist, Pending maturity, or Dropped verdict.

## Quick start

Use Python 3.10 or newer. Generate the shipped demo in `docs/` from the bundled snapshot:

```sh
python3 run_scout.py
```

Open [the latest brief](docs/index.html) in a browser. Each successful run also writes `docs/brief-YYYY-MM-DD.md` and `docs/brief-YYYY-MM-DD.html`, using the UTC as-of date. A successful rerun for the same day replaces that day's brief. For GitHub Pages, serve the repository's `docs/` folder.

The [snapshot manifest](data/snapshot/manifest.json) records the bundled capture time, sampled feeds, and unique pool count. In a single-feed capture, all pools belong to the listed feed. Two-feed captures record per-feed counts after deduplication. To refresh the snapshot, run `python3 scripts/capture_snapshot.py` with network access and curl, then run `python3 run_scout.py` to regenerate the demo. The snapshot JSON files preserve unmodified public API responses for auditability, and the rendered brief omits third-party token names.

## How CoinGecko API is used

Live mode requests pages 1–3 of both Solana feeds, `new_pools` and `trending_pools`, from GeckoTerminal's keyless API. For live monitoring, write to the gitignored `out/` directory to preserve the snapshot demo.

```sh
python3 run_scout.py --live --output-dir out
```

To use CoinGecko Pro, run `cp .env.example .env`, fill in `COINGECKO_API_KEY` in `.env`, and run the same live command. An existing environment variable takes precedence over `.env`. The CLI reports the data tier used.

PoolScout keeps the first occurrence of each pool ID, reading new pages first and then trending pages in ascending page order. The brief labels the feed kept for each pool. A failed live request exits before publishing a brief. Offline mode uses the recorded capture time as its clock and replays the captured pages.

[Data by CoinGecko API](https://www.coingecko.com/en/api/). [API reference](https://docs.coingecko.com/reference/latest-pools-network).

## How Solana is used

The agent queries CoinGecko's onchain data with network ID `solana` for pool creation times, USD reserves, and trading activity. It validates the format of base58 pool addresses before linking to GeckoTerminal and shows the DEX ID where supplied, such as `pumpswap` or `raydium-launchlab`.

## Published hard rules

| Rule | Pass condition |
| --- | --- |
| Liquidity | `reserve_in_usd` is at least $5,000. |
| Age | As-of time minus `pool_created_at` is 5 minutes to 48 hours, inclusive. |
| Turnover | `volume_usd.h24` divided by USD reserve is at most 25×. |
| Trades | `transactions.h24.buys` plus `transactions.h24.sells` is at least 20. |
| Participant balance | The smaller of `transactions.h24.buyers` and `transactions.h24.sellers` is at least 15% of their sum. |
| Unique traders | `transactions.h24.unique_traders` is at least 10. |

Pools that pass all six rules enter the Watchlist. Pools younger than five minutes that pass the other five rules enter Pending maturity. All other failures, including missing or invalid required values and ages over 48 hours, go to Dropped. Turnover limits unusually high reported volume relative to reserves. Participant balance checks for activity on both sides, and the unique-trader floor screens pools with very few distinct traders. Mint and freeze authorities cannot be evaluated from these endpoints. Thresholds are defined in [src/rules.py](src/rules.py).

## Scheduling

For a daily keyless refresh at 08:00 in the cron host's timezone, replace the example checkout path:

```cron
0 8 * * * cd "/path/to/longtail-scout" && python3 run_scout.py --live --output-dir out
```

## Built during the hackathon

PoolScout was built for the Long Tail AI Agents track during the December 2026 hackathon.

## Screenshots

Offline CLI run:

![Offline CLI run](docs/screenshots/cli-run.png)

Brief summary with counts for all three groups:

![Brief summary](docs/screenshots/brief-summary.png)

Watchlist with expanded rule evidence:

![Watchlist rule evidence](docs/screenshots/brief-watchlist.png)

## Verification and submission

Run `python3 -m unittest discover -s tests`. See the [submission summary](docs/SUBMISSION.md) and [demo video](docs/DEMO_VIDEO.md).

MIT license.
