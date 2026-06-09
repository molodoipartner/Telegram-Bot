from py_clob_client.client import ClobClient
import os
from dotenv import load_dotenv
import requests





print(requests.get("https://api.ipify.org").text)



load_dotenv()

PRIVATE_KEY = os.getenv("POLYMARKET_PRIVATE_KEY")
SIGNATURE_TYPE = int(os.getenv("POLYMARKET_SIGNATURE_TYPE", "1"))
CLOB_HOST = "https://clob.polymarket.com"
CHAIN_ID = 137  # Polygon

from eth_account import Account

acct = Account.from_key(PRIVATE_KEY)
print("Wallet address:", acct.address)



def create_client():


    s = requests.Session()
    s.headers.update({
        "User-Agent": "Mozilla/5.0",
    })

    s.get("https://polymarket.com")
    s.get("https://clob.polymarket.com")

    client = ClobClient(
        host=CLOB_HOST,
        key=PRIVATE_KEY,
        chain_id=CHAIN_ID,
        signature_type=0   # обязательно
    )
    api_creds = client.create_or_derive_api_creds()
    client.set_api_creds(api_creds)
    print("✅ ClobClient создан")
    return client


client = create_client()
