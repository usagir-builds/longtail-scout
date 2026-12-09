"""Hard screening rules and the numeric evidence for each decision."""

from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal, InvalidOperation
import re

from .data_source import utc_timestamp

MIN_LIQUIDITY = Decimal("5000")
MIN_AGE_MINUTES = 5
MAX_AGE_HOURS = 48
MAX_VOLUME_TO_LIQUIDITY = Decimal("25")
MIN_TRANSACTIONS = 20
MIN_UNIQUE_TRADERS = 10
MIN_SIDE_SHARE = Decimal("0.15")

RULES = (
    ("Liquidity", f"USD reserve ≥ ${MIN_LIQUIDITY:,} (reserve_in_usd)."),
    ("Age", f"{MIN_AGE_MINUTES} minutes to {MAX_AGE_HOURS} hours inclusive"
     " (pool_created_at subtracted from the as-of time)."),
    ("Turnover", f"24h USD volume ÷ reserve ≤ {MAX_VOLUME_TO_LIQUIDITY}×"
     " (volume_usd.h24 and reserve_in_usd)."),
    ("Trades", f"24h buys + sells ≥ {MIN_TRANSACTIONS} (transactions.h24)."),
    ("Participant balance", f"The smaller side is ≥ {MIN_SIDE_SHARE:.0%} of buyer + seller counts"
     " (transactions.h24.buyers and .sellers)."),
    ("Unique traders", f"24h unique traders ≥ {MIN_UNIQUE_TRADERS} (transactions.h24.unique_traders)."),
)
LIMITS = (
    "Missing or invalid required values cause a drop. Mint and freeze authorities "
    "cannot be evaluated from these endpoints. Watchlist means the pool passed this screen. "
    "Pools younger than five minutes that pass every other rule are pending maturity."
)


@dataclass(frozen=True)
class Check:
    name: str
    passed: bool
    evidence: str


@dataclass(frozen=True)
class Verdict:
    address: str
    checks: tuple
    reserve: Decimal | None
    source_feed: str
    dex: str | None
    below_minimum_age: bool

    @property
    def watchlist(self):
        return all(check.passed for check in self.checks)

    @property
    def failed_count(self):
        return sum(not check.passed for check in self.checks)

    @property
    def pending(self):
        return self.below_minimum_age and self.failed_count == 1


def field(row, *keys):
    for key in keys:
        row = row.get(key) if isinstance(row, dict) else None
    return row


def number(value, *, integer=False):
    if type(value) not in (str, int, float):
        return None
    try:
        result = Decimal(str(value))
    except InvalidOperation:
        return None
    if not result.is_finite() or result < 0:
        return None
    if integer and result != result.to_integral_value():
        return None
    return result


def display(value):
    return "missing/invalid" if value is None else str(value)


def evaluate(row, as_of):
    attrs = row.get("attributes")
    address = field(attrs, "address")
    if not isinstance(address, str) or not re.fullmatch(r"[1-9A-HJ-NP-Za-km-z]{32,44}", address):
        candidate = row["id"].removeprefix("solana_")
        address = candidate if re.fullmatch(r"[1-9A-HJ-NP-Za-km-z]{32,44}", candidate) else "Unavailable"

    liquidity = number(field(attrs, "reserve_in_usd"))
    volume = number(field(attrs, "volume_usd", "h24"))
    created = field(attrs, "pool_created_at")
    try:
        timestamp = utc_timestamp(created)
        age = as_of - timestamp
        seconds = age.total_seconds()
        minutes, whole_seconds = divmod(int(abs(seconds)), 60)
        hours, minutes = divmod(minutes, 60)
        duration = f"{minutes}m {whole_seconds:02d}s"
        if hours:
            duration = f"{hours}h {duration}"
        sign = "-" if seconds < 0 else ""
        age_evidence = f"Created {timestamp.isoformat()} · age {seconds}s ({sign}{duration})"
    except ValueError:
        age = None
        age_evidence = "Creation timestamp missing/invalid"

    transactions = field(attrs, "transactions", "h24")
    buys, sells, buyers, sellers = (
        number(field(transactions, key), integer=True)
        for key in ("buys", "sells", "buyers", "sellers")
    )
    unique_traders = number(field(transactions, "unique_traders"), integer=True)
    dex = field(row, "relationships", "dex", "data", "id")
    trades = buys + sells if buys is not None and sells is not None else None
    participants = buyers + sellers if buyers is not None and sellers is not None else None
    ratio = volume / liquidity if volume is not None and liquidity else None
    share = min(buyers, sellers) / participants if participants else None
    reserve_evidence = f"Reserve USD {display(liquidity)}"

    checks = (
        Check(RULES[0][0], liquidity is not None and liquidity >= MIN_LIQUIDITY, reserve_evidence),
        Check(RULES[1][0], age is not None and
              timedelta(minutes=MIN_AGE_MINUTES) <= age <= timedelta(hours=MAX_AGE_HOURS),
              age_evidence),
        Check(RULES[2][0], ratio is not None and volume <= MAX_VOLUME_TO_LIQUIDITY * liquidity,
              f"Volume USD {display(volume)} · reserve USD {display(liquidity)} · "
              f"ratio {f'{ratio:.3f}×' if ratio is not None else 'unavailable'}"),
        Check(RULES[3][0], trades is not None and trades >= MIN_TRANSACTIONS,
              f"Buys {display(buys)} · sells {display(sells)} · total {display(trades)}"),
        Check(RULES[4][0], share is not None and min(buyers, sellers) >= MIN_SIDE_SHARE * participants,
              f"Buyers {display(buyers)} · sellers {display(sellers)} · "
              f"smaller share {f'{share:.2%}' if share is not None else 'unavailable'}"),
        Check(RULES[5][0], unique_traders is not None and unique_traders >= MIN_UNIQUE_TRADERS,
              f"Unique traders {display(unique_traders)}"),
    )
    return Verdict(
        address, checks, liquidity, row.get("source_feed", "new"),
        dex if isinstance(dex, str) else None,
        age is not None and timedelta(0) <= age < timedelta(minutes=MIN_AGE_MINUTES),
    )
