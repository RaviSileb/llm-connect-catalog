#!/usr/bin/env python3
"""Validate src/curated.json and build dist/catalog.v1.json (+ .gz + .sha256).

Stdlib only, deterministic output (gzip mtime=0). The .gz contains the JSON
with meta.sha256JsonGz=null (same convention as the LLM Connect pipeline);
the digest of the .gz file is then written into the served JSON meta.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import re
from datetime import date, datetime, timezone
from pathlib import Path

ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*$")
ISO_UTC_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$")
CUTOFF_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")

TOP_KEYS = {"generatedAt", "version", "demo", "sourceNote", "models"}
ENTRY_KEYS = {"model", "capabilities", "pricing", "officialScores", "localInstance"}
MODEL_KEYS = {
    "id", "canonicalName", "provider", "family", "releaseDate", "knowledgeCutoff",
    "contextWindowTokens", "maxOutputTokens", "architectureType", "parameterCountB",
    "isOpenWeights", "zdrAvailable", "lifecycleStatus", "subscriptionTier", "accessNote",
    "recommendedUse", "strengths", "limitations", "tags", "recommendedTemperature",
    "recommendedTopP", "recommendedRepetitionPenalty", "recommendedMaxTokens",
}
CAPABILITY_KEYS = {"vision", "audioIn", "toolUse", "jsonSchema", "reasoningTokens", "promptCaching"}
PRICING_KEYS = {"channel", "inputPer1m", "outputPer1m", "cacheReadPer1m", "cacheWritePer1m", "wwwTierRequired", "wwwMessageCap"}
SCORE_KEYS = {
    "arenaEloOverall", "arenaEloCoding", "arenaEloHard", "arenaEloMath",
    "sweBenchVerified", "liveCodeBench", "gpqaDiamond", "math500", "ruler128k",
    "medianTps", "medianTtftMs", "sourceUpdatedAt",
}
PERCENT_SCORES = {"sweBenchVerified", "liveCodeBench", "gpqaDiamond", "math500", "ruler128k"}
POSITIVE_SCORES = {"arenaEloOverall", "arenaEloCoding", "arenaEloHard", "arenaEloMath", "medianTps", "medianTtftMs"}


def _is_num(val: object) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool)


def validate_catalog(data: object) -> list[str]:
    errors: list[str] = []
    if not isinstance(data, dict):
        return ["Top-level JSON must be an object"]

    unknown_top = set(data) - TOP_KEYS
    if unknown_top:
        errors.append(f"Unknown top-level keys: {sorted(unknown_top)}")

    if data.get("version") != "catalog.v1":
        errors.append(f"version must be 'catalog.v1', got {data.get('version')!r}")

    gen = data.get("generatedAt")
    if not isinstance(gen, str) or not ISO_UTC_RE.match(gen):
        errors.append(f"generatedAt must be ISO-8601 UTC (…Z), got {gen!r}")
    else:
        try:
            epoch_ms(gen)
        except ValueError as exc:
            errors.append(f"generatedAt invalid timestamp: {exc}")

    is_demo = bool(data.get("demo", False))
    models = data.get("models")
    if not isinstance(models, list) or not models:
        errors.append("models must be a non-empty array")
        return errors

    seen_ids: set[str] = set()
    for idx, entry in enumerate(models):
        prefix = f"models[{idx}]"
        if not isinstance(entry, dict):
            errors.append(f"{prefix}: must be an object")
            continue

        unknown_entry = set(entry) - ENTRY_KEYS
        if unknown_entry:
            errors.append(f"{prefix}: unknown keys {sorted(unknown_entry)}")

        m = entry.get("model")
        if not isinstance(m, dict):
            errors.append(f"{prefix}.model: must be an object")
            continue

        unknown_m = set(m) - MODEL_KEYS
        if unknown_m:
            errors.append(f"{prefix}.model: unknown keys {sorted(unknown_m)}")

        mid = m.get("id")
        if not isinstance(mid, str) or not ID_RE.match(mid):
            errors.append(f"{prefix}.model.id invalid: {mid!r}")
        elif mid in seen_ids:
            errors.append(f"Duplicate model.id: {mid!r}")
        else:
            seen_ids.add(mid)
            prefix = f"model[{mid}]"

        for req in ("canonicalName", "provider"):
            val = m.get(req)
            if not isinstance(val, str) or not val.strip():
                errors.append(f"{prefix}.model.{req} must be a non-empty string")

        arch = m.get("architectureType", "DENSE")
        if arch not in ("DENSE", "MOE"):
            errors.append(f"{prefix}.model.architectureType invalid: {arch!r}")

        lifecycle = m.get("lifecycleStatus", "ACTIVE")
        if lifecycle not in ("ACTIVE", "DEPRECATED", "UNAVAILABLE"):
            errors.append(f"{prefix}.model.lifecycleStatus invalid: {lifecycle!r}")
        elif lifecycle != "ACTIVE" and not (isinstance(m.get("accessNote"), str) and m["accessNote"].strip()):
            errors.append(f"{prefix}: {lifecycle} model must explain reason/successor in accessNote")

        rel = m.get("releaseDate")
        if rel is not None:
            if not isinstance(rel, str):
                errors.append(f"{prefix}.model.releaseDate must be string or null")
            else:
                try:
                    date.fromisoformat(rel)
                except ValueError:
                    errors.append(f"{prefix}.model.releaseDate invalid YYYY-MM-DD: {rel!r}")

        cutoff = m.get("knowledgeCutoff")
        if cutoff is not None and (not isinstance(cutoff, str) or not CUTOFF_RE.match(cutoff)):
            errors.append(f"{prefix}.model.knowledgeCutoff invalid YYYY-MM: {cutoff!r}")

        for int_key in ("contextWindowTokens", "maxOutputTokens", "recommendedMaxTokens"):
            val = m.get(int_key)
            if val is not None and (isinstance(val, bool) or not isinstance(val, int) or val < 0):
                errors.append(f"{prefix}.model.{int_key} must be non-negative int or null")

        pb = m.get("parameterCountB")
        if pb is not None and (not _is_num(pb) or pb < 0):
            errors.append(f"{prefix}.model.parameterCountB must be >= 0 or null")

        for list_key in ("strengths", "limitations", "tags"):
            lv = m.get(list_key)
            if lv is not None and (not isinstance(lv, list) or not all(isinstance(x, str) for x in lv)):
                errors.append(f"{prefix}.model.{list_key} must be array of strings")

        caps = entry.get("capabilities")
        if caps is not None:
            if not isinstance(caps, dict):
                errors.append(f"{prefix}.capabilities must be an object")
            else:
                unknown_c = set(caps) - CAPABILITY_KEYS
                if unknown_c:
                    errors.append(f"{prefix}.capabilities: unknown keys {sorted(unknown_c)}")
                for ck, cv in caps.items():
                    if not isinstance(cv, bool):
                        errors.append(f"{prefix}.capabilities.{ck} must be boolean")

        pricing = entry.get("pricing")
        if pricing is not None:
            if not isinstance(pricing, dict):
                errors.append(f"{prefix}.pricing must be an object")
            else:
                unknown_p = set(pricing) - PRICING_KEYS
                if unknown_p:
                    errors.append(f"{prefix}.pricing: unknown keys {sorted(unknown_p)}")
                ch = pricing.get("channel", "API")
                if ch not in ("API", "LOCAL", "WWW"):
                    errors.append(f"{prefix}.pricing.channel invalid: {ch!r}")
                for pk in ("inputPer1m", "outputPer1m", "cacheReadPer1m", "cacheWritePer1m"):
                    pv = pricing.get(pk)
                    if pv is not None and (not _is_num(pv) or pv < 0):
                        errors.append(f"{prefix}.pricing.{pk} must be >= 0 or null")

        scores = entry.get("officialScores")
        if scores is not None:
            if not isinstance(scores, dict):
                errors.append(f"{prefix}.officialScores must be an object")
            else:
                unknown_s = set(scores) - SCORE_KEYS
                if unknown_s:
                    errors.append(f"{prefix}.officialScores: unknown keys {sorted(unknown_s)}")
                for sk in PERCENT_SCORES:
                    sv = scores.get(sk)
                    if sv is not None and (not _is_num(sv) or not (0 <= sv <= 100)):
                        errors.append(f"{prefix}.officialScores.{sk} must be in 0..100 or null")
                for sk in POSITIVE_SCORES:
                    sv = scores.get(sk)
                    if sv is not None and (not _is_num(sv) or sv < 0):
                        errors.append(f"{prefix}.officialScores.{sk} must be >= 0 or null")
                src_upd = scores.get("sourceUpdatedAt")
                if not is_demo and isinstance(src_upd, str) and "mockup" in src_upd.lower():
                    errors.append(f"{prefix}.officialScores.sourceUpdatedAt contains 'mockup' in non-demo catalog")

        local_inst = entry.get("localInstance")
        if local_inst is not None and not is_demo:
            errors.append(f"{prefix}.localInstance must be null in public non-demo catalog")

    return errors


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
    parser.add_argument("--check", action="store_true", help="validate src only without writing dist/")
    args = parser.parse_args()

    data = json.loads(Path(args.src).read_text(encoding="utf-8"))
    errors = validate_catalog(data)
    if errors:
        for err in errors:
            print(f"ERROR: {err}")
        return 1

    if args.check:
        print(f"validation ok: models={len(data['models'])}")
        return 0

    generated_at = args.generated_at or data.get("generatedAt") or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    models = [normalize(m) for m in data["models"]]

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
