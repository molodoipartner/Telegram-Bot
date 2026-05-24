import logging

from py_clob_client_v2 import MarketOrderArgs, OrderType, PartialCreateOrderOptions, Side

logger = logging.getLogger(__name__)


def place_market_order_poly(
    client,
    token_id: str,
    side: str,          # "yes" / "no"  →  Side.BUY / Side.SELL
    amount: float,      # в USDC (долларах), напр. 1.0
    worst_price: float = 0.99,  # защита от слиппейджа (0.0–1.0)
    tick_size: str = "0.01",
) -> dict:
    """
    Размещает маркет-ордер на Polymarket.

    Args:
        client:       ClobClient
        token_id:     ID токена рынка (yes- или no-сторона)
        side:         "yes" → покупаем yes-шары (BUY), "no" → SELL yes = BUY no
        amount:       сумма в USDC, напр. 1.0 = $1
        worst_price:  максимальная цена за шар (0–1); 0.99 = купить по рынку
        tick_size:    шаг цены рынка (обычно "0.01")

    Returns:
        dict с orderID, status и т.д.

    Raises:
        ValueError: если сторона указана неверно или API вернул ошибку
    """
    if side == "yes":
        clob_side = Side.BUY
    elif side == "no":
        clob_side = Side.BUY  # тоже BUY, но с NO token_id
    else:
        raise ValueError(f"Неверная сторона: {side!r}. Ожидается 'yes' или 'no'.")

    logger.info(
        "Polymarket order → token_id=%s side=%s amount=$%.2f worst_price=%.2f",
        token_id, side, amount, worst_price,
    )

    resp = client.create_and_post_market_order(
        order_args=MarketOrderArgs(
            token_id=token_id,
            side=clob_side,
            amount=amount,
            price=worst_price,
            order_type=OrderType.FOK,
        ),
        options=PartialCreateOrderOptions(tick_size="0.01"),  # ← это нужно
        order_type=OrderType.FOK,
    )

    logger.info(
        "Polymarket order placed ✅ | order_id=%s status=%s",
        resp.get("orderID"),
        resp.get("status"),
    )

    return resp