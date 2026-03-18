import json
import logging
import os
import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import requests

# --- KONFIGURASYON ---
METADATA_URL = "https://raw.githubusercontent.com/ByMykel/CSGO-API/main/public/api/en/skins_not_grouped.json"
UPSERT_BATCH_SIZE = 100
REQUEST_TIMEOUT = 45
WEAR_SUFFIX_RE = re.compile(r"\s+\(([^()]*)\)\s*$")


def setup_logging():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
    )


def normalize_token(value: str) -> str:
    value = value or ""
    value = value.replace("StatTrak(TM)", "StatTrak")
    value = value.replace("StatTrak™", "StatTrak")
    value = value.replace("\u2122", "")
    value = value.replace("\u2605", "")
    value = value.replace("|", " | ")
    value = re.sub(r"\s+", " ", value).strip().casefold()
    return value


def strip_wear_suffix(value: str) -> str:
    return WEAR_SUFFIX_RE.sub("", (value or "").strip()).strip()


def parse_name_flags(name: str) -> Tuple[str, bool, bool]:
    cleaned = strip_wear_suffix(name)
    normalized = normalize_token(cleaned)

    stat_trak = normalized.startswith("stattrak ")
    souvenir = normalized.startswith("souvenir ")

    if stat_trak:
        cleaned = re.sub(r"^\s*StatTrak(?:\(TM\)|™)?\s*", "", cleaned, flags=re.IGNORECASE)
    if souvenir:
        cleaned = re.sub(r"^\s*Souvenir\s*", "", cleaned, flags=re.IGNORECASE)

    return cleaned.strip(), stat_trak, souvenir


def split_weapon_and_skin(name: str) -> Tuple[str, str]:
    cleaned, _, _ = parse_name_flags(name)
    if " | " in cleaned:
        weapon_name, skin_name = cleaned.split(" | ", 1)
        return weapon_name.strip(), skin_name.strip()
    return cleaned.strip(), ""


def build_identity(
    weapon_name: str, skin_name: str, stat_trak: bool, souvenir: bool
) -> Tuple[str, str, bool, bool]:
    return (
        normalize_token(weapon_name),
        normalize_token(skin_name),
        stat_trak,
        souvenir,
    )


def get_existing_skin_identity(row: Dict[str, Any]) -> Optional[Tuple[str, str, bool, bool]]:
    raw_name = (row.get("name") or "").strip()
    base_name, stat_trak, souvenir = parse_name_flags(raw_name)

    weapon_name = (row.get("weapon_name") or "").strip()
    skin_name = (row.get("skin_name") or "").strip()

    if not weapon_name or not skin_name:
        parsed_weapon, parsed_skin = split_weapon_and_skin(base_name)
        weapon_name = weapon_name or parsed_weapon
        skin_name = skin_name or parsed_skin

    if not weapon_name:
        return None

    return build_identity(weapon_name, skin_name, stat_trak, souvenir)


