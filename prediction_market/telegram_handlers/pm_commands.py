import html

from telegram import Update
from telegram.ext import ContextTypes

from prediction_market.telegram_handlers.catalog import PM_COMMANDS


ADMIN_IDS = [1459737590]


async def pm_commands(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
):
    if update.effective_user.id not in ADMIN_IDS:
        await update.message.reply_text("⛔ У тебя нет доступа")
        return

    lines = ["<b>Prediction Market команды</b>", ""]
    for command in PM_COMMANDS:
        lines.extend(
            (
                f"<b>/{html.escape(command.name)}</b>",
                html.escape(command.description),
                f"<code>{html.escape(command.usage)}</code>",
                "",
            )
        )
    await update.message.reply_text("\n".join(lines), parse_mode="HTML")
