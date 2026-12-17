"""Pairing transfers between Max's own wallets.

Transfers are never income or expenses. Pairing them checks that each
outgoing transfer has an incoming twin in another wallet.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .quality import WARNING, QualityReport

MAX_GAP_HOURS = 72  # twin must be recorded within this time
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
            np.abs(in_uah + row.amount_uah) <= CROSS_CURRENCY_TOLERANCE * abs(row.amount_uah)
        )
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
        report.add(
            WARNING,
            "unpaired_transfer",
            f"Перекази без зустрічного переказу в іншому гаманці: {len(unpaired)}",
            hint="Перекази не рахуються ні доходом, ні витратою. Якщо це насправді оплата чи надходження - "
            "зміни тип транзакції в Spendee.",
            details=[
                f"{r.date:%d.%m.%Y} {r.wallet} {r.type} {r.amount:g} {r.currency}"
                for r in unpaired.itertuples()
            ],
        )
    report.stats["Пар переказів"] = int(out["transfer_pair"].notna().sum() // 2)
    return out
