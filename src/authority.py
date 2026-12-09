"""Read initialized SPL mint accounts using Solana JSON-RPC."""

import base64
from dataclasses import dataclass
import json
import time
from urllib.request import Request, urlopen

DEFAULT_RPC = "https://api.mainnet-beta.solana.com"
CLASSIC = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
TOKEN_2022 = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"
UNKNOWN = ("unknown", "unknown")


def parse_authority(raw_response):
    try:
        if "error" in raw_response:
            return UNKNOWN
        account = raw_response["result"]["value"]
        encoded, encoding = account["data"]
        owner = account["owner"]
        if encoding != "base64" or owner not in (CLASSIC, TOKEN_2022) or account.get("executable"):
            return UNKNOWN
        data = base64.b64decode(encoded, validate=True)
        if len(data) < 82 or data[45] != 1:
            return UNKNOWN
        # Extended Token-2022 mints pad to 165 bytes before the Mint type byte.
        if len(data) != 82 and (owner != TOKEN_2022 or data[82:166] != bytes(83) + b"\x01"):
            return UNKNOWN
        tags = [int.from_bytes(data[i:i+4], "little") for i in (0, 46)]
        if any(tag not in (0, 1) for tag in tags):
            return UNKNOWN
        return tuple("live" if tag else "revoked" for tag in tags)
    except (KeyError, TypeError, ValueError, AttributeError):
        return UNKNOWN


@dataclass(frozen=True)
class Authority:
    mint_authority: str
    freeze_authority: str
    raw: object


def fetch_authority(mint, rpc_url=DEFAULT_RPC):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "getAccountInfo",
                       "params": [mint, {"encoding": "base64"}]}).encode()
    raw = None
    for attempt in range(3):
        try:
            request = Request(rpc_url, data=body, headers={"Content-Type": "application/json"})
            with urlopen(request, timeout=20) as response:
                raw = json.load(response)
            statuses = parse_authority(raw)
            if statuses != UNKNOWN:
                return Authority(*statuses, raw)
        except Exception:
            # Configured endpoints and transport errors can contain credentials.
            pass
        if attempt < 2:
            time.sleep(0.5 * (attempt + 1))
    return Authority(*UNKNOWN, raw)
