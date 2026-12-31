"""Experiment engine: dataset + locked config -> tuned challengers, baselines, gate and selection.

Mirrors rank-v3 `run_variant` (vendor/train_rank.py) step by step; the only generalisation is the configurable
splitter. With the default config (`default_config`) results are identical to rank-v3 (tests/test_parity.py).

Model selection only ever looks at the DEVELOPMENT period. The retrospective period is reported, never used to choose.
"""
import hashlib
import json
from copy import deepcopy

import joblib
import numpy as np
import pandas as pd
from scipy.stats import spearmanr
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import GridSearchCV
from threadpoolctl import threadpool_limits

from . import splitters, store
from .data_pipeline import vendor

BASELINES = list(vendor.BASELINES)  # MAJORITY, MOM2_FIXED, MOM120_RANK, FACTOR_COMPOSITE
MARKET_FEATURES = list(vendor.RANK)
FINANCIAL_FEATURES = [n + "_rk" for n in vendor.CASE_B_FEATURES]
RAW_FEATURES = list(vendor.RAW)
FEATURE_SETS = {"market_rank": MARKET_FEATURES, "market_financial_rank": MARKET_FEATURES + FINANCIAL_FEATURES,
                "market_raw": RAW_FEATURES}


def algorithms():
    """Same estimators and grids as rank-v3. Grids can be overridden per experiment."""
    return {
        "Logistic": (LogisticRegression(class_weight="balanced", max_iter=2000), {"model__C": [.01, .1, 1]}),
        "HistGB": (HistGradientBoostingClassifier(learning_rate=.03, max_iter=100, l2_regularization=1,
                                                  early_stopping=False, random_state=47),
                   {"model__max_depth": [2, 3], "model__min_samples_leaf": [40, 80]}),
        "RandomForest": (RandomForestClassifier(n_estimators=120, class_weight="balanced", random_state=47, n_jobs=1),
                         {"model__max_depth": [3, 4], "model__min_samples_leaf": [20, 40]}),
    }


def default_config(frequency="quarter", feature_set="market_rank", target="label_relative"):
    return dict(protocol="rank-v3-lab", target=target, feature_set=feature_set,
                algorithms={name: None for name in algorithms()}, baselines=list(BASELINES),
                split=dict(strategy="walk_forward", parameters={}),
                development_end="2024-06-30", retrospective_start="2025-01-01", retrospective_end=None,
                min_cohort_fraction=.9, gate=dict(vendor.GATE), workers=2, frequency=frequency)


def validate_config(config, frequency):
    cfg = {**default_config(frequency), **deepcopy(config)}
    cfg["frequency"] = frequency
    if cfg["target"] not in ("label_relative", "label_absolute"):
        raise ValueError("TARGET")
    if cfg["feature_set"] not in FEATURE_SETS:
        raise ValueError("FEATURE_SET")
    registry = algorithms()
    unknown = set(cfg["algorithms"]) - set(registry)
    if unknown or not cfg["algorithms"]:
        raise ValueError(f"ALGORITHMS {sorted(unknown)}")
    for name, grid in cfg["algorithms"].items():
        if grid:
            allowed = {"model__" + k for k in registry[name][0].get_params()}
            bad = set(grid) - allowed
            if bad:
                raise ValueError(f"{name} unsupported parameters {sorted(bad)}")
            if not all(isinstance(v, list) and v for v in grid.values()):
                raise ValueError(f"{name} grid values must be non-empty lists")
    if set(cfg["baselines"]) - set(BASELINES) or not cfg["baselines"]:
        raise ValueError("BASELINES")
    if not 0 < float(cfg["min_cohort_fraction"]) <= 1:
        raise ValueError("MIN_COHORT_FRACTION")
    cfg["split"] = splitters.normalize(cfg["split"], frequency)
    if set(cfg["gate"]) != set(vendor.GATE):
        raise ValueError("GATE_KEYS")
    return cfg


