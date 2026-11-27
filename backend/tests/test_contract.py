import re
from pathlib import Path


def test_openapi_and_typescript_audit_fields_agree(client):
    root = Path(__file__).resolve().parents[2]
    types = (root / "src/types/analysis.ts").read_text(encoding="utf-8")
    api = client.get("/openapi.json").json()
    components = api["components"]["schemas"]
    for name in ("AuditConfig", "Interval", "Rate", "Comparison", "Group", "Attribute", "Result"):
        body = re.search(r"export interface " + name + r"\b[^\{]*\{(.*?)\n\}", types, re.S).group(1)
        depth = 0
        flat = []
        for char in body:
            if char == "{":
                depth += 1
                flat.append("}" if depth == 1 else "")
            if depth == 0:
                flat.append(char)
            if char == "}":
                depth -= 1
        keys = set(re.findall(r"(?:^|[;\n])\s*(\w+)\??:", "".join(flat)))
        schema = set(components[name]["properties"])
        assert keys == schema, (name, keys - schema, schema - keys)
    detail = api["paths"]["/api/analyses/{analysis_id}"]["get"]["responses"]["200"]["content"]["application/json"]["schema"]
    assert {item["$ref"].rsplit("/", 1)[-1] for item in detail["anyOf"]} == {"AuditSnapshot", "HistoricalSnapshot"}
