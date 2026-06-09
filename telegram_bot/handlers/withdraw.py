from telegram import Update, ReplyKeyboardMarkup
from telegram.ext import ContextTypes
from telegram_bot.paths import IMAGES_DIR
from telegram_bot.utils.i18n import t
from telegram_bot.handlers.start import send_welcome, start
from telegram_bot.handlers.text import is_user_logged_in
from telegram_bot.services.user_service import get_last_message_id, get_user, set_last_message_id

async def withdraw(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    existing_user = get_user(user.id)
    was_logged_in = is_user_logged_in(user.id)

    if not was_logged_in:
        await start(update, context)
        return

    if (existing_user and not existing_user.get("logged_in_fully")):
        await send_welcome(update, user.id) 
        return

    keyboard = [
        [t("balance_button", user.id)]
    ]

    caption = t("withdraw_text", user.id)

    last_message_id = get_last_message_id(user.id)

    # 🟢 Удаляем старое сообщение
    if last_message_id:
        try:
            await context.bot.delete_message(
                chat_id=update.effective_chat.id,
                message_id=last_message_id
            )
        except Exception as e:
            print("Ошибка удаления:", e)

    # 🔵 Отправляем новое сообщение
    msg = await update.message.reply_photo(
        photo=open(IMAGES_DIR / "Withdraw.jpg", "rb"),
        caption=caption,
        parse_mode="HTML",
        reply_markup=ReplyKeyboardMarkup(keyboard, resize_keyboard=True)
    )

    # 💾 Сохраняем новый ID
    set_last_message_id(user.id, msg.message_id)
