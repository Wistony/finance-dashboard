"""Labels as a separate layer over transactions, next to categories (not inside them).

- Labels of type ``hidden`` in labels.csv are dropped everywhere, as if Spendee had no such label.
- Every transaction gets ``label_names``: a tuple of the display names of its labels (the ``name``
  column of labels.csv, or the label itself). Labels with the same name count as one, as on the Labels page.
  The label filter and the label picker work with these names.
- A label of type ``merchant`` names the shop: its transactions get that name as the merchant, so they
  show up in the top merchants even when the bank sees only a card transfer.
"""

from __future__ import annotations

import pandas as pd

HIDDEN = "hidden"
# Labels that mark one trip, event or subscription payment: they have their own blocks on the Labels page.
GROUP_TYPES = ("trip", "event", "subscription")


def display_names(dictionary: pd.DataFrame) -> dict[str, str]:
    """label -> name shown on the dashboard (the label itself when the name is empty)."""
    if dictionary.empty:
        return {}
    names = dictionary["name"].where(
        dictionary["name"].astype(str).str.strip() != "", dictionary["label"]
    )
    return dict(zip(dictionary["label"], names.astype(str).str.strip()))


def drop_hidden(labels: pd.DataFrame, dictionary: pd.DataFrame) -> pd.DataFrame:
    hidden = set(dictionary.loc[dictionary["type"] == HIDDEN, "label"])
    return labels[~labels["label"].isin(hidden)].reset_index(drop=True) if hidden else labels


def attach_label_names(
    tx: pd.DataFrame, labels: pd.DataFrame, dictionary: pd.DataFrame
) -> pd.DataFrame:
    """Add ``label_names`` (sorted tuple, empty when the transaction has no label)."""
    names = display_names(dictionary)
    named = labels.assign(name=labels["label"].map(names).fillna(labels["label"]))
    per_id = named.groupby("id")["name"].agg(lambda s: tuple(sorted(set(s))))
    out = tx.copy()
    out["label_names"] = out["id"].map(per_id)
    out["label_names"] = out["label_names"].apply(lambda v: v if isinstance(v, tuple) else ())
    return out


def apply_merchant_labels(
    tx: pd.DataFrame, labels: pd.DataFrame, dictionary: pd.DataFrame
) -> pd.DataFrame:
    """Transactions with a ``merchant`` label take the label's name as their merchant."""
    shops = dictionary[dictionary["type"] == "merchant"]
    if shops.empty or labels.empty:
        return tx
    names = display_names(shops)
    hit = labels[labels["label"].isin(names)].drop_duplicates("id")
    if hit.empty:
        return tx
    out = tx.copy()
    for col in ("merchant", "merchant_name"):
        if col not in out:
            out[col] = pd.Series(pd.NA, index=out.index, dtype=object)
    by_id = dict(zip(hit["id"], hit["label"].map(names)))
    mask = out["id"].isin(by_id)
    shop = out.loc[mask, "id"].map(by_id)
    out.loc[mask, "merchant_name"] = shop
    # Cash purchases have no bank merchant: the label is the only one there is.
    out.loc[mask & out["merchant"].isna(), "merchant"] = shop
    return out


def matches(label_names: pd.Series, wanted) -> pd.Series:
    """Rows having at least one of the wanted label names."""
    want = set(wanted)
    return label_names.apply(
        lambda names: bool(want.intersection(names)) if isinstance(names, tuple) else False
    )
