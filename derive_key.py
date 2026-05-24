from eth_account import Account

# ⚠️ ВАЖНО: вставь сюда свои 12 слов (через пробел)
MNEMONIC = "toss machine convince example all ridge quote between enhance place love tourist"

# включаем поддержку HD-кошельков
Account.enable_unaudited_hdwallet_features()

# стандартный путь для Ethereum (как в Trust Wallet / MetaMask)
account = Account.from_mnemonic(MNEMONIC)

print("===================================")
print("PRIVATE KEY:")
print(account.key.hex())

print("\nADDRESS:")
print(account.address)
print("===================================")