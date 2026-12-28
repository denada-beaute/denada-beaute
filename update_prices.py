#!/usr/bin/env python3
"""DENADA BEAUTÉ — mise à jour quotidienne des prix, stocks et visuels."""
from __future__ import annotations

import csv
import datetime as dt
import gzip
import io
import json
import os
import re
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo
import xml.etree.ElementTree as ET

try:
    from bs4 import BeautifulSoup
except ImportError:
    BeautifulSoup = None

PARIS = ZoneInfo("Europe/Paris")
TODAY = dt.datetime.now(PARIS).strftime("%d/%m/%Y")
FEED_URL = os.environ.get("AWIN_FEED_URL", "").strip()
HTML_PATH = Path(os.environ.get("INDEX_HTML_PATH", "index.html"))
REQUEST_TIMEOUT = int(os.environ.get("REQUEST_TIMEOUT", "20"))
MAX_COMPETITOR_CHECKS = int(os.environ.get("MAX_COMPETITOR_CHECKS", "120"))

ARRAYS = {
    "embeddedCatalogueData": re.compile(
        r"(const\s+embeddedCatalogueData\s*=\s*)(\[.*?\])(\s*;)", re.S
    ),
    "embeddedOffersData": re.compile(
        r"(const\s+embeddedOffersData\s*=\s*)(\[.*?\])(\s*;)", re.S
    ),
}
EAN_FIELDS = ("product_gtin", "productgtin", "gtin", "gtin13", "ean", "product_ean", "productean", "merchant_product_id")
PRICE_FIELDS = ("search_price", "price", "store_price", "product_price", "price_inc_vat", "price_with_tax")
STOCK_FIELDS = ("in_stock", "stock_status", "availability", "is_available", "stock")
URL_FIELDS = ("aw_deep_link", "awdeeplink", "deep_link", "product_url", "url")
MERCHANT_FIELDS = ("merchant_name", "merchantname", "merchant", "advertiser_name", "advertiser")

def key(s: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s).lower())

def first(row: dict, fields: tuple[str, ...]) -> Any:
    values = {key(k): v for k, v in row.items()}
    for f in fields:
        v = values.get(key(f))
        if v is not None and str(v).strip():
            return v
    return None

def money(value: Any) -> float | None:
    if value is None:
        return None
    s = str(value).strip().replace("\xa0", "").replace("€", "").replace("EUR", "").replace(" ", "")
    if not s:
        return None
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".") if s.rfind(",") > s.rfind(".") else s.replace(",", "")
    else:
        s = s.replace(",", ".")
    s = re.sub(r"[^0-9.]", "", s)
    try:
        n = float(s)
        return round(n, 2) if n > 0 else None
    except ValueError:
        return None

def ean(value: Any) -> str | None:
    if value is None:
        return None
    digits = re.sub(r"\D", "", str(value))
    return digits if len(digits) in (8, 12, 13, 14) else None

def stock(value: Any) -> str | None:
    if value is None:
        return None
    s = str(value).strip().casefold()
    if any(x in s for x in ("out of stock", "out_of_stock", "unavailable", "rupture", "indisponible", "épuisé", "epuise", "false", "no", "0")):
        return "Rupture de stock"
    if any(x in s for x in ("in stock", "instock", "available", "en stock", "disponible", "true", "yes", "1")):
        return "En stock"
    return None

def get_bytes(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; DENADA-PriceBot/1.0)", "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=90) as r:
        data = r.read()
    if data[:2] == b"\x1f\x8b":
        data = gzip.decompress(data)
    if data[:4] == b"PK\x03\x04":
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            names = [n for n in z.namelist() if n.lower().endswith((".csv", ".tsv", ".txt", ".xml"))]
            if not names:
                raise RuntimeError("Archive Awin sans CSV/TSV/XML.")
            data = z.read(names[0])
    if not data:
        raise RuntimeError("Flux Awin vide.")
    return data

def decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "utf-16", "cp1252", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            pass
    raise RuntimeError("Encodage du flux non reconnu.")

def load_feed(data: bytes) -> list[dict]:
    text = decode(data).strip()
    if text.startswith("<"):
        root = ET.fromstring(text)
        rows = []
        for node in root.iter():
            children = list(node)
            row = {c.tag.split("}")[-1]: (c.text or "").strip() for c in children if not list(c)}
            if row:
                rows.append(row)
        return rows
    try:
        dialect = csv.Sniffer().sniff(text[:8192], delimiters=";,\t|")
    except csv.Error:
        dialect = csv.excel
        dialect.delimiter = ";"
    return [dict(r) for r in csv.DictReader(io.StringIO(text), dialect=dialect) if r]

