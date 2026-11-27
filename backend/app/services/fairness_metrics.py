"""Metrics over aligned binary truth, predictions and original group labels."""

import json
import math

import numpy as np
import pandas as pd
from scipy.sparse import csr_matrix

SEED = 42
METRIC_KEYS = ("selection_rate", "outcome_rate", "tpr", "fpr", "precision")
SCREEN_KEYS = ("selection_ratio", "selection_gap", "equalized_odds", "precision_gap")


def interval(values, requested):
    if not requested:
        return None
    valid = values[np.isfinite(values)]
    stable = len(valid) >= math.ceil(requested * 0.8)
    bounds = np.quantile(valid, [0.025, 0.975]).tolist() if stable else [None, None]
    return {"lower": bounds[0], "upper": bounds[1], "replicates": requested,
            "undefined": requested - len(valid), "stable": stable}


def rate(n, d, reason, *, suppressed=False, samples=None, requested=0):
    status = "suppressed" if suppressed else "undefined" if d == 0 else "defined"
    return {
        "numerator": int(n), "denominator": int(d),
        "value": float(n / d) if status == "defined" else None,
        "status": status, "reason": "Below the configured minimum group size." if suppressed else
        reason if d == 0 else None,
        "interval": interval(samples, requested) if status == "defined" and samples is not None else None,
    }


def divide(numerators, denominators):
    return np.divide(numerators, denominators, out=np.full_like(numerators, np.nan, dtype=float),
                     where=denominators != 0)


def paired_counts(counts, *, has_truth, outcome_only):
    # Codes 0/1 are missing truth with decision 0/1. Codes 2–5 are TN, FP, FN, TP.
    unselected, selected, tn, fp, fn, tp = counts.T
    zero = np.zeros_like(tn)
    return {
        "selection_rate": (selected + fp + tp, counts.sum(axis=-1), "No valid decisions."),
        "outcome_rate": (fn + tp, tn + fp + fn + tp, "No observed outcomes."),
        "tpr": (tp if not outcome_only else zero, tp + fn if not outcome_only else zero,
                "No matched observed positives." if has_truth else "Requires observed outcomes and decisions."),
        "fpr": (fp if not outcome_only else zero, fp + tn if not outcome_only else zero,
                "No matched observed negatives." if has_truth else "Requires observed outcomes and decisions."),
        "precision": (tp if not outcome_only else zero, tp + fp if not outcome_only else zero,
                      "No selected rows with observed outcomes." if has_truth else "Requires observed outcomes and decisions."),
    }


def comparison(value=None, *, reason=None, pair=None, defined=(), unavailable=(), samples=None, requested=0):
    return {"value": value, "status": "defined" if value is not None else "undefined",
            "reason": reason, "pair": pair, "eligible_groups": list(defined),
            "unavailable_groups": list(unavailable),
            "interval": interval(samples, requested) if samples is not None else None}


def ordered_groups(groups, key):
    defined = [name for name, group in groups.items() if group["rates"][key]["value"] is not None]
    defined.sort(key=lambda name: (groups[name]["rates"][key]["value"], name))
    return defined, [name for name in groups if name not in defined]


def describe_gap(groups, key, boot, n, *, require_all=False):
    defined, unavailable = ordered_groups(groups, key)
    options = {"defined": defined, "unavailable": unavailable}
    if len(defined) < 2:
        return comparison(reason="Fewer than two groups have a supported rate.", **options), None
    if require_all and unavailable:
        return comparison(reason="A required rate is unavailable for one or more groups.", **options), None
    low, high = defined[0], defined[-1]
    values = [groups[name]["rates"][key]["value"] for name in (low, high)]
    replicates = None
    if n:
        draws = np.array([boot[name][key] for name in defined])
        replicates = draws.max(axis=0) - draws.min(axis=0)
    return comparison(values[1] - values[0], pair=[low, high], samples=replicates, requested=n, **options), replicates


