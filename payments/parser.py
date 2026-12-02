"""bKash / Nagad / Rocket SMS parser।

গুরুত্বপূর্ণ: ফরম্যাট সময়ে সময়ে বদলায়। নিজের নাম্বারে আসা আসল SMS দিয়ে টেস্ট করুন
(Admin → Sms logs-এ parsed=False SMS গুলো দেখলেই বুঝবেন কোনটা মিলছে না)।
নতুন ফরম্যাট এলে শুধু নিচের লিস্টে regex যোগ করলেই হবে।
"""
import re
from decimal import Decimal, InvalidOperation

SENDER_MAP = {
    "bkash": "bkash",
    "nagad": "nagad",
    "16216": "rocket",
    "rocket": "rocket",
}

_FLAGS = re.I | re.S
_AMT = r"Tk\.?\s*([\d,]+(?:\.\d+)?)"

RULES = {
    "bkash": {
        "incoming": re.compile(r"received|cash\s*in", _FLAGS),
        "amount": [re.compile(r"(?:received|cash\s*in)\s+" + _AMT, _FLAGS)],
        "number": [re.compile(r"from\s+(\+?\d{10,14})", _FLAGS)],
        "trx": [re.compile(r"Trx\s*ID[:\s]+([A-Z0-9]{6,})", _FLAGS)],
    },
    "nagad": {
        "incoming": re.compile(r"received|cash\s*in", _FLAGS),
        "amount": [re.compile(r"Amount[:\s]+" + _AMT, _FLAGS), re.compile(r"received\s+" + _AMT, _FLAGS)],
        "number": [re.compile(r"Sender[:\s]+(\+?\d{10,14})", _FLAGS), re.compile(r"from\s+(\+?\d{10,14})", _FLAGS)],
        "trx": [re.compile(r"(?:Txn|Trx)\s*ID[:\s]+([A-Z0-9]{6,})", _FLAGS)],
    },
    "rocket": {
        "incoming": re.compile(r"received|cash\s*in", _FLAGS),
        "amount": [re.compile(_AMT + r"\s+received", _FLAGS), re.compile(r"received\s+" + _AMT, _FLAGS)],
        "number": [re.compile(r"from\s+(?:A/C[:\s]*)?(\+?\d{10,14})", _FLAGS)],
        "trx": [re.compile(r"Txn\s*Id[:\s]+([A-Z0-9]{6,})", _FLAGS)],
    },
}


def normalize_number(num: str) -> str:
    """01XXXXXXXXX ফরম্যাটে আনে (+880 / 880 বাদ দিয়ে)।"""
    digits = re.sub(r"\D", "", num or "")
    if digits.startswith("880"):
        digits = digits[2:]
    return digits[-11:] if len(digits) >= 11 else digits


def method_from_sender(sender: str):
    return SENDER_MAP.get((sender or "").strip().lower())


def _first(patterns, text):
    for p in patterns:
        m = p.search(text)
        if m:
            return m.group(1)
    return None


def parse_sms(sender: str, body: str):
    """(method, amount, sender_number, trx_id) অথবা None।"""
    method = method_from_sender(sender)
    if not method or not body:
        return None
    rules = RULES[method]
    if not rules["incoming"].search(body):
        return None
    amount_s = _first(rules["amount"], body)
    trx = _first(rules["trx"], body)
    if not amount_s or not trx:
        return None
    try:
        amount = Decimal(amount_s.replace(",", ""))
    except InvalidOperation:
        return None
    number = normalize_number(_first(rules["number"], body) or "")
    return method, amount, number, trx.upper()
