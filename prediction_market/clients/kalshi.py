import os
import requests
import datetime
import base64
from urllib.parse import urlparse
from cryptography.hazmat.primitives import serialization, hashes
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives.asymmetric import padding

BASE_URL = "https://api.elections.kalshi.com/trade-api/v2"


class KalshiClient:
    def __init__(self, api_key: str, api_secret: str):
        self.api_key = api_key
        self.private_key = serialization.load_pem_private_key(
            api_secret.encode("utf-8"),
            password=None,
            backend=default_backend()
        )

    def _sign(self, timestamp, method, path):
        path_without_query = path.split("?")[0]
        message = f"{timestamp}{method}{path_without_query}".encode("utf-8")
        signature = self.private_key.sign(
            message,
            padding.PSS(
                mgf=padding.MGF1(hashes.SHA256()),
                salt_length=padding.PSS.DIGEST_LENGTH
            ),
            hashes.SHA256()
        )
        return base64.b64encode(signature).decode("utf-8")

    def get(self, path):
        timestamp = str(int(datetime.datetime.now().timestamp() * 1000))
        sign_path = urlparse(BASE_URL + path).path
        headers = {
            "KALSHI-ACCESS-KEY": self.api_key,
            "KALSHI-ACCESS-SIGNATURE": self._sign(timestamp, "GET", sign_path),
            "KALSHI-ACCESS-TIMESTAMP": timestamp,
        }
        return requests.get(BASE_URL + path, headers=headers)
    

    def post(self, path, json_data):
        timestamp = str(int(datetime.datetime.now().timestamp() * 1000))
        sign_path = urlparse(BASE_URL + path).path

        headers = {
            "Content-Type": "application/json",
            "KALSHI-ACCESS-KEY": self.api_key,
            "KALSHI-ACCESS-SIGNATURE": self._sign(timestamp, "POST", sign_path),
            "KALSHI-ACCESS-TIMESTAMP": timestamp,
        }

        return requests.post(BASE_URL + path, headers=headers, json=json_data)

    def get_balance(self) -> float:
        response = self.get("/portfolio/balance")
        return response.json()["balance"] / 100


def create_kalshi_client() -> KalshiClient:
    return KalshiClient(
        api_key=os.getenv("KALSHI_API_KEY"),
        api_secret=os.getenv("KALSHI_API_SECRET"),
    )