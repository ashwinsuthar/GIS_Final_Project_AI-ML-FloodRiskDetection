"""Paired sensor ablations, held-out spatial evaluation, calibration and TreeSHAP."""

import numpy as np
import xgboost as xgb
from sklearn.ensemble import ExtraTreesClassifier, RandomForestClassifier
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
from sklearn.model_selection import (
    LeaveOneGroupOut,
    StratifiedGroupKFold,
    StratifiedKFold,
)
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from .features import BANDS, GROUPS

ALGORITHMS = ["Random Forest", "Extra Trees", "Logistic regression", "XGBoost"]


def estimator(algorithm):
    if algorithm == "Logistic regression":
        return make_pipeline(StandardScaler(), LogisticRegression(max_iter=2000))
    if algorithm == "Extra Trees":
        return ExtraTreesClassifier(
            n_estimators=100, min_samples_leaf=3, random_state=42, n_jobs=2
        )
    if algorithm not in ALGORITHMS:
        raise ValueError(algorithm)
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


def margin(model, X):
    p = np.clip(model.predict_proba(X)[:, 1].astype(float), 1e-6, 1 - 1e-6)
    return np.log(p / (1 - p))


def fit(algorithm, X, y, groups):
    raw = np.empty(len(y))
    for a, b in splits(y, groups, 3):
        raw[b] = margin(estimator(algorithm).fit(X[a], y[a]), X[b])
    sigmoid = LogisticRegression(C=100).fit(raw[:, None], y)
    return estimator(algorithm).fit(X, y), sigmoid


def probability(model, sigmoid, X):
    return sigmoid.predict_proba(margin(model, X)[:, None])[:, 1]


def explain(model, X):
    if isinstance(model, xgb.XGBClassifier):
        shap = model.get_booster().predict(xgb.DMatrix(X), pred_contribs=True)
        return "TreeSHAP · raw log-odds", shap[:, :-1], shap[:, -1]
    if hasattr(model, "steps"):
        scaler, lr = model.steps[0][1], model.steps[1][1]
        return (
            "Standardized linear contributions · log-odds",
            scaler.transform(X) * lr.coef_[0],
            np.full(len(X), lr.intercept_[0]),
        )
    # Additive per-feature probability changes from root to leaf, averaged across trees.
    delta = np.zeros_like(X, dtype=float)
    base = 0.0
    for tree in model.estimators_:
        t = tree.tree_
        p = t.value[:, 0, 1] / t.value[:, 0, :].sum(axis=1)
        base += p[0]
        parents = np.full(t.node_count, -1)
        internal = t.children_left >= 0
        for children in [t.children_left, t.children_right]:
            parents[children[internal]] = np.flatnonzero(internal)
        row, node = tree.decision_path(X).nonzero()
        used = node != 0
        parent = parents[node[used]]
        np.add.at(delta, (row[used], t.feature[parent]), p[node[used]] - p[parent])
    n = len(model.estimators_)
    return "Tree path contributions · raw score", delta / n, np.full(len(X), base / n)


def evaluate(X, y, blocks):
    spatial = list(LeaveOneGroupOut().split(X, y, blocks))
    random = list(
        StratifiedKFold(n_splits=len(spatial), shuffle=True, random_state=42).split(
            X, y
        )
    )
    scores = []
    for sensor, names in GROUPS.items():
        xx = X[:, [BANDS.index(n) for n in names]]
        for algorithm in ALGORITHMS:
            row = {"sensor": sensor, "algorithm": algorithm}
            for scheme, folds in (("spatial", spatial), ("random", random)):
                pred = np.empty(len(y))
                for a, b in folds:
                    pred[b] = (
                        estimator(algorithm).fit(xx[a], y[a]).predict_proba(xx[b])[:, 1]
                    )
                row[scheme] = metrics(y, pred)
            scores.append(row)
    # Selection never sees the subsequent month or the random-fold results.
    winner = max(
        (r for r in scores if r["sensor"] == "Fusion"), key=lambda r: r["spatial"]["ap"]
    )
    algorithm = winner["algorithm"]
    out = np.empty(len(y))
    contributions = np.zeros_like(X)
    fold_details = []
    for fold, (a, b) in enumerate(spatial, 1):
        model, sig = fit(algorithm, X[a], y[a], blocks[a])
        out[b] = probability(model, sig, X[b])
        method, contributions[b], _ = explain(model, X[b])
        fold_details.append(
            {
                "fold": fold,
                "test_blocks": sorted(set(blocks[b])),
                "train_n": len(a),
                "test_n": len(b),
                "metrics": metrics(y[b], out[b]),
            }
        )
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
    shap = sorted(
        [
            {"feature": name, "importance": float(v)}
            for name, v in zip(BANDS, np.abs(contributions).mean(axis=0))
        ],
        key=lambda row: -row["importance"],
    )
    report = {
        "algorithm": algorithm,
        "explanation": method,
        "comparisons": scores,
        "calibrated": metrics(y, out),
        "reliability": bins,
        "shap": shap,
        "folds": fold_details,
        "samples": len(y),
        "positives": int(y.sum()),
        "block_count": len(set(blocks)),
    }
    return report, fit(algorithm, X, y, blocks)
