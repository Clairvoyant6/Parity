"""Verify the static/API routing contract against an already running Parity service."""
import argparse
from hashlib import sha256
import time

import httpx


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    args = parser.parse_args()
    with httpx.Client(base_url=args.url, timeout=10, trust_env=False) as client:
        for _ in range(240):
            try:
                if client.get("/api/health").is_success:
                    break
            except httpx.TransportError:
                pass
            time.sleep(.25)
        else:
            raise RuntimeError("Parity did not become ready within 60 seconds.")
        datasets = client.get("/api/datasets").raise_for_status().json()["datasets"]
        assert len(datasets) == 10
        for dataset in datasets:
            filename = dataset["filename"]
            response = client.get(dataset["download_url"]).raise_for_status()
            assert response.headers["content-type"].startswith("text/csv"), filename
            assert dataset["metadata"]["checksum_sha256"] == sha256(response.content).hexdigest(), filename
            preview = client.post("/api/preview", files={"file": (filename, response.content, "text/csv")})
            assert preview.raise_for_status().json()["columns"] == dataset["available_columns"], filename
        for path in ("/datasets/missing.csv", "/assets/missing.js", "/api/missing"):
            response = client.get(path, headers={"Accept": "text/html"})
            assert response.status_code == 404, (path, response.status_code)
            if path.startswith("/api/"):
                assert response.headers["content-type"].startswith("application/json")
        report = client.get("/app/analysis/report").raise_for_status()
        assert report.headers["content-type"].startswith("text/html") and '<div id="root">' in report.text
    print("Ten CSVs, preview headers, missing-file responses and report deep link passed.")


if __name__ == "__main__":
    main()
