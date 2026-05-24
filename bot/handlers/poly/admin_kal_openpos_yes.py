from telegram import Update
from telegram.ext import ContextTypes

from bot.handlers.poly.create_order.kal_market_order import place_market_order_kal

ADMIN_IDS = [1459737590]

# Константы ордера
SIDE = "no"
ACTION = "buy"
COUNT = 1
MAX_PRICE = 99  # маркет-ордер (максимум = купить по рынку)


async def admin_kal_openpos_yes(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id not in ADMIN_IDS:
        await update.message.reply_text("⛔ Нет доступа")
        return

    if not context.args:
        await update.message.reply_text(
            "❌ Использование:\n"
            "/admin_kal_openpos_yes {ticker}"
        )
        return

    ticker = context.args[0]
    client = context.bot_data["kalshi"]

    try:
        order = place_market_order_kal(
            client=client,
            ticker=ticker,
            side=SIDE,
            action=ACTION,
            count=COUNT,
            max_price=MAX_PRICE,
        )

        filled = order.get("fill_count_fp", "?")
        status = order.get("status", "?")
        price = order.get("yes_price_dollars", "?")
        order_id = order.get("order_id", "?")

        await update.message.reply_text(
            f"✅ Ордер размещён\n"
            f"Тикер:    {ticker}\n"
            f"Статус:   {status}\n"
            f"Заполнен: {filled} контр.\n"
            f"Цена:     ${price}\n"
            f"ID:       {order_id}"
        )

    except ValueError as e:
        await update.message.reply_text(f"❌ {e}")
    except Exception as e:
        await update.message.reply_text(f"❌ Неожиданная ошибка: {e}")