def config_hash(cfg):
    return hashlib.sha256(json.dumps(cfg, sort_keys=True, default=str).encode()).hexdigest()


def scored_origins(panel, origins, fraction):
    sizes = panel.groupby("cutoff").ticker.nunique()
    floor = fraction * sizes.max()
    return [o for o in origins if sizes.get(o, 0) >= floor]


def fit_model(name, params, train, features, y):
    model = vendor.estimator(features, algorithms()[name][0]).set_params(**params)
    return model.fit(train[features], train[y])


def score(method, train, test, y, features, params):
    if method in BASELINES:
        return vendor.scores(method, train, test, y, features, {})
    return fit_model(method, params, train, features, y).predict_proba(test[features])[:, 1], .5


def predict_origins(panel, origins, methods, y, features, split, params, audit, stage,
                    cancelled=None, deadline=None):
    out = {m: [] for m in methods}
    for origin, tr, te in splitters.folds(panel, origins, split, y):
        store.check_interrupt(cancelled, deadline)
        train, test = panel.iloc[tr], panel.iloc[te]
        audit.append(dict(stage=stage, cutoff=str(pd.Timestamp(origin).date()), rows=len(train), test_rows=len(test),
                          train_start=str(train.cutoff.min().date()), train_end=str(train.cutoff.max().date()),
                          max_label=str(train.label_available_at.max().date())))
        for m in methods:
            s, boundary = score(m, train, test, y, features, params.get(m, {}))
            p = test[["sample_id", "cutoff", "ticker", "actual_return"]].copy()
            p["y"], p["score"], p["decision"] = test[y].to_numpy(), s, (s > boundary).astype(int)
            out[m].append(p)
    return {m: pd.concat(v, ignore_index=True) for m, v in out.items() if v}


def yearly_ic(frames):
    table = {}
    for m, f in frames.items():
        ic = {}
        for origin, g in f.groupby("cutoff"):
            if g.score.nunique() > 1 and g.actual_return.nunique() > 1:
                ic.setdefault(str(pd.Timestamp(origin).year), []).append(spearmanr(g.score, g.actual_return).statistic)
        table[m] = {yr: round(float(np.mean(v)), 4) for yr, v in sorted(ic.items())}
    return table


