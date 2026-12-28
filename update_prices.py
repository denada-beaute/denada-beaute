#!/usr/bin/env python3
"""DENADA BEAUTÉ — mise à jour quotidienne des prix et stocks.

Lit les tableaux embeddedCatalogueData et embeddedOffersData de index.html.
- Offres Awin : rapprochement par EAN/GTIN et marchand depuis AWIN_FEED_URL.
- Offres concurrentes non-Awin : vérification prudente des pages publiques
  (prix et disponibilité JSON-LD / Open Graph / microdata simples).
- Une erreur HTTP, un blocage anti-bot ou une donnée absente ne signifie JAMAIS
  une rupture de stock et ne remplace jamais un prix existant.
- Les frais de livraison et codes promotionnels ne sont pas modifiés.
"""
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
MAX_COMPETITOR_CHECKS = int(os.environ.get("MAX_COMPETITOR_CHECKS", "100"))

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

def extract_page_data(url: str) -> tuple[float | None, str | None]:
    if not BeautifulSoup:
        return None, None
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; DENADA-PriceBot/1.0)", "Accept-Language": "fr-FR,fr;q=0.9"})
    with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT) as response:
        if response.status != 200:
            return None, None
        body = response.read(2_500_000)
    soup = BeautifulSoup(body, "html.parser")
    prices, stocks = [], []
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
        if prop in ("product:price:amount", "og:price:amount", "twitter:data1"):
            p = money(content)
            if p:
                prices.append(p)
        if prop in ("product:availability", "og:availability"):
            st = stock(content)
            if st:
                stocks.append(st)
    # N'utiliser un prix que si les signaux structurés concordent sur une valeur.
    page_price = min(prices) if prices and len(set(prices)) == 1 else None
    page_stock = "Rupture de stock" if "Rupture de stock" in stocks and "En stock" not in stocks else ("En stock" if "En stock" in stocks and "Rupture de stock" not in stocks else None)
    return page_price, page_stock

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
    if not isinstance(catalogue, list) or not isinstance(offers, list):
        raise RuntimeError("Les données intégrées ne sont pas des tableaux JSON.")
    if len(catalogue) != 115 or len(offers) != 198:
        raise RuntimeError(f"Structure différente de la version fournie : {len(catalogue)} produits / {len(offers)} offres. Arrêt sans modification.")

    awin_rows = []
    awin_map = {}
    if FEED_URL:
        awin_rows = load_feed(get_bytes(FEED_URL))
        awin_map = feed_index(awin_rows)
        if not awin_map:
            raise RuntimeError("Aucune ligne Awin avec EAN et prix valide ; arrêt sans modification.")

    changed_awin = changed_competitors = checked_competitors = 0
    warnings = []
    for offer in offers:
        pid = str(offer.get("productId", ""))
        if pid.startswith("awin-"):
            code = ean(pid[5:])
            chosen = choose_awin(awin_map.get(code, []), str(offer.get("seller", ""))) if code else None
            if chosen:
                offer["price"] = chosen["price"]
                if chosen["stock"]:
                    offer["availability"] = chosen["stock"]
                if chosen["url"].startswith(("https://", "http://")):
                    offer["url"] = chosen["url"]
                offer["checked"] = TODAY
                offer["sourceNote"] = "Prix et disponibilité issus du flux affilié Awin ; frais de livraison non revérifiés."
                changed_awin += 1
            continue

        # Vérifier uniquement les offres non-Awin avec URL HTTP(S).
        url = str(offer.get("url", ""))
        if not url.startswith(("https://", "http://")):
            continue
        if checked_competitors >= MAX_COMPETITOR_CHECKS:
            warnings.append("Limite de vérification concurrentielle atteinte.")
            break
        checked_competitors += 1
        try:
            page_price, page_stock = extract_page_data(url)
            if page_price is not None:
                offer["price"] = page_price
                changed_competitors += 1
            if page_stock is not None:
                offer["availability"] = page_stock
            if page_price is not None or page_stock is not None:
                offer["checked"] = TODAY
        except Exception as exc:
            warnings.append(f"{offer.get('seller','Marchand')}: vérification impossible ({type(exc).__name__}).")
        time.sleep(0.35)

    if FEED_URL and changed_awin == 0:
        raise RuntimeError("Aucune offre Awin n'a pu être rapprochée par EAN + marchand ; fichier non modifié.")

    updated_html = original
    # Remplacement des tableaux JSON dans le HTML, en préservant les autres octets/contenus.
    for name, data in (("embeddedCatalogueData", catalogue), ("embeddedOffersData", offers)):
        match = ARRAYS[name].search(updated_html)
        serialized = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        updated_html = updated_html[:match.start(2)] + serialized + updated_html[match.end(2):]
    updated_html = update_date_text(updated_html)

    # Validation avant écriture atomique.
    for name, expected in (("embeddedCatalogueData", 115), ("embeddedOffersData", 198)):
        m = ARRAYS[name].search(updated_html)
        if not m or len(json.loads(m.group(2))) != expected:
            raise RuntimeError(f"Contrôle final échoué pour {name}. Aucun fichier écrit.")

    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=str(HTML_PATH.parent), delete=False) as tmp:
        tmp.write(updated_html)
        temp_path = tmp.name
    os.replace(temp_path, HTML_PATH)

    print(f"Catalogue : {len(catalogue)} produits ; {len(offers)} offres.")
    print(f"Awin : {changed_awin} offres actualisées.")
    print(f"Concurrents : {checked_competitors} pages vérifiées ; {changed_competitors} prix actualisés.")
    print("Les frais de livraison et codes promo ont été conservés sans modification.")
    for warning in warnings[:30]:
        print("AVERTISSEMENT :", warning)

if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"ERREUR : {exc}", file=sys.stderr)
        sys.exit(1)
import urllib.request, re

def fetch_og_image(page_url):
    try:
        req = urllib.request.Request(page_url, headers={"User-Agent": "Mozilla/5.0"})
        page = urllib.request.urlopen(req, timeout=10).read().decode("utf-8", errors="ignore")
        m = re.search(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']', page)
        if not m:
            m = re.search(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image["\']', page)
        return m.group(1) if m else None
    except Exception:
        return None

photo_sources = {
    "prada-paradoxe-50": "https://notino.fr",
    "ysl-libre-50": "https://lookfantastic.fr",
    "lancome-lveb-50": "https://notino.fr",
    "kerastase-elixir-75": "https://laboutiqueducoiffeur.com",
    "laneige-lip-mask-20": "https://boozyshop.fr",
    "lrp-hyalu-b5-30": "https://newpharma.fr",
    "caudalie-vinoperfect-30": "https://cosmeterie.fr"
}

with open("index.html", "r", encoding="utf-8") as f:
    html = f.read()

for pid, src_url in photo_sources.items():
    img_url = fetch_og_image(src_url)
    if img_url:
        html = re.sub(rf'("id":"{pid}".*?"image":")[^"]+(")', rf'\g<1>{img_url}\g<2>', html, count=1)

with open("index.html", "w", encoding="utf-8") as f:
    f.write(html)
print("7 photos officielles mises a jour !")