def bootstrap_counts(group_ids, codes, counts, cluster, replicates):
    rng = np.random.default_rng(SEED)
    if not replicates:
        return None
    if cluster is None:
        return np.stack([rng.multinomial(int(row.sum()), row / row.sum(), size=replicates)
                         for row in counts], axis=1)

    cluster_ids, cluster_names = pd.factorize(cluster, sort=False)
    cluster_count = len(cluster_names)
    if cluster_count < 2:
        return np.zeros((replicates, len(counts), 6), dtype=int)
    matrix = csr_matrix((np.ones(len(codes), dtype=np.int64), (cluster_ids, group_ids * 6 + codes)),
                        shape=(cluster_count, len(counts) * 6))
    weights = np.full(cluster_count, 1 / cluster_count)
    batches = [matrix.T.dot(rng.multinomial(cluster_count, weights, size=min(16, replicates - start)).T).T
               for start in range(0, replicates, 16)]
    return np.concatenate(batches).reshape(replicates, len(counts), 6)


def measure_attribute(labels, codes, config, cluster, has_truth, reference_override):
    group_ids, names = pd.factorize(labels, sort=True)
    counts = np.bincount(group_ids * 6 + codes, minlength=len(names) * 6).reshape(-1, 6)
    n = config.bootstrap_samples
    samples = bootstrap_counts(group_ids, codes, counts, cluster, n)
    boot = {}
    groups = {}
    outcome_only = config.mode == "outcomes"
    for i, name in enumerate(names):
        count = int(counts[i].sum())
        draws = paired_counts(samples[:, i, :], has_truth=has_truth, outcome_only=outcome_only) if n else {}
        boot[name] = {key: divide(ns, ds) for key, (ns, ds, _) in draws.items()}
        rates = {key: rate(num, denom, reason, suppressed=count < config.minimum_support,
                           samples=boot[name].get(key), requested=n)
                 for key, (num, denom, reason) in paired_counts(
                     counts[i], has_truth=has_truth, outcome_only=outcome_only).items()}
        _, _, tn, fp, fn, tp = [int(value) for value in counts[i]]
        groups[name] = {"count": count, "matched_truth": tn + fp + fn + tp if not outcome_only else 0,
                        "confusion": {"tp": tp, "fp": fp, "tn": tn, "fn": fn} if has_truth and tn + fp + fn + tp else None,
                        "rates": rates, "small_group": count < max(10, config.minimum_support)}

    gap, _ = describe_gap(groups, "selection_rate", boot, n)
    selection, suppressed = ordered_groups(groups, "selection_rate")
    reference = reference_override if reference_override is not None else (selection[-1] if selection else None)
    ratio = comparison(reason="Fewer than two groups have a supported rate.", defined=selection, unavailable=suppressed)
    if len(selection) >= 2:
        draws = np.array([boot[name]["selection_rate"] for name in selection]) if n else None
        ratio_samples = divide(draws.min(axis=0), draws.max(axis=0)) if n else None
        low, high = selection[0], selection[-1]
        low_value, high_value = [groups[name]["rates"]["selection_rate"]["value"] for name in (low, high)]
        ratio = comparison(low_value / high_value if high_value else None,
                           reason=None if high_value else "No positive reference rate.",
                           pair=[low, high], defined=selection, unavailable=suppressed,
                           samples=ratio_samples, requested=n)
    reference_rate = groups.get(reference, {}).get("rates", {}).get("selection_rate", {}).get("value")
    for name, group in groups.items():
        value = group["rates"]["selection_rate"]["value"]
        reference_ratio = None if value is None or not reference_rate else value / reference_rate
        reason = None if reference_ratio is not None else (
            "No positive reference rate." if reference_rate == 0 else "Group or reference rate is unavailable.")
        group["reference_ratio"] = comparison(reference_ratio, reason=reason, pair=[name, reference] if reference else None)

    tpr, tpr_draws = describe_gap(groups, "tpr", boot, n, require_all=True)
    fpr, fpr_draws = describe_gap(groups, "fpr", boot, n, require_all=True)
    precision, _ = describe_gap(groups, "precision", boot, n)
    if tpr["value"] is None or fpr["value"] is None:
        odds = comparison(reason="Both TPR and FPR must be comparable across the intended groups.",
                          defined=sorted(set(tpr["eligible_groups"]) & set(fpr["eligible_groups"])),
                          unavailable=sorted(set(tpr["unavailable_groups"]) | set(fpr["unavailable_groups"])))
    else:
        larger = max((tpr, fpr), key=lambda item: item["value"])
        odds = comparison(larger["value"], pair=larger["pair"], defined=sorted(groups),
                          samples=np.maximum(tpr_draws, fpr_draws) if n else None, requested=n)
    return {"groups": groups, "reference_group": reference,
            "metrics": {"selection_gap": gap, "selection_ratio": ratio, "tpr_gap": tpr,
                        "fpr_gap": fpr, "equalized_odds": odds, "precision_gap": precision}}


