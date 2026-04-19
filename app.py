# -*- coding: utf-8 -*-
"""Flask API: text query + filter panel -> product list."""
from __future__ import annotations

import json
import re
import sqlite3
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import quote

_APP_DIR = Path(__file__).resolve().parent
if str(_APP_DIR) not in sys.path:
    sys.path.insert(0, str(_APP_DIR))

from flask import Flask, Response, jsonify, request, send_from_directory
from flask_cors import CORS

import device_db
import rag_retrieval

# Явные пути: при запуске через runpy/server_app.py __name__ == "__main__"
# и Flask иначе берёт root_path от server_app.py — static оказывается не там.
app = Flask(
    __name__,
    root_path=str(_APP_DIR),
    static_folder=str(_APP_DIR / "static"),
    static_url_path="",
)
CORS(app)

_CATALOG_PATH = Path(__file__).resolve().parent / "catalog.json"
MOCK_CATALOG: List[Dict[str, Any]] = json.loads(_CATALOG_PATH.read_text(encoding="utf-8"))


def extract_budget_rub(text: str) -> Optional[int]:
    t = text.lower().replace(" ", "")
    m = re.search(r"(\d+)\s*tys", t)
    if m:
        return int(m.group(1)) * 1000
    m = re.search(r"(\d{4,6})\s*rub", t)
    if m:
        return int(m.group(1))
    m = re.search(r"do(\d{4,6})", t)
    if m:
        return int(m.group(1))
    m = re.search(r"(\d+)\s*\u0442\u044b\u0441", t)
    if m:
        return int(m.group(1)) * 1000
    m = re.search(r"(\d{4,6})\s*\u0440\u0443\u0431", t)
    if m:
        return int(m.group(1))
    m = re.search(r"\u0434\u043e(\d{4,6})", t)
    if m:
        return int(m.group(1))
    return None


def extract_keywords_ru(text: str) -> List[str]:
    lowered = text.lower()
    found: List[str] = []
    mapping = [
        ("\u0442\u0435\u043b\u0435\u0444\u043e\u043d", "\u0441\u043c\u0430\u0440\u0442\u0444\u043e\u043d"),
        ("\u0441\u043c\u0430\u0440\u0442\u0444\u043e\u043d", "\u0441\u043c\u0430\u0440\u0442\u0444\u043e\u043d"),
        ("\u043d\u0430\u0443\u0448\u043d\u0438\u043a", "\u043d\u0430\u0443\u0448\u043d\u0438\u043a\u0438"),
        ("\u043c\u043e\u043d\u0438\u0442\u043e\u0440", "\u043c\u043e\u043d\u0438\u0442\u043e\u0440"),
        ("\u0442\u0435\u043b\u0435\u0432\u0438\u0437\u043e\u0440", "\u0442\u0435\u043b\u0435\u0432\u0438\u0437\u043e\u0440"),
        ("\u0442\u0432 ", "\u0442\u0435\u043b\u0435\u0432\u0438\u0437\u043e\u0440"),
        ("\u043a\u043b\u0430\u0432\u0438\u0430\u0442\u0443\u0440", "\u043a\u043b\u0430\u0432\u0438\u0430\u0442\u0443\u0440\u0430"),
        ("\u043c\u044b\u0448", "\u043c\u044b\u0448\u044c"),
        ("\u043f\u043b\u0430\u043d\u0448\u0435\u0442", "\u043f\u043b\u0430\u043d\u0448\u0435\u0442"),
        ("\u043f\u0440\u043e\u0446\u0435\u0441\u0441\u043e\u0440", "\u043f\u0440\u043e\u0438\u0437\u0432\u043e\u0434\u0438\u0442\u0435\u043b\u044c\u043d\u043e\u0441\u0442\u044c"),
        ("\u043d\u043e\u0443\u0442\u0431\u0443\u043a", "\u043d\u043e\u0443\u0442\u0431\u0443\u043a"),
        ("macbook", "\u043d\u043e\u0443\u0442\u0431\u0443\u043a"),
        ("\u043c\u0430\u043a\u0431\u0443\u043a", "\u043d\u043e\u0443\u0442\u0431\u0443\u043a"),
        ("\u0447\u0430\u0441\u044b", "\u0441\u043c\u0430\u0440\u0442-\u0447\u0430\u0441\u044b"),
        ("smartwatch", "\u0441\u043c\u0430\u0440\u0442-\u0447\u0430\u0441\u044b"),
        ("\u0431\u0440\u0430\u0441\u043b\u0435\u0442", "\u0444\u0438\u0442\u043d\u0435\u0441-\u0442\u0440\u0435\u043a\u0435\u0440"),
        ("\u043c\u0438\u043a\u0440\u043e\u0444\u043e\u043d", "\u043c\u0438\u043a\u0440\u043e\u0444\u043e\u043d"),
        ("\u043a\u043e\u043b\u043e\u043d\u043a\u0430", "\u043f\u043e\u0440\u0442\u0430\u0442\u0438\u0432\u043d\u0430\u044f \u043a\u043e\u043b\u043e\u043d\u043a\u0430"),
    ]
    for needle, label in mapping:
        if needle in lowered and label not in found:
            found.append(label)
    return found


