"""Create the daily channel digest and deliver to configured destinations."""

import json
from urllib.error import HTTPError
from urllib.request import Request, build_opener

from .brief import CREDIT, CREDIT_URL, POOL_URL, grouped, pair_symbol, pool_rows
from .data_source import RejectRedirects


def build_post(dataset):
    (_, watch), (_, pending), (_, dropped) = grouped(dataset)
    day = dataset.as_of.date()
    header = (f"PoolScout · {day}\nAs of {dataset.as_of.isoformat()} · {dataset.mode}\n"
              f"{len(watch)} Watchlist · {len(pending)} Pending maturity · {len(dropped)} Dropped")
    rows = pool_rows(dataset)

    def pool_link(address):
        if address == "Unavailable":
            return "Pool address unavailable"
        return f"{pair_symbol(rows.get(address)) or address} · {POOL_URL}{address}"

    watch_lines = [f"{pool_link(v.address)} · passed all rules · reserve ${v.reserve:,}" for v in watch]
    sections = {"Watchlist": watch_lines}
    if pending:
        sections["Pending maturity"] = [
            f"{pool_link(verdict.address)} · {check.evidence.split(' · ')[0]}"
            for verdict in pending for check in verdict.checks if not check.passed
        ]
    for name in ("Mint authority", "Holder concentration", "Honeypot"):
        lines = [f"{pool_link(verdict.address)} · {check.evidence.split(' · ')[0]}"
                 for verdict in dropped for check in verdict.checks
                 if check.name == name and not check.passed]
        if lines:
            sections[f"Dropped by {name.lower()}"] = lines
    if len(sections) == 1:
        sections["Dropped by mint authority"] = []
    footer = f"Full brief: brief-{day}.html · https://usagir-builds.github.io/longtail-scout/\n{CREDIT} · {CREDIT_URL}"

    def section(title, lines, count):
        entries = lines[:count]
        if count < len(lines):
            entries.append(f"…and {len(lines) - count} more in the full brief")
        return title + "\n" + "\n".join(entries or ["None"])

    counts = {title: len(lines) for title, lines in sections.items()}
    while True:
        body = [section(title, lines, counts[title]) for title, lines in sections.items()]
        post = "\n\n".join([header, *body, footer])
        if len(post) <= 1900:
            return post
        counts[max(counts, key=counts.get)] -= 1


def deliver(post, env):
    destinations = []
    webhook = env.get("POOLSCOUT_DISCORD_WEBHOOK_URL")
    if webhook:
        destinations.append(("Discord", webhook, {"content": post}))
    token = env.get("POOLSCOUT_TELEGRAM_BOT_TOKEN")
    chat = env.get("POOLSCOUT_TELEGRAM_CHAT_ID")
    if token and chat:
        destinations.append(("Telegram", f"https://api.telegram.org/bot{token}/sendMessage",
                             {"chat_id": chat, "text": post}))
    statuses = []
    for channel, url, payload in destinations:
        try:
            request = Request(url, data=json.dumps(payload).encode(),
                              headers={"Content-Type": "application/json"})
            with build_opener(RejectRedirects()).open(request, timeout=20):
                statuses.append(f"posted to {channel}")
        except HTTPError as error:
            statuses.append(f"{channel} failed: HTTP {error.code}")
        except Exception:
            statuses.append(f"{channel} failed: request error")
    return " · ".join(statuses) or "not configured"
