# Prediction market volatility analysis.

import json
from pathlib import Path
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd


# ============================================================
# SETTINGS
# ============================================================

VOLATILITY_WINDOW = 2


# ============================================================
# VOLATILITY FUNCTION
# ============================================================

def calculate_volatility(opens: pd.Series) -> float:
    """
    Average percentage movement per minute
    based only on OPEN prices.

    Считает:
    среднее абсолютное изменение цены между свечами.
    """

    # Процентные изменения
    returns = opens.pct_change()

    # Берём абсолютные значения
    absolute_returns = returns.abs()

    # Среднее изменение
    average_move = absolute_returns.mean()

    if pd.isna(average_move):
        return None

    return float(average_move)

def plot_volatility_distribution(results):

    volatilities = [
        obj["volatility_index"]
        for obj in results
    ]

    plt.figure(figsize=(12, 6))

    plt.hist(
        volatilities,
        bins=100,
    )

    plt.xlabel("Volatility Index")
    plt.ylabel("Count")

    plt.title("Volatility Distribution")

    plt.grid(True)

    plt.show()


# ============================================================
# MAIN FUNCTION
# ============================================================

def function():

    # ============================================================
    # PATHS
    # ============================================================

    current_dir = Path(__file__).resolve().parent

    csv_path = current_dir / "data" / "ETHUSDT_1m.csv"
    results_path = current_dir / "data" / "results.json"

    # ============================================================
    # LOAD CSV
    # ============================================================

    df = pd.read_csv(csv_path)

    df["time"] = pd.to_datetime(df["time"])

    # ============================================================
    # CREATE 15M INTERVALS
    # ============================================================

    results = []

    max_volatility = 0

    grouped = df.groupby(df["time"].dt.floor("15min"))

    for interval_start, group in grouped:

        # ========================================================
        # BASIC CHECKS
        # ========================================================

        if group.empty:
            continue

        # ========================================================
        # VOLATILITY HISTORY
        # ========================================================

        first_row_index = group.index[0]

        history_start = first_row_index - VOLATILITY_WINDOW

        # Если недостаточно истории
        if history_start < 0:
            continue

        history_df = df.iloc[
            history_start:first_row_index
        ]

        if len(history_df) < VOLATILITY_WINDOW:
            continue

        # ========================================================
        # CALCULATE VOLATILITY
        # ========================================================
        print("\n\nHistory df:", history_df["open"])
        print("Time:", interval_start) 
        volatility = calculate_volatility(
            history_df["open"]
        )

        # Если volatility не посчиталась
        if volatility is None:
            continue

        # Максимальная volatility
        if volatility > max_volatility:
            max_volatility = volatility

        # ========================================================
        # INTERVAL DATA
        # ========================================================

        interval_end = interval_start + pd.Timedelta(minutes=15)

        open_price = float(group.iloc[0]["open"])

        close_price = float(group.iloc[-1]["close"])

        # ========================================================
        # OBJECT
        # ========================================================

        obj = {
            "start_time": interval_start.strftime(
                "%Y-%m-%d %H:%M:%S"
            ),

            "end_time": interval_end.strftime(
                "%Y-%m-%d %H:%M:%S"
            ),

            "open_price": open_price,

            "close_price": close_price,

            "volatility_index": volatility,
        }

        results.append(obj)

    # ============================================================
    # SAVE JSON
    # ============================================================

    with open(results_path, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=4, ensure_ascii=False)

    # ============================================================
    # PRINT STATS
    # ============================================================

    print(f"Saved {len(results)} intervals")

    print(f"Max volatility: {max_volatility}")
    plot_volatility_distribution(results)
