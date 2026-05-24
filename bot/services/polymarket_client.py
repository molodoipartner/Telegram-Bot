# bot/services/polymarket_client.py

import os
from dotenv import load_dotenv
from py_clob_client_v2 import ApiCreds, ClobClient

load_dotenv()

def create_client() -> ClobClient:
    client = ClobClient(
        host="https://clob.polymarket.com",
        chain_id=137,
        key=os.getenv("PRIVATE_KEY"),
        creds=ApiCreds(
            api_key=os.getenv("API_KEY"),
            api_secret=os.getenv("API_SECRET"),
            api_passphrase=os.getenv("API_PASSPHRASE"),
        ),
        signature_type=1,
        funder=os.getenv("PROXY_ADDRESS"),
    )
    return client