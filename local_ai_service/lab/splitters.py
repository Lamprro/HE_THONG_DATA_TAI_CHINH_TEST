"""Time splitters (same three strategies as financial-ai-service) with mandatory leakage guards.

Every strategy returns, for one test origin, the boolean mask of training rows. A row may train a model for origin
`o` only if its label was already known: `label_available_at < boundary` and `target_end < boundary`, where
`boundary = o - embargo_months`. Defaults reproduce rank-v3 exactly (embargo 1 month for monthly data, 0 for
quarterly data, expanding window).

  walk_forward   expanding window: all known rows before the origin.
  rolling_window only known rows whose origin (cutoff) is within the last `window_months` months.
  single_split   one fixed training set: rows known at `split_date`; every later origin is scored by the same fit.
"""
import pandas as pd

STRATEGIES = ("walk_forward", "rolling_window", "single_split")
DEFAULTS = {
    "walk_forward": dict(embargo_months=None, min_train_rows=80),
    "rolling_window": dict(embargo_months=None, min_train_rows=80, window_months=36),
    "single_split": dict(embargo_months=None, min_train_rows=80, split_date=None),
}


def normalize(split, frequency):
    split = dict(split or {})
    strategy = split.get("strategy", "walk_forward")
    if strategy not in STRATEGIES:
        raise ValueError(f"UNKNOWN_SPLIT_STRATEGY {strategy}")
    params = {**DEFAULTS[strategy], **(split.get("parameters") or {})}
    unknown = set(params) - set(DEFAULTS[strategy])
    if unknown:
        raise ValueError(f"UNKNOWN_SPLIT_PARAMETERS {sorted(unknown)}")
    if params["embargo_months"] is None:
        params["embargo_months"] = 1 if frequency == "month" else 0
    if int(params["embargo_months"]) < 0 or int(params["min_train_rows"]) < 1:
        raise ValueError("INVALID_SPLIT_PARAMETERS")
    if strategy == "rolling_window" and int(params["window_months"]) < 3:
        raise ValueError("WINDOW_TOO_SHORT")
    if strategy == "single_split" and not params["split_date"]:
        raise ValueError("SPLIT_DATE_REQUIRED")
    return dict(strategy=strategy, parameters=params)


def known(panel, boundary):
    return panel.label_available_at.lt(boundary) & panel.target_end.lt(boundary)


def train_mask(panel, origin, split):
    p = split["parameters"]
    origin = pd.Timestamp(origin)
    boundary = origin - pd.DateOffset(months=int(p["embargo_months"])) if p["embargo_months"] else origin
    if split["strategy"] == "single_split":
        fixed = pd.Timestamp(p["split_date"])
        if origin < fixed:
            return None  # origins before the split point are not scored
        boundary = min(boundary, fixed)
    mask = known(panel, boundary)
    if split["strategy"] == "rolling_window":
        mask &= panel.cutoff.ge(origin - pd.DateOffset(months=int(p["window_months"])))
    return mask


def folds(panel, origins, split, y):
    """(origin, train_index, test_index) for origins with enough history and both classes present."""
    out = []
    for origin in origins:
        mask = train_mask(panel, origin, split)
        if mask is None:
            continue
        tr = mask.to_numpy().nonzero()[0]
        te = panel.cutoff.eq(origin).to_numpy().nonzero()[0]
        if len(tr) >= int(split["parameters"]["min_train_rows"]) and panel[y].iloc[tr].nunique() == 2 \
                and panel[y].iloc[te].nunique() == 2:
            out.append((origin, tr, te))
    return out
