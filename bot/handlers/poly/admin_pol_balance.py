from telegram import Update
from telegram.ext import ContextTypes
from py_clob_client_v2.clob_types import BalanceAllowanceParams, AssetType

ADMIN_IDS = [1459737590]


async def admin_pol_balance(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id not in ADMIN_IDS:
        await update.message.reply_text("⛔ У тебя нет доступа")
        return

    poly_client = context.bot_data["polymarket"]
    kalshi_client = context.bot_data["kalshi"]

    poly_balance = int(poly_client.get_balance_allowance(
        params=BalanceAllowanceParams(asset_type=AssetType.COLLATERAL)
    )["balance"]) / 1_000_000

    kalshi_balance = kalshi_client.get_balance()

    await update.message.reply_text(
        f"💰 Polymarket: {poly_balance:.2f} USDC\n"
        f"💰 Kalshi: {kalshi_balance:.2f} USDС\n"
        f" Sum: {poly_balance + kalshi_balance:.2f} USDС"
    )