def run(panel, frequency, config, folder, log=print, cancelled=None, deadline=None):
    store.check_interrupt(cancelled, deadline)
    cfg = validate_config(config, frequency)
    y, features, monthly = cfg["target"], FEATURE_SETS[cfg["feature_set"]], frequency == "month"
    split = cfg["split"]
    labeled = panel[panel[y].notna()].reset_index(drop=True)
    dev_end = pd.Timestamp(cfg["development_end"])
    dev = labeled[labeled.target_end.le(dev_end)].reset_index(drop=True)
    missing = [f for f in features if f not in panel]
    if missing:
        return dict(status="BLOCKED_FEATURES_NOT_IN_DATASET", missing=missing, config=cfg)
    if set(features) & set(FINANCIAL_FEATURES) and not dev[FINANCIAL_FEATURES].notna().any().any():
        return dict(status="BLOCKED_NO_FINANCIAL_FEATURES", config=cfg)
    all_dev = sorted(dev.cutoff.unique())
    gated = scored_origins(dev, all_dev, float(cfg["min_cohort_fraction"]))
    cv = splitters.folds(dev, gated, split, y)
    if len(cv) < 6:
        return dict(status="BLOCKED_INSUFFICIENT_DEVELOPMENT_ORIGINS", folds=len(cv), config=cfg)
    retro_end = pd.Timestamp(cfg["retrospective_end"]) if cfg["retrospective_end"] else labeled.target_end.max()
    retro_origins = sorted(labeled.loc[labeled.target_end.between(pd.Timestamp(cfg["retrospective_start"]), retro_end)
                                       & labeled.cutoff.gt(dev_end), "cutoff"].unique())
    if not retro_origins:
        return dict(status="BLOCKED_NO_RETROSPECTIVE_ORIGINS", folds=len(cv), config=cfg)
    origins = [o for o, _, _ in cv]
    params = {}
    for name, grid in cfg["algorithms"].items():
        store.check_interrupt(cancelled, deadline)
        model, default_grid = algorithms()[name]
        log(f"GridSearchCV {name} on {len(cv)} development folds ...")
        search = GridSearchCV(vendor.estimator(features, model), grid or default_grid, scoring="roc_auc",
                              cv=[(tr, te) for _, tr, te in cv], refit=False, n_jobs=int(cfg["workers"]),
                              error_score="raise")
        with joblib.parallel_config(backend="threading"), threadpool_limits(limits=1):
            search.fit(dev[features], dev[y])
        params[name] = search.best_params_
        pd.DataFrame(search.cv_results_).to_csv(folder / f"{name}_grid.csv", index=False)
    methods = list(cfg["baselines"]) + list(params)
    audit = []
    log("Scoring development origins ...")
    with threadpool_limits(limits=1):
        development = predict_origins(dev, all_dev, methods, y, features, split, params, audit, "development",
                                      cancelled=cancelled, deadline=deadline)
    gated_dev = {m: f[f.cutoff.isin(origins)] for m, f in development.items()}
    metrics = {m: vendor.summarize(f, monthly) for m, f in gated_dev.items()}
    metrics_all = {m: vendor.summarize(f, monthly) for m, f in development.items()}
    baseline = max(cfg["baselines"], key=lambda m: metrics[m]["origin_auc"] or 0)
    challenger = max(params, key=lambda m: metrics[m]["origin_auc"] or 0)
    a = metrics[challenger]
    pairing = vendor.compare(gated_dev[challenger], gated_dev[baseline], monthly)
    gate = cfg["gate"]
    checks = dict(auc_gain=pairing["mean_origin_auc_gain"] >= gate["auc_gain"],
                  ic=(a["rank_ic"] or 0) > 0 and (a["rank_ic_t"] or 0) >= gate["min_ic_t"],
                  wins=pairing["win_fraction"] >= gate["min_win_fraction"],
                  recalls=min(a["recall_one"], a["recall_zero"]) >= gate["min_recall"])
    selected = challenger if all(checks.values()) else baseline
    lock = dict(selected=selected, baseline=baseline, challenger=challenger, params=params, gate=checks)
    (folder / "selection_before_retrospective.json").write_text(json.dumps(lock, indent=2, default=str))
    store.check_interrupt(cancelled, deadline)
    log(f"Scoring {len(retro_origins)} retrospective origins (report only) ...")
    with threadpool_limits(limits=1):
        retrospective = predict_origins(labeled, retro_origins, methods, y, features, split, params, audit,
                                        "retrospective", cancelled=cancelled, deadline=deadline)
    for stage, frames in (("development", development), ("retrospective", retrospective)):
        if frames:
            pd.concat([f.assign(method=m) for m, f in frames.items()]).to_csv(folder / f"{stage}.csv", index=False)
    pd.DataFrame(audit).to_csv(folder / "fit_audit.csv", index=False)
    retro_metrics = {m: vendor.summarize(f, monthly) for m, f in retrospective.items()}
    return dict(status="COMPLETE_RESEARCH", config=cfg, features=features, **lock,
                gated_development_origins=[str(pd.Timestamp(o).date()) for o in origins],
                development=metrics, development_all_origins=metrics_all, paired_development=pairing,
                retrospective=retro_metrics,
                paired_retrospective=vendor.compare(retrospective[challenger], retrospective[baseline], monthly)
                if challenger in retrospective else None,
                yearly_ic=dict(development=yearly_ic(development), retrospective=yearly_ic(retrospective)),
                note="Selection used development origins only; retrospective is reported, not used to choose.")
