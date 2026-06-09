from eth_account import Account
import os
from dotenv import load_dotenv

load_dotenv()

PRIVATE_KEY = os.getenv("POLYMARKET_PRIVATE_KEY")

if not PRIVATE_KEY:
    raise Exception("❌ PRIVATE_KEY не найден в .env")

PRIVATE_KEY = PRIVATE_KEY.strip()

# если без 0x — добавим
if not PRIVATE_KEY.startswith("0x"):
    PRIVATE_KEY = "0x" + PRIVATE_KEY

try:
    account = Account.from_key(PRIVATE_KEY)
    address = account.address

    print("===================================")
    print("✅ PRIVATE KEY VALID")
    print("ADDRESS:", address)
    print("===================================")

except Exception as e:
    print("❌ ОШИБКА:")
    print(e)