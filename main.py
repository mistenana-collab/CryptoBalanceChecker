
import os
import secrets
import requests

from decimal import Decimal
from colorama import init, Fore, Style
from mnemonic import Mnemonic

from bip_utils import (
    Bip39SeedGenerator,
    Bip44,
    Bip44Coins,
    Bip44Changes,
)

from web3 import Web3


# ==========================================
# CONFIGURATION
# ==========================================

WALLET_COUNT = 2 ** 128
BALANCE_THRESHOLD = Decimal("40")

ETH_RPC = "https://ethereum-rpc.publicnode.com"
BNB_RPC = "https://bsc-dataseed.binance.org"

ETH_USDT = "0xdAC17F958D2ee523a2206206994597C13D831ec7"
BNB_USDT = "0x55d398326f99059fF775485246999027B3197955"

TRON_USDT = "TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t"

TRONGRID_API_KEY = os.getenv("TRONGRID_API_KEY")

HIGH_BALANCE_FILE = "/data/high_balance_wallets.txt"

init(autoreset=True)

mnemo = Mnemonic("english")


# ==========================================
# GENERATE RANDOM WALLET
# ==========================================


def generate_wallet():

    entropy = secrets.token_bytes(16)

    phrase = mnemo.to_mnemonic(entropy)

    if not mnemo.check(phrase):
        raise ValueError("Invalid BIP-39 phrase")

    return phrase


# ==========================================
# ADDRESS DERIVATION
# ==========================================

def derive_address(seed, coin):

    wallet = Bip44.FromSeed(seed, coin)

    account = (
        wallet.Purpose()
        .Coin()
        .Account(0)
        .Change(Bip44Changes.CHAIN_EXT)
        .AddressIndex(0)
    )

    return account.PublicKey().ToAddress()


# ==========================================
# ERC20 ABI
# ==========================================

ERC20_ABI = [
    {
        "constant": True,
        "inputs": [
            {"name": "account", "type": "address"}
        ],
        "name": "balanceOf",
        "outputs": [
            {"name": "", "type": "uint256"}
        ],
        "type": "function",
    },
    {
        "constant": True,
        "inputs": [],
        "name": "decimals",
        "outputs": [
            {"name": "", "type": "uint8"}
        ],
        "type": "function",
    },
]


# ==========================================
# ETHEREUM / BNB BALANCE
# ==========================================

def check_evm(rpc, address, contract_address):

    w3 = Web3(
        Web3.HTTPProvider(
            rpc,
            request_kwargs={"timeout": 30}
        )
    )

    if not w3.is_connected():
        raise ConnectionError("RPC connection failed")

    checksum = Web3.to_checksum_address(address)

    native_wei = w3.eth.get_balance(checksum)

    native_balance = Decimal(
        str(w3.from_wei(native_wei, "ether"))
    )

    contract = w3.eth.contract(
        address=Web3.to_checksum_address(contract_address),
        abi=ERC20_ABI
    )

    raw = contract.functions.balanceOf(checksum).call()

    decimals = contract.functions.decimals().call()

    usdt = Decimal(raw) / (Decimal(10) ** decimals)

    return native_balance, usdt


# ==========================================
# TRON BALANCE
# ==========================================

def check_tron(address):

    if not TRONGRID_API_KEY:
        raise ValueError("Missing TRONGRID_API_KEY")

    headers = {
        "TRON-PRO-API-KEY": TRONGRID_API_KEY,
        "Content-Type": "application/json"
    }

    response = requests.post(
        "https://api.trongrid.io/wallet/getaccount",
        headers=headers,
        json={
            "address": address,
            "visible": True
        },
        timeout=30
    )

    response.raise_for_status()

    account = response.json()

    trx = Decimal(
        str(account.get("balance", 0))
    ) / Decimal("1000000")

    from tronpy.keys import to_hex_address

    owner_hex = to_hex_address(address)

    parameter = (
        "000000000000000000000000" +
        owner_hex[-40:]
    )

    response = requests.post(
        "https://api.trongrid.io/wallet/triggerconstantcontract",
        headers=headers,
        json={
            "owner_address": address,
            "contract_address": TRON_USDT,
            "function_selector": "balanceOf(address)",
            "parameter": parameter,
            "visible": True
        },
        timeout=30
    )

    response.raise_for_status()

    result = response.json()

    if result.get("result", {}).get("result") is not True:
        raise RuntimeError("TRON USDT query failed")

    raw = int(result["constant_result"][0], 16)

    usdt = Decimal(raw) / Decimal("1000000")

    return trx, usdt