def extract_numeric_price(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None

    if isinstance(value, (int, float)):
        numeric_value = float(value)
        return numeric_value if numeric_value > 0 else None

    if isinstance(value, str):
        match = re.search(r"\d+(?:[.,]\d+)?", value.replace(",", "."))
        if not match:
            return None
        numeric_value = float(match.group(0))
        return numeric_value if numeric_value > 0 else None

    return None


def first_non_empty(mapping: Dict[str, Any], keys: Iterable[str]) -> Any:
    for key in keys:
        value = mapping.get(key)
        if value not in (None, ""):
            return value
    return None


def iter_scraped_skin_candidates(payload: Any) -> Iterable[Dict[str, Any]]:
    if isinstance(payload, list):
        for item in payload:
            if isinstance(item, dict):
                yield item
        return

    if not isinstance(payload, dict):
        return

    for key in ("Skins", "skins"):
        items = payload.get(key)
        if isinstance(items, list):
            for item in items:
                if isinstance(item, dict):
                    yield item
            return

    if {"name", "weapon", "price"} <= set(payload.keys()):
        yield payload


def load_scraped_prices(json_files: List[Path]) -> Dict[Tuple[str, str, bool, bool], float]:
    scraped_prices: Dict[Tuple[str, str, bool, bool], float] = {}
    parsed_items = 0

    for json_file in json_files:
        logging.info(f"Scraper cikti dosyasi okunuyor: {json_file}")
        try:
            payload = json.loads(json_file.read_text(encoding="utf-8"))
        except UnicodeDecodeError:
            payload = json.loads(json_file.read_text(encoding="utf-8-sig"))

        for item in iter_scraped_skin_candidates(payload):
            weapon_name = str(first_non_empty(item, ("weapon", "weapon_name")) or "").strip()
            skin_name = str(first_non_empty(item, ("name", "skin", "skin_name")) or "").strip()
            if not weapon_name or not skin_name:
                continue

            parsed_items += 1
            _, _, souvenir = parse_name_flags(f"{weapon_name} | {skin_name}")
            price = item.get("price") or {}
            minimum = price.get("min") if isinstance(price, dict) else {}

            normal_price = None
            stat_trak_price = None

            if isinstance(minimum, dict):
                normal_price = extract_numeric_price(minimum.get("value"))
                stat_trak_price = extract_numeric_price(minimum.get("stattrak_value"))

            if normal_price is None and isinstance(price, dict):
                normal_price = extract_numeric_price(price.get("price_string"))

            if stat_trak_price is None and isinstance(price, dict):
                stat_trak_price = extract_numeric_price(price.get("price_stattrak_string"))

            normal_identity = build_identity(weapon_name, skin_name, False, souvenir)
            if normal_price is not None:
                scraped_prices[normal_identity] = normal_price

            stat_identity = build_identity(weapon_name, skin_name, True, souvenir)
            if stat_trak_price is not None:
                scraped_prices[stat_identity] = stat_trak_price

    logging.info(f"Scraper'dan okunan skin kaydi: {parsed_items}")
    logging.info(f"Fiyat kimligi olusturulan kayit: {len(scraped_prices)}")
    return scraped_prices


def build_price_updates(
    existing_skins: List[Dict[str, Any]],
    scraped_prices: Dict[Tuple[str, str, bool, bool], float],
    price_field: str,
) -> List[Dict[str, Any]]:
    updates: List[Dict[str, Any]] = []
    missing_matches = 0
    unmatched_examples: List[str] = []

    for row in existing_skins:
        identity = get_existing_skin_identity(row)
        if identity is None:
            missing_matches += 1
            if len(unmatched_examples) < 5:
                unmatched_examples.append(str(row.get("name") or row.get("id")))
            continue

        matched_price = scraped_prices.get(identity)
        if matched_price is None:
            missing_matches += 1
            if len(unmatched_examples) < 5:
                unmatched_examples.append(str(row.get("name") or row.get("id")))
            continue

        updates.append({"id": row["id"], price_field: matched_price})

    logging.info(f"Eslesen fiyat guncellemeleri: {len(updates)}")
    logging.info(f"Eslesmeyen veya atlanan satirlar: {missing_matches}")
    if unmatched_examples:
        logging.info(f"Ornek eslesmeyen kayitlar: {unmatched_examples}")
    return updates


class SupabaseManager:
    def __init__(self):
        self.url = os.getenv(
            "SUPABASE_URL", "https://sywmjldckqmhjxdudpkj.supabase.co"
        ).rstrip("/")
        self.key = (
            os.getenv("SUPABASE_SERVICE_KEY")
            or os.getenv("SUPABASE_KEY")
            or os.getenv("SB_SECRET")
        )

        if not self.key:
            raise RuntimeError(
                "CRITICAL ERROR: Supabase Key bulunamadi! GitHub Secrets'i kontrol et."
            )

        self.key = self.key.strip()
        self.session = requests.Session()
        self.headers = {
            "apikey": self.key,
            "Authorization": f"Bearer {self.key}",
            "Content-Type": "application/json",
            "Prefer": "return=minimal",
        }

    def fetch_skins_minimal(self, table="skins"):
        logging.info(f"'{table}' tablosundan kimlik verileri cekiliyor...")
        select_options = [
            "id,name,weapon_name,skin_name",
            "id,name",
        ]

        last_error = None
        for select_fields in select_options:
            endpoint = f"{self.url}/rest/v1/{table}?select={select_fields}"
            response = self.session.get(
                endpoint, headers=self.headers, timeout=REQUEST_TIMEOUT
            )

            if response.ok:
                data = response.json()
                logging.info(
                    f"Veritabanindan {len(data)} skin basariyla hafizaya alindi."
                )
                logging.info(f"Kullanilan select alani: {select_fields}")
                return data

            last_error = response
            if response.status_code == 400 and select_fields != select_options[-1]:
                logging.warning(
                    f"Select alani gecersiz olabilir, daha dar sorgu denenecek: {select_fields}"
                )
                continue

            response.raise_for_status()

        if last_error is not None:
            last_error.raise_for_status()

    def bulk_update_prices(
        self, updates: List[Dict[str, Any]], table="skins", price_field="steam_price"
    ):
        if not updates:
            logging.warning("Guncellenecek fiyat verisi bulunamadi.")
            return

        total = len(updates)
        logging.info(
            f"{total} adet '{price_field}' fiyat guncellemesi baslatiliyor..."
        )

        for i in range(0, total, UPSERT_BATCH_SIZE):
            chunk = updates[i : i + UPSERT_BATCH_SIZE]
            for row in chunk:
                row_id = row["id"]
                payload = {price_field: row[price_field]}
                response = self.session.patch(
                    f"{self.url}/rest/v1/{table}",
                    headers={
                        **self.headers,
                        "Prefer": "return=minimal",
                    },
                    params={"id": f"eq.{row_id}"},
                    json=payload,
                    timeout=REQUEST_TIMEOUT,
                )
                response.raise_for_status()
            logging.info(f"Ilerleme: %{round((i + len(chunk)) / total * 100)}")


def main():
    setup_logging()
    try:
        db = SupabaseManager()
        table = os.getenv("SUPABASE_TABLE", "skins").strip() or "skins"
        default_price_field = "min_price" if table == "case_skins" else "steam_price"
        price_field = (
            os.getenv("PRICE_FIELD", default_price_field).strip() or default_price_field
        )

        existing_skins = db.fetch_skins_minimal(table=table)

        output_dir = Path("./scraper_workspace")
        os.makedirs(output_dir, exist_ok=True)

        json_files = list(output_dir.glob("**/*.json"))
        if not json_files:
            logging.warning("Dosya bulunamadi: './scraper_workspace' icinde JSON dosyasi yok.")
            return
        logging.info(f"Bulunan scraper JSON dosya sayisi: {len(json_files)}")

        scraped_prices = load_scraped_prices(json_files)
        if not scraped_prices:
            logging.warning("Scraper JSON dosyalarindan fiyat verisi cikartilamadi.")
            return

        updates = build_price_updates(existing_skins, scraped_prices, price_field)
        db.bulk_update_prices(updates, table=table, price_field=price_field)

        logging.info("Senkronizasyon basariyla tamamlandi.")

    except Exception as e:
        logging.error(f"Sistem durduruldu: {e}")
        return 1


if __name__ == "__main__":
    main()
