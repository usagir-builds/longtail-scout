# Superteam Earn submission

**PoolScout** · Long Tail AI Agents with CoinGecko Data

PoolScout helps Solana market researchers triage recently created DEX pools. It is a transparent, deterministic screener that uses published hard rules without machine learning or large language models. Mint and freeze authorities cannot be evaluated from these endpoints. It uses Solana new and trending pool feeds to classify pools into Watchlist, Pending maturity, and Dropped and publishes a dated brief with the measured inputs and every failed rule. The same command supports a reproducible offline replay and a scheduled live run.

## Try it

- Repository: https://github.com/usagir-builds/longtail-scout
- Hosted snapshot demo (GitHub Pages): https://usagir-builds.github.io/longtail-scout/
- Demo video: https://www.loom.com/share/8f19e855c6204c8e8026e7ba6743d77e (also hosted at https://usagir-builds.github.io/longtail-scout/demo.mp4)
- Follow the [README setup and scheduling instructions](../README.md).
- Open the [GitHub Pages entry point](index.html). The published brief replays the bundled snapshot. The [snapshot manifest](../data/snapshot/manifest.json) records the capture time, sampled feeds, and unique pool count. Two-feed captures include per-feed counts after deduplication. Run `python3 scripts/capture_snapshot.py` with network access and curl to refresh the raw pages, then run `python3 run_scout.py` to regenerate the brief.
- Watch the [demo video](https://www.loom.com/share/8f19e855c6204c8e8026e7ba6743d77e); see also [DEMO_VIDEO.md](DEMO_VIDEO.md).

[Data by CoinGecko API](https://www.coingecko.com/en/api/).