def extract_brand_hint(text: str) -> str:
    """Podstroka dlya poiska po brendu (panel ili tekst zaprosa)."""
    low = text.casefold()
    aliases = [
        ("samsung", "samsung"),
        ("\u0441\u0430\u043c\u0441\u0443\u043d\u0433", "samsung"),
        ("sony", "sony"),
        ("\u0441\u043e\u043d\u0438", "sony"),
        ("lg", "lg"),
        ("apple", "apple"),
        ("\u044d\u043f\u043f\u043b", "apple"),
        ("asus", "asus"),
        ("\u0430\u0441\u0443\u0441", "asus"),
        ("lenovo", "lenovo"),
        ("\u043b\u0435\u043d\u043e\u0432\u043e", "lenovo"),
        ("xiaomi", "xiaomi"),
        ("redmi", "xiaomi"),
        ("\u0441\u044f\u043e\u043c\u0438", "xiaomi"),
        ("hp", "hp"),
        ("\u044d\u0439\u0447\u043f\u0438", "hp"),
        ("dell", "dell"),
        ("\u0434\u0435\u043b\u043b", "dell"),
        ("logitech", "logitech"),
        ("keychron", "keychron"),
        ("\u044f\u043d\u0434\u0435\u043a\u0441", "\u044f\u043d\u0434\u0435\u043a\u0441"),
        ("yandex", "\u044f\u043d\u0434\u0435\u043a\u0441"),
    ]
    for needle, token in aliases:
        if needle in low:
            return token
    return ""


def infer_category_from_text(text: str) -> Optional[str]:
    lowered = text.lower()
    if any(
        x in lowered
        for x in (
            "\u043d\u043e\u0443\u0442\u0431\u0443\u043a",
            "macbook",
            "\u043c\u0430\u043a\u0431\u0443\u043a",
            "\u043b\u044d\u043f\u0442\u043e\u043f",
            "notebook",
        )
    ):
        return "laptops"
    if any(
        x in lowered
        for x in (
            "\u043d\u0430\u0443\u0448\u043d\u0438\u043a",
            "\u043a\u043e\u043b\u043e\u043d\u043a",
            "\u043c\u0438\u043a\u0440\u043e\u0444\u043e\u043d",
            "\u0430\u0443\u0434\u0438\u043e",
            "\u0437\u0432\u0443\u043a",
        )
    ):
        return "audio"
    if any(
        x in lowered
        for x in (
            "\u043c\u043e\u043d\u0438\u0442\u043e\u0440",
            "\u0434\u0438\u0441\u043f\u043b\u0435\u0439",
            "\u044d\u043a\u0440\u0430\u043d",
        )
    ):
        return "displays"
    if "\u0442\u0435\u043b\u0435\u0432\u0438\u0437\u043e\u0440" in lowered and "\u043c\u043e\u043d\u0438\u0442\u043e\u0440" not in lowered:
        return "tvs"
    if re.search(r"(^|[\s,.;])\u0442\u0432([\s,.;]|$)", lowered) and "\u043c\u043e\u043d\u0438\u0442\u043e\u0440" not in lowered:
        return "tvs"
    if any(
        x in lowered
        for x in (
            "\u043a\u043b\u0430\u0432\u0438\u0430\u0442\u0443\u0440",
            "\u043c\u044b\u0448",
            "\u043f\u0435\u0440\u0438\u0444\u0435\u0440\u0438",
            "\u0432\u0435\u0431-\u043a\u0430\u043c\u0435\u0440",
        )
    ):
        return "peripherals"
    if "\u043f\u043b\u0430\u043d\u0448\u0435\u0442" in lowered:
        return "tablets"
    if any(x in lowered for x in ("\u0442\u0435\u043b\u0435\u0444\u043e\u043d", "\u0441\u043c\u0430\u0440\u0442\u0444\u043e\u043d")):
        return "smartphones"
    if any(
        x in lowered
        for x in (
            "smartwatch",
            "\u0441\u043c\u0430\u0440\u0442-\u0447\u0430\u0441\u044b",
            "\u0447\u0430\u0441\u044b",
            "\u0431\u0440\u0430\u0441\u043b\u0435\u0442",
            "wearable",
        )
    ):
        return "wearables"
    if any(
        x in lowered
        for x in (
            "\u0430\u043a\u0441\u0435\u0441\u0441\u0443\u0430\u0440",
            "usb-\u0445\u0430\u0431",
            "\u0434\u043e\u043a-\u0441\u0442\u0430\u043d\u0446\u0438",
            "\u043f\u043e\u0434\u0441\u0442\u0430\u0432\u043a\u0430 \u0434\u043b\u044f \u043d\u043e\u0443\u0442\u0431\u0443\u043a\u0430",
        )
    ):
        return "pc_accessories"
    return None


