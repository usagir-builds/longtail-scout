"""Render a reproducible Markdown and HTML brief from one dataset."""

import re
from html import escape
from pathlib import Path
from tempfile import NamedTemporaryFile

from .data_source import FEEDS, PRO_BASE, PUBLIC_BASE, PRO_URL, source_urls
from .rules import LIMITS, RULES, base_mint, evaluate, field, number

CREDIT = "Data by CoinGecko API"
CREDIT_URL = "https://www.coingecko.com/en/api/"
POOL_URL = "https://www.geckoterminal.com/solana/pools/"
STYLE = """
:root{color-scheme:dark;--bg:#101820;--surface:#192630;--text:#edfaf7;--muted:#b6c8d0;--accent:#80e4bd}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:1rem/1.6 system-ui,sans-serif}
main{width:min(100% - 2rem,62rem);margin:3rem auto}header{border-bottom:1px solid #3d515d;padding-bottom:1.2rem}
h1{font-size:clamp(2.5rem,8vw,4.5rem);letter-spacing:-.06em;margin:0;line-height:1.1}
h2{margin:1.75rem 0 .5rem}p{margin:.5rem 0}.muted{color:var(--muted)}a{color:var(--accent)}
a:focus-visible,summary:focus-visible{outline:2px solid var(--accent);outline-offset:4px}
.panel,details{background:var(--surface);border-radius:.65rem;padding:.85rem 1rem;margin:.6rem 0}
summary{cursor:pointer;overflow-wrap:anywhere}li{margin:.25rem 0}.drop{color:#ffb8a2}
.pass{color:var(--accent)}.address{overflow-wrap:anywhere;font-family:monospace}
"""


def shell(body):
    return ('<!doctype html>\n<html lang="en"><meta charset="utf-8">\n'
            '<meta name="viewport" content="width=device-width,initial-scale=1">\n'
            f'<title>PoolScout · Solana pool screening brief</title><style>{STYLE}</style>\n'
            f'<main>{body}</main>\n</html>\n')


def grouped(dataset):
    verdicts = sorted(
        (evaluate(row, dataset.as_of, dataset.authority, dataset.token_info, dataset.checked_at) for row in dataset.pools),
        key=lambda item: (
            item.failed_count, item.reserve is None,
            item.reserve.copy_negate() if item.reserve is not None else 0,
            item.address,
        ),
    )
    watchlist = [item for item in verdicts if item.watchlist]
    pending = [item for item in verdicts if item.pending]
    dropped = [item for item in verdicts if not item.watchlist and not item.pending]
    return (("Watchlist", watchlist), ("Pending maturity", pending), ("Dropped", dropped))


def pool_rows(dataset):
    rows = {}
    for row in dataset.pools:
        address = field(row, "attributes", "address")
        if not isinstance(address, str) or not re.fullmatch(r"[1-9A-HJ-NP-Za-km-z]{32,44}", address):
            address = row["id"].removeprefix("solana_")
            if not re.fullmatch(r"[1-9A-HJ-NP-Za-km-z]{32,44}", address):
                address = "Unavailable"
        rows.setdefault(address, row)
    return rows


def pair_symbol(row):
    name = field(row, "attributes", "name")
    return " ".join(name.split()) if isinstance(name, str) else ""


def markdown_text(value):
    value = value.replace("\r", " ").replace("\n", " ")
    return "".join(f"\\{char}" if char in "\\`*_<>&[]" else char for char in value)


def pool_identity(address, row):
    if address == "Unavailable":
        return "Pool address unavailable", "Pool address unavailable", "", ""
    symbol = pair_symbol(row)
    title = symbol or f"{address[:8]}…{address[-4:]}"
    note = "" if symbol else " (pair symbol unavailable)"
    pool_url = POOL_URL + address
    solscan = "https://solscan.io/account/" + address
    mint = base_mint(row)
    token_url = f"https://solscan.io/token/{mint}"
    token_md = f" · [Token]({token_url})" if mint else ""
    token_html = f' · <a href="{token_url}">Token</a>' if mint else ""
    return (f"[{markdown_text(title)}]({pool_url}){note}",
            f'<a href="{pool_url}">{escape(title)}</a>{note}',
            f"Pool `{address}` · [Solscan]({solscan}){token_md}",
            f'<p>Pool <code class="address">{address}</code> · <a href="{solscan}">Solscan</a>{token_html}</p>')


def usd(value):
    return f"${number(value):,.4f}".rstrip("0").rstrip(".")


def spotlight_metrics(row, item):
    attrs = row["attributes"]
    tx = attrs["transactions"]["h24"]
    buys, sells, traders = (int(number(tx[key])) for key in ("buys", "sells", "unique_traders"))
    return (f"24h trades {buys + sells:,} ({buys:,} buys, {sells:,} sells) · "
            f"Unique traders {traders:,} · Reserve {usd(attrs['reserve_in_usd'])} · "
            f"24h volume {usd(attrs['volume_usd']['h24'])} · "
            f"Passed all {len(item.checks)} hard rules")


