import httpx
import pytest

from test_analysis_validation import upload


@pytest.mark.parametrize(("provider", "fallback"), [
    ("missing_key", "provider_not_configured"), ("missing_model", "model_unavailable"),
    ("timeout", "provider_unavailable"), ("unverified", "unverified_provider_output"), ("success", None),
])
def test_explanation_attribution_and_numeric_grounding(client, golden, decision_config, monkeypatch, provider, fallback):
    from app.core.config import settings
    from app.services import explanation_service

    monkeypatch.setattr(settings, "PARITY_ENABLE_GROQ", True)
    monkeypatch.setattr(settings, "GROQ_API_KEY", "" if provider == "missing_key" else "test-secret")
    monkeypatch.setattr(settings, "GROQ_MODEL", "test-model")
    captured = []
    actual_client = httpx.Client

    def handler(request):
        if provider == "timeout":
            raise httpx.ReadTimeout("timed out", request=request)
        if request.method == "GET":
            return httpx.Response(200, json={"data": [{"id": "old-model" if provider == "missing_model" else "test-model"}]})
        captured.append(request.content)
        content = "review_cohort" if provider == "success" else "The score was 100."
        return httpx.Response(200, json={"model": "test-model", "choices": [{"message": {"content": content}}]})

    class ProviderClient:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

        def __enter__(self):
            self.session = actual_client(**self.kwargs, transport=httpx.MockTransport(handler))
            return self.session

        def __exit__(self, *_errors):
            self.session.close()

    # Replace the provider's module binding without affecting the app's TestClient.
    from types import SimpleNamespace
    monkeypatch.setattr(explanation_service, "httpx", SimpleNamespace(Client=ProviderClient, HTTPError=httpx.HTTPError))
    response = upload(client, golden, decision_config)
    assert response.status_code == 200, response.text
    audit = response.json()
    assert audit["results"]["explanation"]["fallback_reason"] == "provider_not_requested"
    assert not captured
    path = f"/api/analyses/{audit['analysis_id']}"
    versioned = client.post(path + "/explanations")
    assert versioned.status_code == 201, versioned.text
    result = versioned.json()
    assert result["version"] == 2
    assert result["fallback_reason"] == fallback
    assert result["provider"] == ("Groq (follow-up only)" if provider == "success" else "Parity deterministic")
    assert "4 of 20 in B and 8 of 20 in A" in result["text"]
    for value in captured:
        assert b"sample.CSV" not in value and b"Referred for review" not in value
    current = client.get(path + "/report?format=json").json()
    assert current["results"]["explanation"]["version"] == 1
    report = client.get(path + "/report?format=json&explanation_version=2").json()
    assert report["results"]["explanation"] == result
    assert report["results"]["summary"] == current["results"]["summary"]
    assert len(client.get(path + "/explanations").json()) == 2
