import html

from prediction_market.telegram_handlers.catalog import PM_COMMANDS


def test_command_usage_is_safe_for_telegram_html():
    rendered = "\n".join(
        f"<code>{html.escape(command.usage)}</code>"
        for command in PM_COMMANDS
    )

    assert "<url>" not in rendered
    assert "&lt;url&gt;" in rendered
