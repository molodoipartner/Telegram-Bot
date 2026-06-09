import json
import os
from pathlib import Path

import requests
from dotenv import load_dotenv


load_dotenv()
DATA_FILE = Path(__file__).resolve().parent / "data" / "users.json"


def send_users():
    url = os.getenv("USER_DATA_URL", "https://telegram-bot-41j5.onrender.com/users")
    headers = {
        "X-API-KEY": os.getenv("USER_DATA_API_KEY", "SECRET123"),
    }
    data = json.loads(DATA_FILE.read_text(encoding="utf-8"))

    response = requests.post(url, json=data, headers=headers, timeout=30)
    response.raise_for_status()
    print("User data uploaded successfully")


if __name__ == "__main__":
    send_users()
