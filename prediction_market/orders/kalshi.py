import uuid
import logging

logger = logging.getLogger(__name__)


def place_market_order_kal(client, ticker: str, side: str, action: str, count: int, max_price: int) -> dict:
    """
    Размещает маркет-ордер на Kalshi.

    Args:
        client:     KalshiClient
        ticker:     тикер рынка, напр. "KXETH15M-26MAY060815-15"
        side:       "yes" или "no"
        action:     "buy" или "sell"
        count:      количество контрактов (целое число >= 1)
        max_price:  максимальная цена в центах (1–99); для маркета ставь 99

    Returns:
        dict с полями order_id, status, fill_count_fp, yes_price_dollars и т.д.

    Raises:
        ValueError:   если API вернул не 201
        Exception:    при сетевых ошибках
    """
    price_field = "yes_price" if side == "yes" else "no_price"

    payload = {
        "ticker": ticker,
        "client_order_id": str(uuid.uuid4()),
        "side": side,
        "action": action,
        "count": count,
        price_field: max_price,
        "time_in_force": "immediate_or_cancel",
        "self_trade_prevention_type": "taker_at_cross",
    }

    logger.info(
        "Kalshi order → ticker=%s side=%s action=%s count=%d max_price=%d",
        ticker, side, action, count, max_price,
    )

    response = client.post("/portfolio/orders", payload)

    if response.status_code != 201:
        logger.error("Kalshi order failed: %s", response.text)
        raise ValueError(f"Kalshi API error {response.status_code}: {response.text}")

    order = response.json()["order"]

    logger.info(
        "Kalshi order placed ✅ | order_id=%s status=%s filled=%s price=%s",
        order.get("order_id"),
        order.get("status"),
        order.get("fill_count_fp"),
        order.get("yes_price_dollars") if side == "yes" else order.get("no_price_dollars"),
    )

    return order