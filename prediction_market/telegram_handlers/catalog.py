from dataclasses import dataclass


@dataclass(frozen=True)
class PmCommand:
    name: str
    description: str
    usage: str


PM_COMMANDS = (
    PmCommand(
        name="pm_commands",
        description="Показать все доступные команды prediction market.",
        usage="/pm_commands",
    ),
    PmCommand(
        name="pm_find_matches",
        description=(
            "Найти одинаковые рынки во всех безопасно сопоставимых "
            "категориях Polymarket/Kalshi. Фильтр: live, upcoming или all."
        ),
        usage="/pm_find_matches [1-20] [live|upcoming|all]",
    ),
    PmCommand(
        name="pm_watch",
        description=(
            "Отслеживать BID/ASK двух исходов через WebSocket "
            "Polymarket и Kalshi. Используй готовую команду из поиска."
        ),
        usage=(
            "/pm_watch <poly_token_1> <poly_token_2> "
            "<kalshi_ticker_1> <kalshi_ticker_2>"
        ),
    ),
    PmCommand(
        name="pm_watch_stop",
        description="Остановить активное live-наблюдение.",
        usage="/pm_watch_stop",
    ),
    PmCommand(
        name="pm_signals_on",
        description=(
            "Включить одну виртуальную сделку: вход по ASK и выход по BID. "
            "Второй порог — превышение суммы BID над 100¢. "
            "До выхода другие сигналы блокируются."
        ),
        usage=(
            "/pm_signals_on [разница_входа_в_центах] "
            "[разница_выхода_в_центах]"
        ),
    ),
    PmCommand(
        name="pm_signals_off",
        description=(
            "Выключить сигналы, не останавливая live-наблюдение."
        ),
        usage="/pm_signals_off",
    ),
    PmCommand(
        name="admin_findmarket",
        description="Показать IDs и цены рынка по ссылке Polymarket или Kalshi.",
        usage="/admin_findmarket <url>",
    ),
)
