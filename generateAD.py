from eth_account import Account
from mnemonic import Mnemonic

# Включаем поддержку mnemonic
Account.enable_unaudited_hdwallet_features()

def create_wallet():
    # 1. Генерация seed-фразы (mnemonic)
    mnemo = Mnemonic("english")
    mnemonic = mnemo.generate(strength=128)

    # 2. Создание аккаунта из mnemonic
    account = Account.from_mnemonic(mnemonic)

    # 3. Получаем данные
    address = account.address
    private_key = account.key.hex()

    print("\n=== NEW WALLET ===")
    print(f"Mnemonic:      {mnemonic}")
    print(f"Address:       {address}")
    print(f"Private Key:   {private_key}")
    print("==================\n")

    return mnemonic, address, private_key


if __name__ == "__main__":
    create_wallet()