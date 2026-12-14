"""Pairing transfers between Max's own wallets.

Transfers are never income or expenses. Pairing them checks that each
outgoing transfer has an incoming twin in another wallet, and lets us
measure how much a currency exchange cost compared with the NBU rate.
"""

from __future__ import annotations

import pandas as pd

from .quality import WARNING, QualityReport

MAX_GAP_HOURS = 72          # twin must be recorded within this time
CROSS_CURRENCY_TOLERANCE = 0.05  # 5 % difference in UAH value allowed for exchanges


def pair_transfers(df: pd.DataFrame, report: QualityReport) -> pd.DataFrame:
    """Add transfer_pair (shared id of the two legs) and transfer_counterparty (other wallet).

    Same currency: amounts must match exactly. Different currencies: UAH values
    (by NBU rate) must be within 5 %. Among candidates, the closest in time wins.
    """
    out = df.copy()
    out["transfer_pair"] = pd.NA
    out["transfer_counterparty"] = pd.NA

    outgoing = out[out["type"] == "Outgoing Transfer"].sort_values("timestamp_utc")
    incoming = out[out["type"] == "Incoming Transfer"]
    free = set(incoming.index)

    for idx, row in outgoing.iterrows():
        cand = incoming.loc[sorted(free)] if free else incoming.iloc[0:0]
        cand = cand[cand["wallet"] != row["wallet"]]
        gap = (cand["timestamp_utc"] - row["timestamp_utc"]).abs().dt.total_seconds() / 3600
        same = (cand["currency"] == row["currency"]) & ((cand["amount"] + row["amount"]).abs() < 0.005)
        cross = (cand["currency"] != row["currency"]) & (
            (cand["amount_uah"] + row["amount_uah"]).abs() <= CROSS_CURRENCY_TOLERANCE * abs(row["amount_uah"])
        )
        ok = (same | cross) & (gap <= MAX_GAP_HOURS)
        if not ok.any():
            continue
        twin = gap[ok].idxmin()
        free.discard(twin)
        out.loc[[idx, twin], "transfer_pair"] = row["id"]
        out.loc[idx, "transfer_counterparty"] = out.loc[twin, "wallet"]
        out.loc[twin, "transfer_counterparty"] = row["wallet"]

    unpaired = out[out["is_transfer"] & out["transfer_pair"].isna()]
    if len(unpaired):
        report.add(WARNING, "unpaired_transfer",
                   f"Переказ без пари в іншому гаманці: {len(unpaired)}. Перевір, чи це справді переказ між своїми гаманцями",
                   [f"{r.date:%d.%m.%Y} {r.wallet} {r.type} {r.amount:g} {r.currency}" for r in unpaired.itertuples()])
    report.stats["Пар переказів"] = int(out["transfer_pair"].notna().sum() // 2)
    return out


def exchange_costs(df: pd.DataFrame) -> pd.DataFrame:
    """One row per currency exchange: how many UAH were lost (negative) or gained vs NBU."""
    legs = df[df["transfer_pair"].notna()]
    rows = []
    for pair, grp in legs.groupby("transfer_pair"):
        if grp["currency"].nunique() < 2:
            continue
        out_leg = grp[grp["type"] == "Outgoing Transfer"].iloc[0]
        in_leg = grp[grp["type"] == "Incoming Transfer"].iloc[0]
        rows.append({
            "transfer_pair": pair,
            "date": out_leg["date"],
            "from_wallet": out_leg["wallet"],
            "to_wallet": in_leg["wallet"],
            "sent": -out_leg["amount"],
            "sent_currency": out_leg["currency"],
            "received": in_leg["amount"],
            "received_currency": in_leg["currency"],
            "result_uah": in_leg["amount_uah"] + out_leg["amount_uah"],
            "result_usd": in_leg["amount_usd"] + out_leg["amount_usd"],
        })
    return pd.DataFrame(rows)
