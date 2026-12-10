# Superteam Earn submission

**PoolScout** · Long Tail AI Agents with CoinGecko Data

PoolScout helps Solana market researchers triage recently created DEX pools. It is a transparent, deterministic screener that uses published hard rules without machine learning or large language models. It reads candidate base mints on-chain via Solana RPC. A live or unverifiable mint authority drops the candidate, and freeze authority appears as evidence. It also screens candidates with CoinGecko Token Info: a top-10 holder share of at least 99% or a honeypot flag drops the candidate, holder counts and GT score are printed as evidence, and an unreported holder distribution is disclosed in the brief instead of being guessed. It uses Solana new, trending and discovery feeds (Pro megafilter in keyed live mode, volume-sorted GeckoTerminal pools in keyless mode) to classify pools into Watchlist, Pending maturity, and Dropped and publishes a dated brief with the measured inputs and every failed rule. It also writes a short Markdown post for optional Discord and Telegram delivery. The Watchlist spotlight shows each survivor’s trades, unique traders, reserve, and volume alongside its rule outcome. Pair symbols link to GeckoTerminal in the brief, full addresses link out via Solscan, and the delivery post pairs each symbol with its pool URL. The same command supports a reproducible offline replay and a scheduled live run.

## Try it

- Repository: https://github.com/usagir-builds/longtail-scout
- Hosted snapshot demo (GitHub Pages): https://usagir-builds.github.io/longtail-scout/
- Demo video: https://www.loom.com/share/7d44b83dec674490914c49fa7f65378e (110 seconds, captioned). The same recording is hosted at https://usagir-builds.github.io/longtail-scout/demo.mp4 and in the repo as docs/demo.mp4; see [DEMO_VIDEO.md](DEMO_VIDEO.md).
- Follow the [README setup and scheduling instructions](../README.md).
- Open the [GitHub Pages entry point](index.html). The published brief replays the bundled snapshot. The [snapshot manifest](../data/snapshot/manifest.json) records the capture time, sampled feeds, per-feed counts after deduplication, and the candidate enrichment coverage. Run `python3 scripts/capture_snapshot.py` with network access to refresh the raw pages, then run `python3 run_scout.py` to regenerate the brief.
- Watch the [demo video](https://usagir-builds.github.io/longtail-scout/demo.mp4) (current recording); see also [DEMO_VIDEO.md](DEMO_VIDEO.md).

[Data by CoinGecko API](https://www.coingecko.com/en/api/).
