from telegram import Update
from telegram.ext import ContextTypes
import requests
from bot.handlers.poly.create_order.pol_market_order import place_market_order_poly
import json

ADMIN_IDS = [1459737590]

# Константы ордера
SIDE = "no"
AMOUNT = 1        # USDC
WORST_PRICE = 0.99  # маркет-ордер (купить по любой цене до $0.99)
GAMMA_API = "https://gamma-api.polymarket.com"



def find_no_token_id(token_id: str) -> str | None:
    response = requests.get(
        f"{GAMMA_API}/markets",
        params={"clob_token_ids": token_id}
    )

    if response.status_code != 200 or not response.json():
        return None

    market = response.json()[0]

    tokens = market.get("clobTokenIds")

    if isinstance(tokens, str):
        try:
            tokens = json.loads(tokens)
        except Exception:
            return None

    if not tokens or len(tokens) < 2:
        return None

    # 👉 если token_id уже YES → возвращаем NO
    if tokens[0] == token_id:
        return tokens[1]

    # 👉 если token_id уже NO → возвращаем YES
    elif tokens[1] == token_id:
        return tokens[0]

    return None


async def admin_pol_openpos_yes(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id not in ADMIN_IDS:
        await update.message.reply_text("⛔ Нет доступа")
        return

    if not context.args:
        await update.message.reply_text(
            "❌ Использование:\n"
            "/admin_pol_openpos_yes {token_id}"
        )
        return

    token_id = context.args[0]
    client = context.bot_data["polymarket"]
    no_token_id = find_no_token_id(token_id)
    print(f"[INFO] YES token_id: {token_id} | NO token_id: {no_token_id}")




    try:
        resp = place_market_order_poly(
            client=client,
            token_id=token_id,
            side=SIDE,
            amount=AMOUNT,
            worst_price=WORST_PRICE
        )

        order_id = resp.get("orderID", "unknown")
        status = resp.get("status", "unknown")

        await update.message.reply_text(
            f"✅ Позиция открыта\n"
            f"Токен:    {token_id}\n"
            f"Сторона:  {SIDE}\n"
            f"Сумма:    ${AMOUNT}\n"
            f"Статус:   {status}\n"
            f"ID:       {order_id}"
        )

    except ValueError as e:
        await update.message.reply_text(f"❌ {e}")
    except Exception as e:
        await update.message.reply_text(f"❌ Неожиданная ошибка:\n{e}")

