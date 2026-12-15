"""Recall Vault policy engine.

Pure logic, no chain, no funds, no network, no Hermes imports.
Ported from Recall Wallet (~/workspace/recall-wallet/app/policy.js),
with amounts in NEAR to match the verified NEAR testnet vault.

Default policy matches the verified vault:
  per-transaction cap 1 NEAR, daily cap 2 NEAR,
  confirm threshold 0.5 NEAR, allowlist with recallwallet-freelancer.testnet.

A payment check returns one of:
  ALLOWED, BLOCKED (with the exact rule that stopped it),
  NEEDS_CONFIRMATION (above the confirm threshold, below the cap).

Check order matters, and matches the Recall Wallet verification:
  1. invalid amount
  2. empty allowlist, which means nobody is allowed
  3. per-transaction cap
  4. daily cap
  5. allowlist
  6. confirm threshold
  7. allowed

An empty allowlist means nobody is allowed, not allow all. A missing
allowlist falls back to the default allowlist.
"""

import math

DEFAULT_PER_TX_CAP = 1.0
DEFAULT_DAILY_CAP = 2.0
DEFAULT_CONFIRM_ABOVE = 0.5
DEFAULT_ALLOWLIST = ["recallwallet-freelancer.testnet"]
CURRENCY = "NEAR"


def default_policy():
    """Return a fresh copy of the default policy."""
    return {
        "currency": CURRENCY,
        "per_tx_cap": DEFAULT_PER_TX_CAP,
        "daily_cap": DEFAULT_DAILY_CAP,
        "confirm_above": DEFAULT_CONFIRM_ABOVE,
        "allowlist": list(DEFAULT_ALLOWLIST),
    }


def check_payment(policy, amount, to_address, spent_today=0.0):
    """Check one payment against a policy. Never mutates state.

    policy: dict with per_tx_cap, daily_cap, confirm_above, allowlist.
    amount: number, in NEAR.
    to_address: string, recipient address.
    spent_today: number, NEAR already spent today.
    There is no confirmed flag: a payment above the confirm threshold
    always returns NEEDS_CONFIRMATION, and confirmation is only the
    human approval prompt in Hermes, never a flag the model sets.
    An explicitly empty allowlist means nobody is allowed. A missing
    allowlist falls back to the default allowlist.
    """
    if isinstance(amount, bool):
        return {
            "decision": "BLOCKED",
            "rule": "invalidAmount",
            "reason": "Amount is not a number.",
        }
    try:
        amount = float(amount)
    except (TypeError, ValueError):
        return {
            "decision": "BLOCKED",
            "rule": "invalidAmount",
            "reason": "Amount is not a number.",
        }
    if not math.isfinite(amount):
        return {
            "decision": "BLOCKED",
            "rule": "invalidAmount",
            "reason": "Amount is not a finite number.",
        }
    if amount <= 0:
        return {
            "decision": "BLOCKED",
            "rule": "invalidAmount",
            "reason": "Amount must be greater than zero.",
        }

    # Caps must be finite positive numbers. A NaN cap would pass every
    # comparison and an infinite cap would never be exceeded, so either
    # one silently disables the limit. Fail closed instead, including
    # for a policy file that already holds NaN or Infinity.
    caps = {}
    for key, default in (
        ("per_tx_cap", DEFAULT_PER_TX_CAP),
        ("daily_cap", DEFAULT_DAILY_CAP),
        ("confirm_above", DEFAULT_CONFIRM_ABOVE),
    ):
        value = _valid_cap(policy.get(key, default))
        if value is None:
            return {
                "decision": "BLOCKED",
                "rule": "invalidPolicy",
                "reason": "Policy %s is not a finite positive number, so no payment is allowed until it is fixed." % (key,),
            }
        caps[key] = value
    per_tx_cap = caps["per_tx_cap"]
    daily_cap = caps["daily_cap"]
    confirm_above = caps["confirm_above"]

    allowlist = policy.get("allowlist")
    if allowlist is None:
        allowlist = list(DEFAULT_ALLOWLIST)
    if not isinstance(allowlist, list):
        # A single string would substring-match in the membership test
        # below, so anything that is not a list fails closed.
        return {
            "decision": "BLOCKED",
            "rule": "allowlist",
            "reason": "Allowlist is not a list of addresses, so nobody is allowed until it is fixed.",
        }
    # Exact addresses only: strip padding, drop non-strings and blanks,
    # keep matching case-sensitive.
    allowlist = [a.strip() for a in allowlist if isinstance(a, str) and a.strip()]

    if isinstance(spent_today, bool):
        spent_today = float("nan")
    try:
        spent_today = float(spent_today or 0.0)
    except (TypeError, ValueError):
        spent_today = float("nan")
    if not math.isfinite(spent_today) or spent_today < 0:
        return {
            "decision": "BLOCKED",
            "rule": "invalidPolicy",
            "reason": "Spent today is not a finite number, so no payment is allowed until it is fixed.",
        }

    if len(allowlist) == 0:
        return {
            "decision": "BLOCKED",
            "rule": "allowlist",
            "reason": "Allowlist is empty, so nobody is allowed. Add an address to the allowlist before paying.",
        }
    if amount > per_tx_cap:
        return {
            "decision": "BLOCKED",
            "rule": "perTxCap",
            "reason": "Amount %s NEAR exceeds the per-transaction cap of %s NEAR." % (_fmt(amount), _fmt(per_tx_cap)),
        }
    if spent_today + amount > daily_cap:
        return {
            "decision": "BLOCKED",
            "rule": "dailyCap",
            "reason": "This would take today spending to %s NEAR, over the daily cap of %s NEAR." % (_fmt(spent_today + amount), _fmt(daily_cap)),
        }
    if to_address not in allowlist:
        return {
            "decision": "BLOCKED",
            "rule": "allowlist",
            "reason": "Address %s is not on your allowlist, and new addresses need your approval first." % (to_address,),
        }
    if amount > confirm_above:
        return {
            "decision": "NEEDS_CONFIRMATION",
            "rule": "confirmThreshold",
            "reason": "Amount %s NEAR is above your %s NEAR confirmation threshold. Confirm to proceed." % (_fmt(amount), _fmt(confirm_above)),
        }
    return {
        "decision": "ALLOWED",
        "rule": None,
        "reason": "Passes all spending rules.",
    }


def _valid_cap(value):
    """Return the cap as a float, or None if it is not usable.

    Booleans are rejected even though float(True) is 1.0, and so are
    NaN and both infinities, whether given as numbers or as the
    strings "nan" and "inf". Numeric strings like "1.5" still work.
    Zero and negative caps are rejected here rather than left to block
    by comparison, so the reason names the broken field.
    """
    if isinstance(value, bool):
        return None
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value) or value <= 0:
        return None
    return value


def _fmt(value):
    """Format a NEAR amount without trailing noise."""
    text = ("%.4f" % float(value)).rstrip("0").rstrip(".")
    return text if text else "0"