def feed_index(rows: list[dict]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for r in rows:
        code = ean(first(r, EAN_FIELDS))
        amount = money(first(r, PRICE_FIELDS))
        if not code or amount is None:
            continue
        out.setdefault(code, []).append({
            "price": amount,
            "seller": str(first(r, MERCHANT_FIELDS) or "").strip(),
            "stock": stock(first(r, STOCK_FIELDS)),
            "url": str(first(r, URL_FIELDS) or "").strip(),
        })
    return out

def merchant_match(feed_seller: str, offer_seller: str) -> bool:
    a, b = key(feed_seller), key(offer_seller)
    return bool(a and b and (a in b or b in a))

def choose_awin(candidates: list[dict], seller: str) -> dict | None:
    matches = [r for r in candidates if merchant_match(r["seller"], seller)]
    if not matches:
        return None
    return min(matches, key=lambda x: x["price"])

def jsonld_products(soup) -> list[dict]:
    found = []
    for tag in soup.find_all("script", attrs={"type": re.compile("ld\\+json", re.I)}):
        raw = tag.string or tag.get_text()
        try:
            obj = json.loads(raw)
        except Exception:
            continue
        stack = obj if isinstance(obj, list) else [obj]
        while stack:
            item = stack.pop()
            if isinstance(item, list):
                stack.extend(item)
            elif isinstance(item, dict):
                if "@graph" in item:
                    stack.append(item["@graph"])
                typ = item.get("@type", [])
                if isinstance(typ, str):
                    typ = [typ]
                if any(str(t).lower() == "product" for t in typ):
                    found.append(item)
                if isinstance(item.get("offers"), list):
                    stack.extend(item["offers"])
    return found

def extract_page_data(url: str) -> tuple[float | None, str | None, str | None]:
    if not BeautifulSoup:
        return None, None, None
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36", "Accept-Language": "fr-FR,fr;q=0.9"})
    with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT) as response:
        if response.status != 200:
            return None, None, None
        body = response.read(2_500_000)
    soup = BeautifulSoup(body, "html.parser")
    prices, stocks = [], []
    og_img = None
    for product in jsonld_products(soup):
        offers = product.get("offers", [])
        if isinstance(offers, dict):
            offers = [offers]
        for offer in offers:
            if not isinstance(offer, dict):
                continue
            p = money(offer.get("price") or offer.get("lowPrice"))
            if p:
                prices.append(p)
            st = stock(offer.get("availability"))
            if st:
                stocks.append(st)
    for tag in soup.find_all("meta"):
        prop = (tag.get("property") or tag.get("name") or "").lower()
        content = tag.get("content")
        if not content:
            continue
        if prop == "og:image" and content.startswith("https://") and not og_img:
            og_img = content.strip()
        if prop in ("product:price:amount", "og:price:amount", "twitter:data1"):
            p = money(content)
            if p:
                prices.append(p)
        if prop in ("product:availability", "og:availability"):
            st = stock(content)
            if st:
                stocks.append(st)
    page_price = min(prices) if prices and len(set(prices)) == 1 else None
    page_stock = "Rupture de stock" if "Rupture de stock" in stocks and "En stock" not in stocks else ("En stock" if "En stock" in stocks and "Rupture de stock" not in stocks else None)
    return page_price, page_stock, og_img

def update_date_text(html: str) -> str:
    months = ("janvier", "février", "mars", "avril", "mai", "juin",
              "juillet", "août", "septembre", "octobre", "novembre", "décembre")
    now = dt.datetime.now(PARIS)
    french_date = f"{now.day} {months[now.month - 1]} {now.year}"
    return re.sub(
        r"Prix relevés le \d{1,2} [a-zéû]+ \d{4}",
        "Prix relevés le " + french_date,
        html,
        flags=re.I,
    )

def main() -> None:
    if not HTML_PATH.exists():
        raise RuntimeError(f"Fichier absent : {HTML_PATH}")
    original = HTML_PATH.read_text(encoding="utf-8")
    matches = {name: rx.search(original) for name, rx in ARRAYS.items()}
    if not all(matches.values()):
        raise RuntimeError("Déclarations embeddedCatalogueData / embeddedOffersData introuvables dans index.html.")
    catalogue = json.loads(matches["embeddedCatalogueData"].group(2))
    offers = json.loads(matches["embeddedOffersData"].group(2))
    if not isinstance(catalogue, list) or not isinstance(offers, list) or len(catalogue) < 100:
        raise RuntimeError("Données intégrées invalides ; arrêt sans modification.")

    awin_map = {}
    if FEED_URL:
        awin_rows = load_feed(get_bytes(FEED_URL))
        awin_map = feed_index(awin_rows)

    changed_awin = changed_competitors = checked_competitors = 0
    found_images: dict[str, str] = {}
    warnings = []
    for offer in offers:
        pid = str(offer.get("productId", ""))
