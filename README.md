# BTRADING_MAGNET

Репозиторий состоит из двух связанных частей:

- `telegram_bot/` — Telegram-интерфейс, пользователи, переводы, изображения и HTTP-сервис.
- `prediction_market/` — клиенты Polymarket/Kalshi, ордера, WebSocket, аналитика и Telegram-команды для рынков.

Telegram-бот остаётся общей точкой входа: он создаёт market-клиенты и передаёт их обработчикам через `bot_data`.

## Структура

```text
telegram_bot/
  app.py                  # сборка и запуск Telegram-приложения
  handlers/               # обычные команды бота
  services/               # работа с пользователями
  data/ images/ fonts/    # ресурсы бота

prediction_market/
  clients/                # Polymarket и Kalshi API
  orders/                 # размещение ордеров
  websocket/              # потоки рыночных данных
  analytics/              # сбор и анализ данных
  telegram_handlers/      # Telegram-команды prediction market
  data/                   # история и снимки рынков

scripts/                  # разовые диагностические и служебные скрипты
archive/                  # старые copy-версии и неактивные материалы
```

## Запуск

1. Создать `.env` на основе `.env.example`.
2. Установить зависимости:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

3. Запустить обе части вместе:

```powershell
.\.venv\Scripts\python.exe run.py
```

Также работает `python main.py` или `python -m telegram_bot.app`.

Сейчас в `telegram_bot/app.py` активна команда `/admin_findmarket`. Остальные market-команды сохранены рядом и могут включаться через регистрацию соответствующих `CommandHandler`.

Основные команды prediction market:

```text
/pm_commands
/pm_find_matches [1-20] [live|upcoming|all]
/pm_watch <poly_token_1> <poly_token_2> <kalshi_ticker_1> <kalshi_ticker_2>
/pm_watch_stop
/pm_signals_on [минимальная_разница_в_центах]
/pm_signals_off
/admin_findmarket <url>
```

Search examples:

```text
/pm_find_matches 10 live
/pm_find_matches 10 upcoming
/pm_find_matches 20 all
/pm_find_matches live 10
```

Search includes exact binary matches from all safely comparable categories.
Crypto price markets stay excluded because settlement sources may differ.

`/pm_find_matches` ищет одинаковые winner-рынки в поддерживаемых
спортивных и киберспортивных лигах. В результат попадают пары, у которых
на обеих площадках есть реальные BID и ASK для обоих исходов.

## Служебные скрипты

```powershell
python -m scripts.user_data.fetch_users
python -m scripts.user_data.send_users
python -m scripts.wallet.generate_wallet
python -m scripts.wallet.validate_private_key
python -m scripts.wallet.wallet_from_mnemonic
```

Файлы в `archive/` не участвуют в запуске приложения.
