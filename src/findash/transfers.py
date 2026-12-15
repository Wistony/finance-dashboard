"""Pairing transfers between Max's own wallets.

Transfers are never income or expenses. Pairing them checks that each
outgoing transfer has an incoming twin in another wallet, and lets us
measure how much a currency exchange cost compared with the NBU rate.
"""

from __future__ import annotations

import numpy as np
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
    incoming = out[out["type"] == "Incoming Transfer"].sort_index()
    # Plain arrays: one pass over the incoming legs per outgoing transfer, no DataFrame copies.
    in_index = incoming.index.to_numpy()
    in_wallet = incoming["wallet"].to_numpy()
    in_currency = incoming["currency"].to_numpy()
    in_amount = incoming["amount"].to_numpy(dtype=float)
    in_uah = incoming["amount_uah"].to_numpy(dtype=float)
    in_time = pd.DatetimeIndex(incoming["timestamp_utc"]).as_unit("ns").asi8  # nanoseconds, UTC
    free = np.ones(len(incoming), dtype=bool)

    pair, counterparty = {}, {}
    for idx, row in zip(outgoing.index, outgoing.itertuples(index=False)):
        gap = np.abs(in_time - row.timestamp_utc.as_unit("ns").value) / 1e9 / 3600
        same = (in_currency == row.currency) & (np.abs(in_amount + row.amount) < 0.005)
        cross = (in_currency != row.currency) & (
            np.abs(in_uah + row.amount_uah) <= CROSS_CURRENCY_TOLERANCE * abs(row.amount_uah))
        ok = free & (in_wallet != row.wallet) & (same | cross) & (gap <= MAX_GAP_HOURS)
        if not ok.any():
            continue
        pos = np.flatnonzero(ok)[np.argmin(gap[ok])]  # closest in time; on a tie the first one
        free[pos] = False
        twin = in_index[pos]
        pair[idx] = pair[twin] = row.id
        counterparty[idx], counterparty[twin] = in_wallet[pos], row.wallet
    if pair:
        out.loc[list(pair), "transfer_pair"] = list(pair.values())
        out.loc[list(counterparty), "transfer_counterparty"] = list(counterparty.values())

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
