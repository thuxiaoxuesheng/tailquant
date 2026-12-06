import base64
import time

import httpx
from solders.pubkey import Pubkey
from solders.signature import Signature
from solders.transaction import VersionedTransaction

from .config import SOL, USDC
from .coingecko_client import DataError

HEADERS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET, POST, PUT, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type, Authorization, Content-Encoding, Accept-Encoding, X-Accept-Action-Version, X-Accept-Blockchain-Ids",
    "Access-Control-Expose-Headers": "X-Action-Version, X-Blockchain-Ids",
    "X-Action-Version": "2.4.2",
    "X-Blockchain-Ids": "solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp",
    "Cache-Control": "no-store",
}
RAY = "https://transaction-v1.raydium.io"
TOKEN_PROGRAM = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
ATA_PROGRAM = "ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL"
RAY_PROGRAMS = {
    "675kPX9MHTjS2zt1qfr1NYHuzeLXfQM9H24wFSUt1Mp8",
    "CPMMoo8L3F4NbTegBCKVNunggL7H1ZpdTHKxQB5qKP1C",
    "CAMMCzo5YL8w4VFF8KVHrK22GGUsp5VTaW7grrKgrWqK",
    "routeUGWgWzqBWFcrCfv8tritsqukccJPu3q5GPP3xS",
    "5quBtoiQqxF9Jv6KYKctB59NT3gtJD2Y65kdnB1Uev3h",
}
SETUP_PROGRAMS = {
    TOKEN_PROGRAM,
    ATA_PROGRAM,
    "11111111111111111111111111111111",
    "ComputeBudget111111111111111111111111111111",
}
AMOUNT = 10_000_000  # 0.01 SOL


def descriptor(url):
    return dict(
        type="action",
        icon=url + "/icon.svg",
        title="TailQuant · Reduce SOL exposure",
        description="Prepare a 0.01 SOL → USDC Raydium swap. Max slippage 50 bps. Wallet signature required.",
        label="Hedge 0.01 SOL",
        links={
            "actions": [
                {
                    "type": "transaction",
                    "label": "Swap 0.01 SOL for USDC",
                    "href": url + "/api/actions/rebalance",
                }
            ]
        },
    )


def usdc_amount(account_data, signer):
    if account_data is None:
        return 0
    raw = base64.b64decode(account_data["data"][0], validate=True)
    if (
        account_data["owner"] != TOKEN_PROGRAM
        or len(raw) < 165
        or raw[:32] != bytes(Pubkey.from_string(USDC))
        or raw[32:64] != bytes(Pubkey.from_string(signer))
    ):
        raise ValueError("Invalid USDC account")
    return int.from_bytes(raw[64:72], "little")


