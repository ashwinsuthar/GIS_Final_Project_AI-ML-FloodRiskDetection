"""Paired sensor ablations, held-out spatial evaluation, calibration and TreeSHAP."""

import geopandas as gpd
import numpy as np
import rasterio as rio
import xgboost as xgb
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    accuracy_score,
    average_precision_score,
    brier_score_loss,
    confusion_matrix,
    f1_score,
    jaccard_score,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.model_selection import StratifiedGroupKFold, StratifiedKFold

from .features import BANDS, GROUPS


def samples(path, cube, profile, block_m):
    pts = gpd.read_file(path)
    if pts.crs is None or not pts.geom_type.eq("Point").all():
        raise ValueError("Inventory needs georeferenced Point features")
    if (
        not {"label", "source", "event"} <= set(pts.columns)
        or not pts.label.isin([0, 1]).all()
    ):
        raise ValueError("Each point needs binary label, source and event")
    if pts[["event", "source"]].isna().any().any() or pts.event.nunique() != 1:
        raise ValueError("Use one documented event per predictor stack")
    pts = pts.to_crs(profile["crs"])
    r, c = map(
        np.asarray,
        rio.transform.rowcol(profile["transform"], pts.geometry.x, pts.geometry.y),
    )
    if np.any((r < 0) | (c < 0) | (r >= cube.shape[1]) | (c >= cube.shape[2])):
        raise ValueError("Inventory outside raster extent")
    if len(np.unique(r * cube.shape[2] + c)) != len(pts):
        raise ValueError("Multiple labels in the same raster cell")
    X = cube[:, r, c].T
    if not np.isfinite(X).all():
        raise ValueError("Inventory contains points on masked pixels")
    x, y = rio.transform.xy(profile["transform"], r, c)
    blocks = np.array(
        [f"{int(e // block_m)}_{int(n // block_m)}" for e, n in zip(x, y)]
    )
    return X, pts.label.to_numpy(dtype=int), blocks


def estimator(algorithm):
    if algorithm == "Random Forest":
        return RandomForestClassifier(
            n_estimators=90,
            min_samples_leaf=3,
            max_features="sqrt",
            random_state=42,
            n_jobs=2,
        )
    return xgb.XGBClassifier(
        n_estimators=80,
        max_depth=3,
        learning_rate=0.075,
        objective="binary:logistic",
        eval_metric="logloss",
        n_jobs=2,
        random_state=42,
        tree_method="hist",
    )


def splits(y, groups, n):
    for seed in (42, 17, 71, 103):
        folds = list(
            StratifiedGroupKFold(n_splits=n, shuffle=True, random_state=seed).split(
                y, y, groups
            )
        )
        if all(len(np.unique(y[a])) == len(np.unique(y[b])) == 2 for a, b in folds):
            return folds
    raise ValueError(
        f"Need both label classes in each of {n} spatial folds. Check inventory/block size."
    )


def metrics(y, p):
    hard = p >= 0.5
    precision, recall = precision_score(y, hard, zero_division=0), recall_score(y, hard)
    return {
        "accuracy": float(accuracy_score(y, hard)),
        "precision": float(precision),
        "recall": float(recall),
        "f1": float(f1_score(y, hard, zero_division=0)),
        "iou": float(jaccard_score(y, hard, zero_division=0)),
        "auc": float(roc_auc_score(y, p)),
        "ap": float(average_precision_score(y, p)),
        "brier": float(brier_score_loss(y, p)),
        "confusion": confusion_matrix(y, hard, labels=[0, 1]).tolist(),
    }


def calibrator(X, y, groups):
    raw = np.empty(len(y))
    for a, b in splits(y, groups, 3):
        m = estimator("XGBoost").fit(X[a], y[a])
        raw[b] = m.predict(X[b], output_margin=True)
    return LogisticRegression(C=100).fit(raw[:, None], y)


def probability(model, sigmoid, X):
    return sigmoid.predict_proba(model.predict(X, output_margin=True)[:, None])[:, 1]


def evaluate(X, y, blocks):
    spatial = splits(y, blocks, 4)
    random = list(
        StratifiedKFold(n_splits=4, shuffle=True, random_state=42).split(X, y)
    )
    scores, fold_models = [], []
    out = np.empty(len(y))
    contributions = np.zeros_like(X)
    fold_details = []
    for sensor, names in GROUPS.items():
        xx = X[:, [BANDS.index(n) for n in names]]
        for algorithm in ("Random Forest", "XGBoost"):
            row = {"sensor": sensor, "algorithm": algorithm}
            for scheme, folds in (("spatial", spatial), ("random", random)):
                pred = np.empty(len(y))
                for fold, (a, b) in enumerate(folds):
                    model = estimator(algorithm).fit(xx[a], y[a])
                    pred[b] = model.predict_proba(xx[b])[:, 1]
                    if (
                        sensor == "Fusion"
                        and algorithm == "XGBoost"
                        and scheme == "spatial"
                    ):
                        sig = calibrator(xx[a], y[a], blocks[a])
                        out[b] = probability(model, sig, xx[b])
                        fold_models.append((model, sig))
                        contributions[b] = model.get_booster().predict(
                            xgb.DMatrix(xx[b]), pred_contribs=True
                        )[:, :-1]
                        fold_details.append(
                            {
                                "fold": fold + 1,
                                "test_blocks": sorted(set(blocks[b])),
                                "train_n": len(a),
                                "test_n": len(b),
                                "metrics": metrics(y[b], out[b]),
                            }
                        )
                row[scheme] = metrics(y, pred)
            scores.append(row)
    bins = []
    for i in range(5):
        use = (out >= i / 5) & ((out < (i + 1) / 5) if i < 4 else (out <= 1))
        if use.any():
            bins.append(
                {
                    "predicted": float(out[use].mean()),
                    "observed": float(y[use].mean()),
                    "n": int(use.sum()),
                }
            )
    final = estimator("XGBoost").fit(X, y)
    sig = calibrator(X, y, blocks)
    shap = sorted(
        [
            {"feature": name, "importance": float(v)}
            for name, v in zip(BANDS, np.abs(contributions).mean(axis=0))
        ],
        key=lambda row: -row["importance"],
    )
    report = {
        "comparisons": scores,
        "calibrated": metrics(y, out),
        "reliability": bins,
        "shap": shap,
        "folds": fold_details,
        "samples": len(y),
        "positives": int(y.sum()),
        "block_count": len(set(blocks)),
    }
    return report, final, sig, fold_models
