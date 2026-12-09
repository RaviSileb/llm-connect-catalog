#!/usr/bin/env python3
"""Build dist/catalog.v1.json (+ .gz + .sha256) from src/curated.json.

Stdlib only, deterministic output (gzip mtime=0). The .gz contains the JSON
with meta.sha256JsonGz=null (same convention as the LLM Connect pipeline);
the digest of the .gz file is then written into the served JSON meta.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path


def epoch_ms(iso: str) -> int:
    parsed = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return int(parsed.timestamp() * 1000)


def normalize(model: dict) -> dict:
    entry = dict(model)
    entry.setdefault("capabilities", {})
    pricing = dict(entry.get("pricing") or {})
    pricing.setdefault("channel", "API")
    entry["pricing"] = pricing
    entry.setdefault("officialScores", {})
    entry.setdefault("localInstance", None)
    return entry


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--src", default="src/curated.json", help="curated source JSON")
    parser.add_argument("--out", default="dist", help="output directory")
    parser.add_argument("--generated-at", default=None, help="ISO-8601 UTC override for generatedAt")
    args = parser.parse_args()

    data = json.loads(Path(args.src).read_text(encoding="utf-8"))
    generated_at = args.generated_at or data.get("generatedAt") or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    models = [normalize(m) for m in data["models"]]
    if not models:
        parser.error("catalog must contain at least one model")

    doc = {
        "meta": {
            "generatedAtEpochMs": epoch_ms(generated_at),
            "versionTag": data.get("version", "catalog.v1"),
            "sha256JsonGz": None,
            "sha256Sqlite": None,
        },
        "demo": bool(data.get("demo", False)),
        "sourceNote": data.get("sourceNote", "zdroj: veřejný kurátorovaný katalog llm-connect-catalog"),
        "models": models,
    }

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "catalog.v1.json"
    gz_path = out_dir / "catalog.v1.json.gz"

    json_bytes = (json.dumps(doc, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    gz_bytes = gzip.compress(json_bytes, compresslevel=9, mtime=0)
    digest = hashlib.sha256(gz_bytes).hexdigest()

    doc["meta"]["sha256JsonGz"] = digest
    json_path.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    gz_path.write_bytes(gz_bytes)
    (out_dir / "catalog.v1.json.gz.sha256").write_text(f"{digest}  catalog.v1.json.gz\n", encoding="utf-8")

    print(f"catalog: {doc['meta']['versionTag']} demo={doc['demo']} models={len(models)} generated_at={generated_at}")
    print(f"json:    {json_path}")
    print(f"json.gz: {gz_path} sha256={digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
