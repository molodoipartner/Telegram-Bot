import os

from dotenv import load_dotenv
from eth_account import Account


load_dotenv()
Account.enable_unaudited_hdwallet_features()


def main():
    mnemonic = os.getenv("WALLET_MNEMONIC")
    if not mnemonic:
        raise RuntimeError("WALLET_MNEMONIC is not set in .env")

    account = Account.from_mnemonic(mnemonic)
    print("Address:", account.address)
    print("Private key:", account.key.hex())


if __name__ == "__main__":
    main()
