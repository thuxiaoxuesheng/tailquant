import os
from pathlib import Path
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
SOL = "So11111111111111111111111111111111111111112"
USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
NET = "/onchain/networks/solana"


def settings():
    # Read only the market key from the optional shared workspace configuration.
    shared = ROOT.parents[1] / ".env"
    cfg = {**dotenv_values(ROOT / ".env"), **os.environ}
    key = cfg.get("COINGECKO_API_KEY") or dotenv_values(shared).get(
        "COINGECKO_API_KEY", ""
    )
    return dict(
        key=key,
        db=Path(cfg.get("TAILQUANT_DB", ROOT / "data/tailquant.sqlite3")),
        rpc=cfg.get("SOLANA_RPC_URL", "https://api.mainnet-beta.solana.com"),
        url=cfg.get("PUBLIC_URL", "http://127.0.0.1:8002").rstrip("/"),
        webhook=cfg.get("ALERT_WEBHOOK_URL"),
        bot=cfg.get("TELEGRAM_BOT_TOKEN"),
        chat=cfg.get("TELEGRAM_CHAT_ID"),
        admin=cfg.get("ALERT_ADMIN_TOKEN"),
    )