def normalize_filters(raw: Any) -> Dict[str, Any]:
    if not isinstance(raw, dict):
        raw = {}
    out: Dict[str, Any] = {
        "category": (raw.get("category") or "any").strip().lower(),
        "max_price": raw.get("max_price"),
        "min_rating": raw.get("min_rating"),
        "features": raw.get("features") or [],
        "brand_query": (raw.get("brand_query") or "").strip(),
    }
    if out["category"] not in (
        "any",
        "smartphones",
        "tablets",
        "audio",
        "displays",
        "peripherals",
        "laptops",
        "tvs",
        "wearables",
        "pc_accessories",
    ):
        out["category"] = "any"
    try:
        if out["max_price"] is not None:
            out["max_price"] = int(out["max_price"])
    except (TypeError, ValueError):
        out["max_price"] = None
    try:
        out["min_rating"] = float(out["min_rating"] or 0)
    except (TypeError, ValueError):
        out["min_rating"] = 0.0
    if not isinstance(out["features"], list):
        out["features"] = []
    out["features"] = [str(f).strip() for f in out["features"] if str(f).strip()]
    return out


def item_matches_filters(item: Dict[str, Any], flt: Dict[str, Any]) -> bool:
    if flt.get("category") and flt["category"] != "any":
        if item.get("category_key") != flt["category"]:
            return False
    max_price = flt.get("max_price")
    if max_price is not None and int(item["price_rub"]) > int(max_price):
        return False
    min_rating = float(flt.get("min_rating") or 0)
    if min_rating > 0 and float(item["avg_rating"]) < min_rating - 1e-9:
        return False
    item_feats: List[str] = list(item.get("features") or [])
    for need in flt.get("features") or []:
        if need not in item_feats:
            return False
    bq = (flt.get("brand_query") or "").strip()
    if bq:
        hay = ((item.get("brand") or "") + " " + (item.get("title") or "")).casefold()
        if bq.casefold() not in hay:
            return False
    return True


def _sqlite_row_to_item(row: sqlite3.Row) -> Dict[str, Any]:
    return {
        "id": "db%d" % int(row["id"]),
        "brand": row["brand"],
        "title": row["title"],
        "category_key": row["category_key"],
        "category": row["category_label"],
        "price_rub": int(row["price_rub"]),
        "avg_rating": float(row["avg_rating"]),
        "reviews_count": int(row["reviews_count"]),
        "highlights": json.loads(row["highlights_json"]),
        "features": json.loads(row["features_json"]),
        "specs_text": row["specs_text"],
    }


