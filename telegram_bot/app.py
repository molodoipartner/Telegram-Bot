import sys
import threading

from dotenv import load_dotenv

from prediction_market.telegram_handlers.admin_pol_openpos_yes import admin_pol_openpos_yes
from prediction_market.telegram_handlers.admin_kal_openpos_yes import admin_kal_openpos_yes

load_dotenv()

from telegram_bot.handlers.admin_balance import admin_balance
from telegram_bot.handlers.admin_all import admin_all
from telegram_bot.handlers.admin_delete import admin_delete
from telegram_bot.handlers.admin_get import admin_get
from telegram_bot.handlers.admin_commands import admin_commands
from telegram_bot.handlers.admin_send import admin_send, admin_send_all


from prediction_market.clients.polymarket import create_client
from prediction_market.clients.kalshi import create_kalshi_client
from prediction_market.telegram_handlers.admin_pol_balance import admin_pol_balance
from prediction_market.telegram_handlers.admin_findmarket import admin_findmarket
from prediction_market.telegram_handlers.admin_compare import admin_compare
from prediction_market.telegram_handlers.pm_commands import pm_commands
from prediction_market.telegram_handlers.pm_find_matches import pm_find_matches
from prediction_market.telegram_handlers.pm_watch import (
    pm_signals_off,
    pm_signals_on,
    pm_watch,
    pm_watch_stop,
)


print("PYTHON PATH:", sys.executable)

from telegram.ext import ApplicationBuilder, CallbackQueryHandler, CommandHandler, MessageHandler, filters
from telegram_bot.handlers.text import handle_text
from telegram_bot.handlers.start import start
from telegram_bot.handlers.wallet import wallet
from telegram_bot.handlers.deposit import deposit
from telegram_bot.handlers.withdraw import withdraw
from telegram_bot.handlers.testdeposit import test_deposit
from telegram_bot.handlers.payment import precheckout_callback, successful_payment
from telegram.ext import PreCheckoutQueryHandler
from telegram_bot.handlers.text import handle_callback
from telegram_bot.config import TOKEN

from telegram_bot.http_server import run_http

def build_application():
    app = ApplicationBuilder().token(TOKEN).build()

    polymarket_client = create_client()
    app.bot_data["polymarket"] = polymarket_client

    #kalshi_client = create_kalshi_client()
    #app.bot_data["kalshi"] = kalshi_client

    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))
    app.add_handler(CommandHandler("wallet", wallet))
    app.add_handler(CommandHandler("deposit", deposit))
    app.add_handler(CommandHandler("withdraw", withdraw))
    app.add_handler(CommandHandler("testdeposit", test_deposit))
    app.add_handler(CommandHandler("admin_balance", admin_balance))
    app.add_handler(CommandHandler("admin_all", admin_all))
    app.add_handler(CommandHandler("admin_delete", admin_delete))
    app.add_handler(CommandHandler("admin_get", admin_get))
    app.add_handler(CommandHandler("admin_commands", admin_commands))
    app.add_handler(CommandHandler("admin_send", admin_send))
    app.add_handler(CommandHandler("admin_send_all", admin_send_all))

    #app.add_handler(CommandHandler("admin_pol_balance", admin_pol_balance))
    app.add_handler(CommandHandler("admin_findmarket", admin_findmarket))
    app.add_handler(CommandHandler("pm_commands", pm_commands))
    app.add_handler(CommandHandler("pm_find_matches", pm_find_matches))
    app.add_handler(CommandHandler("pm_watch", pm_watch))
    app.add_handler(CommandHandler("pm_watch_stop", pm_watch_stop))
    app.add_handler(CommandHandler("pm_signals_on", pm_signals_on))
    app.add_handler(CommandHandler("pm_signals_off", pm_signals_off))
    #app.add_handler(CommandHandler("admin_compare", admin_compare))
    #app.add_handler(CommandHandler("admin_pol_openpos_yes", admin_pol_openpos_yes))
    #app.add_handler(CommandHandler("admin_kal_openpos_yes", admin_kal_openpos_yes))

    app.add_handler(PreCheckoutQueryHandler(precheckout_callback))
    app.add_handler(MessageHandler(filters.SUCCESSFUL_PAYMENT, successful_payment))
    app.add_handler(CallbackQueryHandler(handle_callback))

    return app


def main():
    threading.Thread(target=run_http, daemon=True).start()
    app = build_application()

    print("✅ Бот запущен + HTTP сервер работает")

    app.run_polling()


if __name__ == "__main__":
    main()
