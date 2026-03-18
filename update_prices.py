import logging
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

import requests

PRICEFORGE_API_BASE = "https://api.priceforge.dev/api/v1/prices"
REQUEST_TIMEOUT = 30
UPSERT_BATCH_SIZE = 100
MAX_WORKERS = 20


def setup_logging():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
    )


def extract_numeric_price(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None

    if isinstance(value, (int, float)):
        numeric_value = float(value)
        return numeric_value if numeric_value > 0 else None

    if isinstance(value, str):
        cleaned = value.replace(",", ".").strip()
        try:
            numeric_value = float(cleaned)
        except ValueError:
            return None
        return numeric_value if numeric_value > 0 else None

    return None


def build_priceforge_item_name(row: Dict[str, Any]) -> Optional[str]:
    raw_name = str(row.get("name") or "").strip()
    weapon = str(row.get("weapon") or row.get("weapon_name") or "").strip()

    if not raw_name:
        return None

    if " | " in raw_name:
        return raw_name

    if weapon:
        return f"{weapon} | {raw_name}"

    return raw_name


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
            "id,name,weapon,weapon_name,skin_name",
            "id,name,weapon",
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
                    headers=self.headers,
                    params={"id": f"eq.{row_id}"},
                    json=payload,
                    timeout=REQUEST_TIMEOUT,
                )
                response.raise_for_status()
            logging.info(f"Ilerleme: %{round((i + len(chunk)) / total * 100)}")


class PriceForgeClient:
    def __init__(self):
        self.api_key = os.getenv("PRICEFORGE_API_KEY")
        if not self.api_key:
            raise RuntimeError(
                "CRITICAL ERROR: PRICEFORGE_API_KEY bulunamadi! GitHub Secrets'i kontrol et."
            )

        self.api_key = self.api_key.strip()
        self.session = requests.Session()
        self.headers = {
            "X-API-Key": self.api_key,
            "Accept": "application/json",
        }

    def fetch_item_price(self, item_name: str) -> Tuple[str, Optional[float]]:
        endpoint = f"{PRICEFORGE_API_BASE}/{quote(item_name, safe='')}"
        response = self.session.get(
            endpoint, headers=self.headers, timeout=REQUEST_TIMEOUT
        )

        if response.status_code == 404:
            return item_name, None

        response.raise_for_status()
        payload = response.json()
        prices = payload.get("prices") or {}

        if isinstance(prices, dict):
            for key in ("steam", "lowest", "default"):
                price = extract_numeric_price(prices.get(key))
                if price is not None:
                    return item_name, price

            for value in prices.values():
                price = extract_numeric_price(value)
                if price is not None:
                    return item_name, price

        return item_name, None


def fetch_priceforge_prices(
    item_names: List[str], client: PriceForgeClient
) -> Dict[str, float]:
    unique_items = sorted({name for name in item_names if name})
    total = len(unique_items)
    logging.info(f"PriceForge icin sorgulanacak benzersiz item sayisi: {total}")

    prices: Dict[str, float] = {}
    missing = 0
    failed = 0

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        future_map = {
            executor.submit(client.fetch_item_price, item_name): item_name
            for item_name in unique_items
        }
        completed = 0

        for future in as_completed(future_map):
            item_name = future_map[future]
            completed += 1
            try:
                _, price = future.result()
            except Exception as exc:
                failed += 1
                if failed <= 5:
                    logging.warning(f"PriceForge sorgusu basarisiz: {item_name} -> {exc}")
                continue

            if price is None:
                missing += 1
            else:
                prices[item_name] = price

            if completed % 250 == 0 or completed == total:
                logging.info(
                    f"PriceForge ilerleme: {completed}/{total} "
                    f"(bulunan={len(prices)}, eksik={missing}, hatali={failed})"
                )

    logging.info(f"PriceForge fiyat bulunan item sayisi: {len(prices)}")
    logging.info(f"PriceForge fiyat bulunamayan item sayisi: {missing}")
    logging.info(f"PriceForge hata veren item sayisi: {failed}")
    return prices


def build_price_updates(
    existing_skins: List[Dict[str, Any]],
    prices_by_item: Dict[str, float],
    price_field: str,
) -> List[Dict[str, Any]]:
    updates: List[Dict[str, Any]] = []
    unmatched_examples: List[str] = []
    missing_matches = 0

    for row in existing_skins:
        item_name = build_priceforge_item_name(row)
        if not item_name:
            missing_matches += 1
            continue

        matched_price = prices_by_item.get(item_name)
        if matched_price is None:
            missing_matches += 1
            if len(unmatched_examples) < 5:
                unmatched_examples.append(item_name)
            continue

        updates.append({"id": row["id"], price_field: matched_price})

    logging.info(f"Eslesen fiyat guncellemeleri: {len(updates)}")
    logging.info(f"Eslesmeyen veya atlanan satirlar: {missing_matches}")
    if unmatched_examples:
        logging.info(f"Ornek eslesmeyen kayitlar: {unmatched_examples}")
    return updates


def main():
    setup_logging()
    try:
        db = SupabaseManager()
        priceforge = PriceForgeClient()
        table = os.getenv("SUPABASE_TABLE", "skins").strip() or "skins"
        default_price_field = "min_price" if table == "case_skins" else "steam_price"
        price_field = (
            os.getenv("PRICE_FIELD", default_price_field).strip() or default_price_field
        )

        existing_skins = db.fetch_skins_minimal(table=table)
        item_names = [
            item_name
            for item_name in (
                build_priceforge_item_name(row) for row in existing_skins
            )
            if item_name
        ]

        prices_by_item = fetch_priceforge_prices(item_names, priceforge)
        if not prices_by_item:
            logging.warning("PriceForge uzerinden hic fiyat verisi alinamadi.")
            return

        updates = build_price_updates(existing_skins, prices_by_item, price_field)
        db.bulk_update_prices(updates, table=table, price_field=price_field)

        logging.info("Senkronizasyon basariyla tamamlandi.")

    except Exception as e:
        logging.error(f"Sistem durduruldu: {e}")
        return 1


if __name__ == "__main__":
    main()
