# PoolScout

PoolScout screens newly created Solana DEX pools for market researchers using six market rules, an on-chain mint-authority check, and CoinGecko Token Info checks for holder concentration and honeypots. Its daily brief explains each verdict and can be delivered to Discord or Telegram.

## Quick start

Use Python 3.10 or newer. Generate the shipped demo in `docs/` from the bundled snapshot:

```sh
python3 run_scout.py
```

Open [the latest brief](docs/index.html) in a browser. Each successful run also writes `docs/brief-YYYY-MM-DD.md` and `docs/brief-YYYY-MM-DD.html`, using the UTC as-of date. A successful rerun for the same day replaces that day's brief. For GitHub Pages, serve the repository's `docs/` folder.

The [snapshot manifest](data/snapshot/manifest.json) records the bundled capture time, sampled feeds, and unique pool count. The bundled capture was taken with a CoinGecko Pro key on 2026-12-09 and records three feeds in deduplication order (new, trending, and the megafilter discovery feed); candidate evidence is preserved in `authority.json` and `token-info.json`, and the manifest records the candidate count, authority check time, and per-mint coverage. Of its six candidates, five have preserved Solana RPC responses; the sixth could not be verified during capture and is dropped by the mint-authority rule on replay. To refresh the snapshot, run `python3 scripts/capture_snapshot.py` with network access, then run `python3 run_scout.py` to regenerate the demo. The snapshot JSON files preserve unmodified public API responses for auditability, and the brief uses pair symbols from those responses as link text for GeckoTerminal pools. Each entry includes the full pool address and a Solscan link. The Watchlist spotlight follows the coverage summary and shows each survivor’s 24h trades, buys and sells, unique traders, reserve, volume, and rule outcome.

## How CoinGecko API is used

Live mode requests pages 1–3 of three Solana pool feeds. New and trending supply unfiltered pages. Discovery uses CoinGecko Pro onchain megafilter (Analyst plan or above) with `networks=solana&reserve_in_usd_min=5000&sort=h24_volume_usd_desc` and `page=1` through `3`. This server-side filter selects reserves ≥ $5,000 and sorts by 24h volume. Keyless discovery uses GeckoTerminal’s `/networks/solana/pools?sort=h24_volume_usd_desc`. Discovery adds candidates and cannot hide drops from new or trending. Candidate Token Info comes from `/networks/solana/tokens/{mint}/info` on Pro or `/networks/solana/tokens/{mint}` on GeckoTerminal. Decimals and available normalized supply appear as evidence. Holder distribution and `is_honeypot` drive two candidate screening rules, and the brief shows `gt_score` as supporting evidence when available. For live monitoring, write to the gitignored `out/` directory to preserve the snapshot demo.

```sh
python3 run_scout.py --live --output-dir out
```

To use CoinGecko Pro, run `cp .env.example .env`, fill in `COINGECKO_API_KEY` in `.env`, and run the same live command. An existing environment variable takes precedence over `.env`. The CLI reports the data tier used.

PoolScout keeps the first occurrence of each pool ID, reading new pages first followed by trending and discovery pages in ascending page order. The brief labels the feed kept for each pool. A failed live pool-page request exits before publishing a brief. Offline mode uses the recorded capture time as its clock and replays the captured pages.

[Data by CoinGecko API](https://www.coingecko.com/en/api/). [API reference](https://docs.coingecko.com/reference/latest-pools-network).

## How Solana is used

The agent queries CoinGecko's onchain data with network ID `solana` for pool creation times, USD reserves, and trading activity. It validates the format of base58 pool addresses before linking to GeckoTerminal and shows the DEX ID where supplied, such as `pumpswap` or `raydium-launchlab`.

For candidates only, PoolScout reads the base mint with base64 `getAccountInfo` on the public Solana mainnet RPC. It validates the SPL Token or Token-2022 mint layout and reads little-endian authority tags at offsets 0 and 46. Set `POOLSCOUT_SOLANA_RPC_URL` to override the public endpoint. Snapshot mode reads the saved evidence locally.

## Published hard rules

| Rule | Pass condition |
| --- | --- |
| Liquidity | `reserve_in_usd` is at least $5,000. |
| Age | As-of time minus `pool_created_at` is 5 minutes to 48 hours, inclusive. |
| Turnover | `volume_usd.h24` divided by USD reserve is at most 25×. |
| Trades | `transactions.h24.buys` plus `transactions.h24.sells` is at least 20. |
| Participant balance | The smaller of `transactions.h24.buyers` and `transactions.h24.sellers` is at least 15% of their sum. |
| Unique traders | `transactions.h24.unique_traders` is at least 10. |
| Mint authority | Candidate base mint has verified revoked mint authority. |
| Holder concentration | Reported top-10 share is below 99% of supply. |
| Honeypot | Token Info does not flag the token as a honeypot. |

Pools that pass all nine rules enter the Watchlist. Pools younger than five minutes that pass the other eight rules enter Pending maturity. All other failures, including missing or invalid required values and ages over 48 hours, go to Dropped. Turnover limits unusually high reported volume relative to reserves. Participant balance checks for activity on both sides, and the unique-trader floor screens pools with very few distinct traders. A live or unverifiable mint authority drops a candidate. A top-10 share of at least 99% or a honeypot flag also drops a candidate. The brief discloses an unreported holder distribution and keeps the candidate eligible on that check alone. Freeze authority is reported only. Pools failing another market rule skip the RPC check. Thresholds are defined in [src/rules.py](src/rules.py).

## Brief delivery

Each run writes `brief-post.md` alongside the full brief. Watchlist, Pending maturity, and dropped-by-reason entries lead with the pair symbol and a clickable GeckoTerminal URL, and the footer links to the hosted brief. Set `POOLSCOUT_DISCORD_WEBHOOK_URL` for Discord, or set both `POOLSCOUT_TELEGRAM_BOT_TOKEN` and `POOLSCOUT_TELEGRAM_CHAT_ID` for Telegram. Both snapshot and live commands read the project `.env` and attempt configured channels after writing the files. With no destination the CLI reports `Delivery: not configured` and makes no delivery request. Delivery failures are reported per channel and leave the local brief available.

## Scheduling

For a daily refresh at 08:00 in the cron host's timezone, replace the example checkout path:

```cron
0 8 * * * cd "/path/to/longtail-scout" && python3 run_scout.py --live --output-dir out
```

The cron run uses the Pro tier when the checkout’s `.env` provides `COINGECKO_API_KEY`.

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