async def prepare(client, account):
    started = time.monotonic()

    async def call(method, url, **kwargs):
        host = url.split("/")[2]
        gate = client.store.paused(host)
        if gate and gate[0] > time.time():
            raise DataError(gate[1])
        try:
            response = await client.http.request(method, url, **kwargs)
            if response.status_code in (401, 403, 418, 429, 451):
                reason = f"Simulation unavailable: provider HTTP {response.status_code}; source paused"
                client.store.pause(host, time.time() + 86400, reason)
                raise DataError(reason)
            response.raise_for_status()
            data = response.json()
            if not isinstance(data, dict):
                raise ValueError()
            return data
        except (httpx.HTTPError, ValueError):
            raise DataError(
                "Simulation unavailable: route or RPC did not return usable data"
            ) from None

    quote = await call(
        "GET",
        RAY + "/compute/swap-base-in",
        params=dict(
            inputMint=SOL,
            outputMint=USDC,
            amount=AMOUNT,
            slippageBps=50,
            txVersion="V0",
        ),
    )
    q = quote.get("data") or {}
    if not (
        quote.get("success")
        and q.get("inputMint") == SOL
        and q.get("outputMint") == USDC
        and str(q.get("inputAmount")) == str(AMOUNT)
        and q.get("slippageBps") == 50
        and str(q.get("otherAmountThreshold", "")).isdigit()
        and int(q["otherAmountThreshold"]) > 0
    ):
        raise DataError("Simulation unavailable: no matching SOL/USDC hedge quote", 422)
    build = await call(
        "POST",
        RAY + "/transaction/swap-base-in",
        json=dict(
            wallet=account,
            txVersion="V0",
            swapResponse=quote,
            wrapSol=True,
            unwrapSol=False,
            computeUnitPriceMicroLamports="1000",
        ),
    )
    rows = build.get("data")
    if not build.get("success") or not isinstance(rows, list) or len(rows) != 1:
        raise DataError(
            "Simulation unavailable: route requires setup or multiple transactions", 422
        )
    try:
        blob = rows[0]["transaction"]
        tx = VersionedTransaction.from_bytes(base64.b64decode(blob, validate=True))
        tx.sanitize()
        programs = {
            str(tx.message.account_keys[ix.program_id_index])
            for ix in tx.message.instructions
        }
        if not programs.intersection(RAY_PROGRAMS) or programs - (
            RAY_PROGRAMS | SETUP_PROGRAMS
        ):
            raise ValueError("Unexpected route program")
        if (
            tx.message.account_keys[0] != Pubkey.from_string(account)
            or tx.message.header.num_required_signatures != 1
            or list(tx.signatures) != [Signature.default()]
            or not tx.message.instructions
        ):
            raise ValueError()
    except (ValueError, TypeError, KeyError, IndexError):
        raise DataError(
            "Simulation unavailable: unsigned transaction validation failed", 422
        ) from None
    ata, _ = Pubkey.find_program_address(
        [
            bytes(Pubkey.from_string(account)),
            bytes(Pubkey.from_string(TOKEN_PROGRAM)),
            bytes(Pubkey.from_string(USDC)),
        ],
        Pubkey.from_string(ATA_PROGRAM),
    )
    accounts = [account, str(ata)]
    before = await call(
        "POST",
        client.cfg["rpc"],
        json=dict(
            jsonrpc="2.0",
            id=1,
            method="getMultipleAccounts",
            params=[accounts, dict(encoding="base64", commitment="confirmed")],
        ),
    )
    pre = before.get("result") or {}
    if (
        not isinstance(pre.get("value"), list)
        or len(pre["value"]) != 2
        or not pre["value"][0]
    ):
        raise DataError(
            "Simulation unavailable: signer has no funded mainnet account.", 422
        )
    sim = await call(
        "POST",
        client.cfg["rpc"],
        json=dict(
            jsonrpc="2.0",
            id=1,
            method="simulateTransaction",
            params=[
                blob,
                dict(
                    encoding="base64",
                    sigVerify=False,
                    commitment="confirmed",
                    minContextSlot=pre["context"]["slot"],
                    accounts=dict(encoding="base64", addresses=accounts),
                ),
            ],
        ),
    )
    value = (sim.get("result") or {}).get("value") or {}
    if "err" not in value or value["err"] is not None:
        raise DataError(
            "Simulation failed. Check signer balance, token accounts and network status.",
            422,
        )
    try:
        payer, out = value["accounts"]
        spent = pre["value"][0]["lamports"] - payer["lamports"]
        received = usdc_amount(out, account) - usdc_amount(pre["value"][1], account)
        # At most one new USDC ATA's rent plus a 50k-lamport network fee budget.
        rent = out["lamports"] if pre["value"][1] is None else 0
        if not (
            0 <= rent <= 2_100_000
            and 0 <= spent <= AMOUNT + rent + 50_000
            and received >= int(q["otherAmountThreshold"])
        ):
            raise ValueError()
    except (TypeError, KeyError, IndexError, ValueError):
        raise DataError(
            "Simulation failed: wallet debit or USDC output differs from the hedge quote.",
            422,
        ) from None
    if time.monotonic() - started > 25:
        raise DataError("Simulation expired. Request a fresh hedge.")
    return dict(
        type="transaction",
        transaction=blob,
        message="Simulated 0.01 SOL → USDC. Review in your wallet.",
    )