def _catalog_from_database(
    query: str,
    flt_effective: Dict[str, Any],
    flt: Dict[str, Any],
    budget: Optional[int],
) -> tuple[List[Dict[str, Any]], bool, Dict[str, Any]]:
    conn = device_db.connect()
    try:
        ranked = rag_retrieval.search_device_ids(conn, query, limit=450)
        if not ranked:
            cur = conn.execute("SELECT id FROM devices ORDER BY RANDOM() LIMIT 450")
            ranked = [(int(r["id"]), 0.0) for r in cur.fetchall()]
        ordered_ids = [i for i, _ in ranked]
        rows = rag_retrieval.fetch_devices_by_ids(conn, ordered_ids)
        pos = {rid: j for j, rid in enumerate(ordered_ids)}
        rows.sort(key=lambda r: pos[int(r["id"])])
        pool = [_sqlite_row_to_item(r) for r in rows]

        candidates = [p for p in pool if item_matches_filters(p, flt_effective)]
        if budget is not None:
            cap = int(budget * 1.1)
            budget_filtered = [p for p in candidates if p["price_rub"] <= cap]
            if budget_filtered:
                candidates = budget_filtered

        if not candidates:
            candidates = [p for p in pool if item_matches_filters(p, flt)]
            if budget is not None:
                cap = int(budget * 1.1)
                bf = [p for p in candidates if p["price_rub"] <= cap]
                if bf:
                    candidates = bf

        relaxed = False
        if not candidates:
            relaxed = True
            cur = conn.execute("SELECT * FROM devices ORDER BY RANDOM() LIMIT 500")
            pool2 = [_sqlite_row_to_item(r) for r in cur.fetchall()]
            candidates = pool2
            if budget is not None:
                cap = int(budget * 1.1)
                bf = [p for p in candidates if p["price_rub"] <= cap]
                if bf:
                    candidates = bf
            candidates = candidates[:12]

        snip_ids = ordered_ids[:14]
        sn_rows = rag_retrieval.fetch_devices_by_ids(conn, snip_ids)
        smap = {int(r["id"]): r for r in sn_rows}
        snippets: List[Dict[str, Any]] = []
        for rid in snip_ids:
            r = smap.get(rid)
            if not r:
                continue
            tx = str(r["specs_text"])
            snippets.append(
                {
                    "title": r["title"],
                    "brand": r["brand"],
                    "category": r["category_label"],
                    "fragment": (tx[:360] + "…") if len(tx) > 360 else tx,
                }
            )
            if len(snippets) >= 4:
                break

        rag_meta: Dict[str, Any] = {
            "engine": "sqlite_fts5_bm25",
            "documents_indexed": device_db.device_count(conn),
            "retrieval_hits": len(ranked),
            "snippets": snippets,
        }
        return candidates, relaxed, rag_meta
    finally:
        conn.close()


def wildberries_search_url(brand: str, title: str, price_rub: int) -> str:
    q = f"{brand} {title.strip()} {price_rub} \u0440\u0443\u0431".strip()
    return "https://www.wildberries.ru/catalog/0/search.aspx?search=" + quote(q)


def public_item(item: Dict[str, Any]) -> Dict[str, Any]:
    out = {k: v for k, v in item.items() if k not in ("category_key", "specs_text")}
    st = str(item.get("specs_text") or "")
    if st:
        ex = st[:420]
        if len(st) > 420:
            ex += "…"
        out["specs_excerpt"] = ex
    out["url"] = wildberries_search_url(
        str(item.get("brand") or ""),
        str(item.get("title", "")),
        int(item.get("price_rub", 0)),
    )
    return out


@app.route("/")
def index():
    path = Path(app.static_folder) / "index.html"
    html = path.read_text(encoding="utf-8")
    return Response(html, mimetype="text/html")


@app.get("/api/catalog_status")
def catalog_status():
    n = device_db.device_count() if device_db.db_ready() else 0
    return jsonify(
        {
            "devices_in_db": n,
            "rag": "sqlite_fts5_bm25" if n else None,
            "build_hint": "python scripts/build_device_db.py --count 50000",
        }
    )