def render(dataset):
    as_of = dataset.as_of.isoformat()
    day = dataset.as_of.date().isoformat()
    groups = grouped(dataset)
    rows = pool_rows(dataset)
    counts = " · ".join(f"{len(group)} {label}" for label, group in groups)
    coverage = f"{len(dataset.pools)} unique pools across {dataset.page_count} requested pages · {counts}"
    base = PRO_BASE if dataset.sources["new"] == PRO_URL else PUBLIC_BASE
    endpoints = [
        (FEEDS[feed], url, "" if feed in dataset.sources else " (not captured in this snapshot)")
        for feed, url in source_urls(base).items()
    ]
    sources_md = [f"- `{label}`: <{url}>{note}" for label, url, note in endpoints]
    sources_html = " · ".join(
        f'<a href="{escape(url)}">{label}</a>{note}' for label, url, note in endpoints
    )
    markdown = [
        f"# PoolScout · {day}", "", "Solana pool screening brief", "",
        f"As of {as_of} · {dataset.mode}", "",
        "Source endpoints", "", *sources_md, "",
        f"[{CREDIT}]({CREDIT_URL})", "", coverage, "", "## Watchlist spotlight", "",
    ]
    html = [
        '<header><h1>PoolScout</h1><p>Solana pool screening brief</p>',
        f'<p class="muted">As of <time datetime="{as_of}">{as_of}</time> · {dataset.mode}</p>',
        f'<p>Source endpoints · {sources_html}</p><p>'
        f'<a href="{CREDIT_URL}">{CREDIT}</a> · '
        f'<a href="brief-{day}.md">Markdown brief</a></p></header>',
        f'<p class="panel">{coverage}</p>',
        '<section><h2>Watchlist spotlight</h2>',
    ]
    watchlist = groups[0][1]
    for item in watchlist:
        row = rows.get(item.address)
        title, anchor, address, address_html = pool_identity(item.address, row)
        metrics = spotlight_metrics(row, item)
        markdown.extend([f"### {title}", "", address, "", metrics, ""])
        html.append(f'<article class="panel"><h3>{anchor}</h3>{address_html}<p>{metrics}</p></article>')
    if not watchlist:
        message = "No pool passed all hard rules in this run."
        markdown.extend([message, ""])
        html.append(f"<p>{message}</p>")
    markdown.extend(["## Hard rules", ""])
    html.append("</section><details open><summary>Hard rules and coverage limits</summary><ul>")
    for name, description in RULES:
        markdown.append(f"- **{name}.** {description}")
        html.append(f"<li><strong>{name}.</strong> {escape(description)}</li>")
    markdown.extend(["", LIMITS])
    html.append(f"</ul><p>{escape(LIMITS)}</p></details>")

    for label, group in groups:
        markdown.extend(["", f"## {label} ({len(group)})", ""])
        html.append(f"<section><h2>{label} ({len(group)})</h2>")
        if not group:
            markdown.append("No pools in this group.")
            html.append("<p>No pools in this group.</p>")
        for item in group:
            failures = ", ".join(check.name for check in item.checks if not check.passed)
            heading = failures or "All hard rules passed"
            label_md, label_html, address_md, address_html = pool_identity(item.address, rows.get(item.address))
            context = f"Feed: {item.source_feed}"
            context_html = escape(context)
            if item.dex:
                context += f" · DEX: {markdown_text(item.dex)}"
                context_html += f" · DEX: {escape(item.dex)}"
            markdown.extend([f"### {label_md}", "", address_md, "", context, "", heading, ""])
            html.append(f"<details><summary>{label_html} · {heading}</summary>"
                        f"{address_html}<p>{context_html}</p><ul>")
            for check in item.checks:
                status = "Pass" if check.passed else "Fail"
                kind = "pass" if check.passed else "drop"
                markdown.append(f"- **{check.name} · {status}.** {check.evidence}")
                html.append(f'<li><strong class="{kind}">{check.name} · {status}.</strong> '
                            f'{escape(check.evidence)}</li>')
            for note in (item.authority_note, item.token_note):
                if note:
                    markdown.append(f"- {note}")
                    html.append(f"<li>{escape(note)}</li>")
            markdown.append("")
            html.append("</ul></details>")
        html.append("</section>")
    return "\n".join(markdown).rstrip() + "\n", shell("\n".join(html))


def write_brief(dataset, directory: Path):
    markdown, html = render(dataset)
    day = dataset.as_of.date().isoformat()
    directory.mkdir(parents=True, exist_ok=True)
    for name, content in ((f"brief-{day}.md", markdown), (f"brief-{day}.html", html),
                          ("index.html", html)):
        with NamedTemporaryFile(dir=directory, delete=False) as temp:
            staging = Path(temp.name)
            try:
                temp.write(content.encode("utf-8"))
                temp.close()
                staging.replace(directory / name)
            finally:
                staging.unlink(missing_ok=True)
    return day
