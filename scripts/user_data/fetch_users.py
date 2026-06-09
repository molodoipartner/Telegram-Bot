import json
import os
from pathlib import Path

import requests
from dotenv import load_dotenv


load_dotenv()
DATA_FILE = Path(__file__).resolve().parent / "data" / "users.json"


def fetch_users():
    url = os.getenv("USER_DATA_URL", "https://telegram-bot-41j5.onrender.com/users")
    headers = {
        "X-API-KEY": os.getenv("USER_DATA_API_KEY", "SECRET123"),
    }

    response = requests.get(url, headers=headers, timeout=30)
    response.raise_for_status()

    DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
    DATA_FILE.write_text(
        json.dumps(response.json(), ensure_ascii=False, indent=4),
        encoding="utf-8",
    )
    print(f"User data saved to {DATA_FILE}")


if __name__ == "__main__":
    fetch_users()