# ==========================================
# CHECK ONE WALLET
# ==========================================

def check_wallet(wallet_number):

    print("\n" + "=" * 55)
    print(f"WALLET {wallet_number}/{WALLET_COUNT}")
    print("=" * 55)

    phrase = generate_wallet()

    seed = Bip39SeedGenerator(phrase).Generate()

    eth_address = derive_address(
        seed, Bip44Coins.ETHEREUM
    )

    bnb_address = derive_address(
        seed, Bip44Coins.BINANCE_SMART_CHAIN
    )

    tron_address = derive_address(
        seed, Bip44Coins.TRON
    )

    total_usdt = Decimal("0")

    errors = []

    eth = Decimal("0")
    eth_usdt = Decimal("0")

    bnb = Decimal("0")
    bnb_usdt = Decimal("0")

    trx = Decimal("0")
    tron_usdt = Decimal("0")

    try:
        eth, eth_usdt = check_evm(
            ETH_RPC,
            eth_address,
            ETH_USDT
        )

        total_usdt += eth_usdt

    except Exception as e:
        errors.append("ETH: " + str(e))

    try:
        bnb, bnb_usdt = check_evm(
            BNB_RPC,
            bnb_address,
            BNB_USDT
        )

        total_usdt += bnb_usdt

    except Exception as e:
        errors.append("BNB: " + str(e))

    try:
        trx, tron_usdt = check_tron(tron_address)

        total_usdt += tron_usdt

    except Exception as e:
        errors.append("TRON: " + str(e))

    # Display balances without printing recovery phrases.

    print("ETH:", eth)
    print("ETH USDT:", eth_usdt)

    print("BNB:", bnb)
    print("BNB USDT:", bnb_usdt)

    print("TRX:", trx)
    print("TRON USDT:", tron_usdt)

    if total_usdt > BALANCE_THRESHOLD:

        print(
            Fore.GREEN +
            Style.BRIGHT +
            f"\nTOTAL: ${total_usdt} USDT"
        )

    else:

        print(f"\nTOTAL: ${total_usdt} USDT")

    if errors:

        print(Fore.YELLOW + "WARNING: Incomplete check")

        for error in errors:
            print(Fore.YELLOW + error)

    # Only return a qualifying public-address record.
    if total_usdt > BALANCE_THRESHOLD and not errors:

        return {
            "wallet": wallet_number,
            "eth_address": eth_address,
            "bnb_address": bnb_address,
            "tron_address": tron_address,
            "total_usdt": str(total_usdt),
            "phrase": phrase,
        }

    return None


# ==========================================
# MAIN PROGRAM
# ==========================================

def main():

    print("=" * 55)
    print("       MULTI-CHAIN WALLET BALANCE CHECKER")
    print("=" * 55)

    qualifying_wallets = []

    for number in range(1, WALLET_COUNT + 1):

        result = check_wallet(number)

        if result:

            qualifying_wallets.append(result)

    # Save only qualifying public addresses.

    with open(
        HIGH_BALANCE_FILE,
        "w",
        encoding="utf-8"
    ) as file:

        for wallet in qualifying_wallets:

            file.write(
                f"Wallet: {wallet['wallet']}\n"
                f"ETH: {wallet['eth_address']}\n"
                f"BNB: {wallet['bnb_address']}\n"
                f"TRON: {wallet['tron_address']}\n"
                f"Total USDT: {wallet['total_usdt']}\n"
                f"Phrase: {wallet['phrase']}\n"
            )

            file.write("-" * 45 + "\n")

    print("\n" + "=" * 55)
    print("FINAL SUMMARY")
    print("=" * 55)

    print("Wallets generated:", WALLET_COUNT)

    print(
        "Wallets above $40:",
        len(qualifying_wallets)
    )

    print("Saved file:", HIGH_BALANCE_FILE)

    print("=" * 55)


if __name__ == "__main__":

    try:
        main()

    except KeyboardInterrupt:
        print("\nProgram stopped.")
