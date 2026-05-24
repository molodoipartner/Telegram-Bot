import sys
import threading

from dotenv import load_dotenv

from bot.handlers.poly.admin_pol_openpos_yes import admin_pol_openpos_yes
from bot.handlers.poly.admin_kal_openpos_yes import admin_kal_openpos_yes

load_dotenv()

from bot.handlers.admin_balance import admin_balance
from bot.handlers.admin_all import admin_all
from bot.handlers.admin_delete import admin_delete
from bot.handlers.admin_get import admin_get
from bot.handlers.admin_commands import admin_commands
from bot.handlers.admin_send import admin_send, admin_send_all


from bot.services.polymarket_client import create_client
from bot.services.kalshi_client import create_kalshi_client
from bot.handlers.poly.admin_pol_balance import admin_pol_balance
from bot.handlers.poly.admin_findmarket import admin_findmarket
from bot.handlers.poly.admin_compare import admin_compare


print("PYTHON PATH:", sys.executable)

from telegram.ext import ApplicationBuilder, CallbackQueryHandler, CommandHandler, MessageHandler, filters
from bot.handlers.text import handle_text
from bot.handlers.start import start
from bot.handlers.wallet import wallet
from bot.handlers.deposit import deposit
from bot.handlers.withdraw import withdraw
from bot.handlers.testdeposit import test_deposit
from bot.handlers.payment import precheckout_callback, successful_payment
from telegram.ext import PreCheckoutQueryHandler
from bot.handlers.text import handle_callback
from config import TOKEN

from http_server import run_http

def main():

    threading.Thread(target=run_http, daemon=True).start()

    app = ApplicationBuilder().token(TOKEN).build()

    #polymarket_client = create_client()
    #app.bot_data["polymarket"] = polymarket_client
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
    #app.add_handler(CommandHandler("admin_findmarket", admin_findmarket))
    #app.add_handler(CommandHandler("admin_compare", admin_compare))
    #app.add_handler(CommandHandler("admin_pol_openpos_yes", admin_pol_openpos_yes))
    #app.add_handler(CommandHandler("admin_kal_openpos_yes", admin_kal_openpos_yes))

    app.add_handler(PreCheckoutQueryHandler(precheckout_callback))
    app.add_handler(MessageHandler(filters.SUCCESSFUL_PAYMENT, successful_payment))
    app.add_handler(CallbackQueryHandler(handle_callback))

    print("✅ Бот запущен + HTTP сервер работает")

    app.run_polling()
