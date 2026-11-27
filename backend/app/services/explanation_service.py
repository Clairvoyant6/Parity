"""Deterministic explanations, with optional aggregate-only provider wording."""

import json
import re
from functools import lru_cache
from pathlib import Path

import httpx

from app.core.config import settings

@lru_cache(maxsize=1)
def reference_index():
    path = Path(__file__).with_name("explanation_references.json")
    contents = json.loads(path.read_text(encoding="utf-8"))
    return contents["version"], contents["entries"]


def reference_evidence(results):
    topics = {"method", "selection"}
    if results["population"]["matched_truth_rows"]:
        topics.add("errors")
    if results["method"]["intervals"]["replicates"]:
        topics.add("uncertainty")
    try:
        version, entries = reference_index()
        return version, [{key: value for key, value in item.items() if key != "tags"}
                         for item in entries if topics.intersection(item["tags"])]
    except (OSError, ValueError, KeyError, TypeError):
        return None, []


def local_explanation(results):
    attribute = results["summary"]["selection_gap"]["attribute"]
    text = "The evaluation has no supported between-group selection comparison."
    if attribute:
        measured = next(item for item in results["attributes"] if item["id"] == attribute)
        low, high = measured["metrics"]["selection_gap"]["pair"]
        a, b = [measured["groups"][name]["rates"]["selection_rate"] for name in (low, high)]
        text = (f"For {measured['label']}, {a['numerator']} of {a['denominator']} in {low} and "
                f"{b['numerator']} of {b['denominator']} in {high} had the event. "
                f"The gap was {100 * measured['metrics']['selection_gap']['value']:.1f} percentage points.")
    return text + " Review group counts, the audit population, and uncertainty before drawing conclusions."


def deterministic_explanation(results, reason=None):
    reference_version, sources = reference_evidence(results)
    return {"version": 1, "provider": "Parity deterministic", "model": None, "text": local_explanation(results),
            "references": sources, "reference_index_version": reference_version, "fallback_reason": reason}


def explanation(results):
    base = deterministic_explanation(results)
    if not settings.PARITY_ENABLE_GROQ:
        return {**base, "fallback_reason": "provider_disabled"}
    if not settings.GROQ_API_KEY or not settings.GROQ_MODEL:
        return {**base, "fallback_reason": "provider_not_configured"}

    # No names, filenames, group labels, row values or free-form user input leave this process.
    approval = {
        "supported_comparison": results["summary"]["selection_gap"]["value"] is not None,
        "missing_truth_pairs": results["population"]["missing_truth_pairs"],
        "evaluation_rows": results["population"]["evaluation_rows"],
        "selection_gap": results["summary"]["selection_gap"]["value"],
        "eligible_group_count": len(results["summary"]["selection_gap"]["eligible_groups"]),
        "comparison_is_screening_evidence": True,
    }
    options = {
        "review_cohort": "Confirm that the evaluated cohort matches the population you intend to review.",
        "review_labels": "Check that the observed outcome and decision describe the intended event.",
        "review_counts": "Review the group counts and missing evidence before investigating the disparity.",
    }
    headers = {"Authorization": f"Bearer {settings.GROQ_API_KEY}"}
    try:
        with httpx.Client(base_url="https://api.groq.com/openai/v1", headers=headers, timeout=3.0) as client:
            model_response = client.get("/models")
            model_response.raise_for_status()
            if settings.GROQ_MODEL not in {item["id"] for item in model_response.json()["data"]}:
                return {**base, "fallback_reason": "model_unavailable"}
            response = client.post("/chat/completions", json={
                "model": settings.GROQ_MODEL, "max_tokens": 16, "temperature": 0,
                "messages": [{"role": "system", "content": "Choose one follow-up ID: review_cohort, review_labels, review_counts. Return only the ID."},
                             {"role": "user", "content": str(approval)}],
            })
            response.raise_for_status()
            payload = response.json()
            option = payload["choices"][0]["message"]["content"].strip()
            model = payload.get("model")
            if option not in options or not isinstance(model, str) or not re.fullmatch(r"[\w./:-]{1,120}", model):
                return {**base, "fallback_reason": "unverified_provider_output"}
            return {**base, "provider": "Groq (follow-up only)", "model": model,
                    "text": base["text"] + " " + options[option]}
    except (httpx.HTTPError, KeyError, ValueError, TypeError, IndexError):
        return {**base, "fallback_reason": "provider_unavailable"}