@app.post("/api/recommend")
def recommend():
    data = request.get_json(silent=True) or {}
    query = (data.get("query") or "").strip()
    if not query:
        return jsonify({"error": "\u0412\u0432\u0435\u0434\u0438\u0442\u0435 \u043e\u043f\u0438\u0441\u0430\u043d\u0438\u0435"}), 400

    flt = normalize_filters(data.get("filters"))
    budget = extract_budget_rub(query)
    keywords_ru = extract_keywords_ru(query)

    inferred = infer_category_from_text(query)
    effective_category = flt["category"]
    if effective_category == "any" and inferred:
        effective_category = inferred

    brand_panel = (flt.get("brand_query") or "").strip()
    brand_text = extract_brand_hint(query)
    effective_brand = brand_panel or brand_text
    flt_effective = {**flt, "category": effective_category, "brand_query": effective_brand}

    rag_meta: Optional[Dict[str, Any]] = None
    if device_db.db_ready():
        candidates, relaxed, rag_meta = _catalog_from_database(query, flt_effective, flt, budget)
    else:
        candidates = [p for p in MOCK_CATALOG if item_matches_filters(p, flt_effective)]

        if budget is not None:
            cap = int(budget * 1.1)
            budget_filtered = [p for p in candidates if p["price_rub"] <= cap]
            if budget_filtered:
                candidates = budget_filtered

        if not candidates:
            candidates = [p for p in MOCK_CATALOG if item_matches_filters(p, flt)]
            if budget is not None:
                cap = int(budget * 1.1)
                bf = [p for p in candidates if p["price_rub"] <= cap]
                if bf:
                    candidates = bf

        relaxed = False
        if not candidates:
            relaxed = True
            candidates = list(MOCK_CATALOG)
            if budget is not None:
                cap = int(budget * 1.1)
                bf = [p for p in candidates if p["price_rub"] <= cap]
                if bf:
                    candidates = bf
            candidates = candidates[:5]

    items_out = [public_item(p) for p in candidates[:8]]
    if not items_out:
        if device_db.db_ready():
            conn = device_db.connect()
            try:
                cur = conn.execute("SELECT * FROM devices ORDER BY RANDOM() LIMIT 8")
                items_out = [public_item(_sqlite_row_to_item(r)) for r in cur.fetchall()]
            finally:
                conn.close()
        else:
            items_out = [public_item(p) for p in MOCK_CATALOG[:8]]

    cat_label = {
        "any": "\u043b\u044e\u0431\u0430\u044f",
        "smartphones": "\u0441\u043c\u0430\u0440\u0442\u0444\u043e\u043d\u044b",
        "tablets": "\u043f\u043b\u0430\u043d\u0448\u0435\u0442\u044b",
        "audio": "\u0430\u0443\u0434\u0438\u043e",
        "displays": "\u043c\u043e\u043d\u0438\u0442\u043e\u0440\u044b",
        "peripherals": "\u043f\u0435\u0440\u0438\u0444\u0435\u0440\u0438\u044f \u041f\u041a",
        "laptops": "\u043d\u043e\u0443\u0442\u0431\u0443\u043a\u0438",
        "tvs": "\u0442\u0435\u043b\u0435\u0432\u0438\u0437\u043e\u0440\u044b",
        "wearables": "\u0441\u043c\u0430\u0440\u0442-\u0447\u0430\u0441\u044b \u0438 \u0431\u0440\u0430\u0441\u043b\u0435\u0442\u044b",
        "pc_accessories": "\u0430\u043a\u0441\u0435\u0441\u0441\u0443\u0430\u0440\u044b \u0434\u043b\u044f \u041f\u041a",
    }.get(effective_category, effective_category)

    notes = "\u0414\u0435\u043c\u043e: \u0444\u0438\u043b\u044c\u0442\u0440\u044b \u0438 \u0442\u0435\u043a\u0441\u0442 \u0441\u0443\u0436\u0430\u044e\u0442 \u043a\u0430\u0442\u0430\u043b\u043e\u0433."
    if relaxed:
        notes += " \u041f\u043e\u0434\u0431\u043e\u0440 \u043e\u0441\u043b\u0430\u0431\u043b\u0435\u043d: \u0441\u043e\u0432\u043f\u0430\u0434\u0435\u043d\u0438\u0439 \u043d\u0435 \u0431\u044b\u043b\u043e."
    if rag_meta:
        notes += (
            " RAG: \u043f\u043e\u043b\u043d\u043e\u0442\u0435\u043a\u0441\u0442\u043e\u0432\u044b\u0439 \u043f\u043e\u0438\u0441\u043a (FTS5/BM25) "
            f"\u043f\u043e {rag_meta.get('documents_indexed', 0)} \u043a\u0430\u0440\u0442\u043e\u0447\u043a\u0430\u043c \u0441 \u0445\u0430\u0440\u0430\u043a\u0442\u0435\u0440\u0438\u0441\u0442\u0438\u043a\u0430\u043c\u0438."
        )

    parsed: Dict[str, Any] = {
        "keywords": keywords_ru or ["\u043e\u0431\u0449\u0438\u0439 \u0437\u0430\u043f\u0440\u043e\u0441"],
        "budget_rub": budget,
        "category_effective": cat_label,
        "brand_effective": effective_brand or None,
        "filters_applied": {**flt, "brand_query": effective_brand},
        "notes": notes,
    }
    if rag_meta:
        parsed["rag"] = rag_meta

    disc = "\u0414\u0435\u043c\u043e-\u0434\u0430\u043d\u043d\u044b\u0435."
    if rag_meta:
        disc = (
            f"\u0421\u0438\u043d\u0442\u0435\u0442\u0438\u0447\u0435\u0441\u043a\u0438\u0439 \u043a\u0430\u0442\u0430\u043b\u043e\u0433 "
            f"({rag_meta.get('documents_indexed', 0)} \u0442\u043e\u0432\u0430\u0440\u043e\u0432), \u043d\u0435 \u0440\u0435\u0430\u043b\u044c\u043d\u044b\u0435 \u043e\u0441\u0442\u0430\u0442\u043a\u0438."
        )

    return jsonify(
        {
            "parsed": parsed,
            "items": items_out,
            "disclaimer": disc,
        }
    )


if __name__ == "__main__":
    print("http://127.0.0.1:5000")
    app.run(host="127.0.0.1", port=5000, debug=True)
