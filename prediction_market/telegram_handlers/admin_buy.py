from telegram import Update
from telegram.ext import ContextTypes

ADMIN_IDS = [1459737590]


async def admin_buy(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id not in ADMIN_IDS:
        await update.message.reply_text("⛔ Нет доступа")
        return

    try:
        client = context.application.bot_data.get("polymarket")

        balance = client.get_balance_allowance()

        usdc = balance.get("balance")
        allowance = balance.get("allowance")

        await update.message.reply_text(
            f"💰 Баланс:\n\n"
            f"USDC: {usdc}\n"
            f"Allowance: {allowance}"
        )

    except Exception as e:
        await update.message.reply_text(f"❌ Ошибка: {e}")