def intersection_key(pair):
    return "intersection:" + json.dumps(list(pair), ensure_ascii=False, separators=(",", ":"))


def metric_summary(attributes):
    summary = {}
    for key in SCREEN_KEYS:
        candidates = [(attribute["id"], attribute["metrics"][key]) for attribute in attributes
                      if attribute["metrics"][key]["value"] is not None]
        direction = min if key == "selection_ratio" else max
        if candidates:
            attribute, metric = direction(candidates, key=lambda pair: pair[1]["value"])
            summary[key] = {**metric, "attribute": attribute}
        else:
            summary[key] = {**comparison(reason="No attribute has a supported comparison."), "attribute": None}
    return summary


def summarize_screening(summary, config):
    policy = config.screening
    bounds = (policy.selection_ratio_min, policy.selection_gap_max, policy.equalized_odds_max,
              policy.precision_gap_max)
    checks = []
    for key, bound in zip(SCREEN_KEYS, bounds):
        value = summary[key]["value"]
        lower_bound = key == "selection_ratio"
        meets = value is not None and (
            math.isclose(value, bound, rel_tol=0, abs_tol=1e-12) or (value >= bound if lower_bound else value <= bound))
        checks.append({"metric": key, "value": value, "threshold": bound, "direction": "≥" if lower_bound else "≤",
                       "status": "unavailable" if value is None else "within" if meets else "outside",
                       "source": policy.source, "scope": summary[key]["attribute"],
                       "limitation": "Screening setting for this audit. Interpret with group counts and uncertainty."})
    return checks


def aggregate(y_true, y_pred, groups, evaluation_index, config, *, cluster=None, references=None):
    decisions = y_pred.loc[evaluation_index].to_numpy(dtype=int)
    truth = y_true.loc[evaluation_index] if y_true is not None else None
    has_truth = truth is not None and config.mode != "outcomes"
    if truth is None:
        codes = decisions
        accuracy = rate(0, 0, "Requires observed outcomes and decisions.")
    else:
        observed = truth.notna().to_numpy()
        actual = truth.fillna(0).to_numpy(dtype=int)
        codes = decisions + np.where(observed, 2 + 2 * actual, 0)
        accuracy = rate(int((observed & (actual == decisions)).sum()) if has_truth else 0,
                        int(observed.sum()) if has_truth else 0, "Requires paired observed outcomes and decisions.")

    attributes = []
    definitions = [(column, column, [column], groups[column]) for column in config.sensitive_columns]
    if config.intersection:
        a, b = config.intersection
        label = f"{a} × {b}"
        identifier = intersection_key((a, b))
        while identifier in config.sensitive_columns:
            identifier = ":" + identifier
        labels = pd.Series([json.dumps([x, y], ensure_ascii=False) for x, y in zip(groups[a], groups[b])],
                           index=groups.index, dtype=object)
        definitions.append((identifier, label, [a, b], labels))
    refs = config.reference_groups if references is None else references
    clusters = cluster.loc[evaluation_index] if cluster is not None else None
    for identifier, label, columns, values in definitions:
        measures = measure_attribute(values.loc[evaluation_index], codes, config, clusters, has_truth, refs.get(identifier))
        attributes.append({"id": identifier, "label": label, "columns": columns,
                           "evaluated_rows": len(evaluation_index), **measures})
    summary = metric_summary(attributes)
    inputs = {key: metric["value"] for key, metric in summary.items() if metric["value"] is not None}
    score = None
    if "selection_gap" in inputs and "selection_ratio" in inputs:
        score = 100 * max(1 - inputs["selection_ratio"], *(value for key, value in inputs.items() if key != "selection_ratio"))
    level = None if score is None else "HIGH" if score >= 70 else "MEDIUM" if score >= 40 else "LOW"
    return {"attributes": attributes, "summary": summary, "screening": summarize_screening(summary, config),
            "accuracy": accuracy, "model_accuracy": accuracy["value"], "bias_risk_score": score,
            "risk_level": level, "risk_heuristic": {"version": 1, "inputs": inputs,
            "method": "100 × max(1 − worst selection ratio, worst supported gaps); bands at 40 and 70.",
            "reason": None if score is not None else "Requires a supported selection ratio and gap."}}
