#!/usr/bin/env python3
"""
Export ALL vectors from a Pinecone serverless index to CSV.
Requires: pip install pinecone pandas python-dotenv
"""

import os
import math
import pandas as pd
from dotenv import load_dotenv
from pinecone import Pinecone   # HTTP client

# --- Load .env or system environment ---
load_dotenv()

API_KEY = os.getenv("PINECONE_API_KEY")
INDEX_NAME = os.getenv("PINECONE_INDEX_NAME")

if not API_KEY or not INDEX_NAME:
    raise SystemExit("❌ Missing PINECONE_API_KEY or PINECONE_INDEX_NAME in environment")

pc = Pinecone(api_key=API_KEY)

# Describe index and connect to its host
desc = pc.describe_index(INDEX_NAME)
HOST = desc["host"]
index = pc.Index(host=HOST)

PAGE_LIMIT = 50     # list_paginated limit (<100)
FETCH_BATCH = 100   # fetch batch size

def discover_namespaces():
    stats = index.describe_index_stats()
    ns_map = stats.get("namespaces") or {}
    return sorted([k for k in ns_map.keys() if k])

def list_all_ids(namespace=None):
    ids, token = [], None
    while True:
        res = index.list_paginated(
            limit=PAGE_LIMIT,
            pagination_token=token,
            namespace=namespace
        ) if namespace else index.list_paginated(limit=PAGE_LIMIT, pagination_token=token)

        ids.extend([v["id"] for v in res["vectors"]])
        token = (res.get("pagination") or {}).get("next")
        if not token:
            break
    return ids

def clean_val(v):
    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
        return None
    return v

def fetch_rows(ids, namespace=None):
    rows = []
    for i in range(0, len(ids), FETCH_BATCH):
        batch = ids[i:i+FETCH_BATCH]
        resp = index.fetch(ids=batch, namespace=namespace) if namespace else index.fetch(ids=batch)
        vectors = resp.get("vectors", {}) or {}

        for vid, rec in vectors.items():
            md = rec.get("metadata", {}) or {}
            # Clean invalid numbers
            md = {k: clean_val(v) for k, v in md.items()}
            row = {
                "id": vid,
                "namespace": namespace or ""
            }
            # Add metadata keys as extra columns
            for k, v in md.items():
                row[k] = v
            rows.append(row)
    return rows

if __name__ == "__main__":
    print(f"🔑 Index: {INDEX_NAME}")
    print(f"🌐 Host: {HOST}")

    namespaces = discover_namespaces()
    if namespaces:
        print(f"📦 Namespaces: {namespaces}")
    else:
        print("📦 No explicit namespaces (default only)")

    all_rows = []
    for ns in (namespaces or [None]):
        label = ns if ns else "<default>"
        print(f"\n➡️ Exporting namespace: {label}")
        ids = list_all_ids(ns)
        print(f"   Found {len(ids)} vectors")
        if ids:
            rows = fetch_rows(ids, ns)
            all_rows.extend(rows)

    if not all_rows:
        print("⚠️ No vectors found in index.")
        raise SystemExit(0)

    df = pd.DataFrame(all_rows)
    out = "pinecone_export.csv"
    df.to_csv(out, index=False, encoding="utf-8")
    print(f"\n✅ Exported {len(df)} records to {out}")
