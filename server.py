import os
import time
from datetime import datetime, timezone
from typing import Dict, List, Optional

import requests
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv


def parse_group_ids_from_env() -> List[str]:
    raw = os.getenv("GROUP_IDS", "284427511")
    parts = [p.strip() for p in raw.split(",") if p.strip()]
    return parts or ["284427511"]


# Laad env uit projectmap; laat .env/code.env OS-variabelen OVERRIDEN
BASE_DIR = os.path.dirname(__file__)
for fname in ("code.env", ".env"):
    env_path = os.path.join(BASE_DIR, fname)
    if os.path.exists(env_path):
        load_dotenv(dotenv_path=env_path, override=True)
GROUP_IDS = parse_group_ids_from_env()


def get_cookie_from_env() -> Optional[str]:
    value = os.getenv("ROBLOSECURITY")
    if value and value.strip():
        return value.strip()
    # Fallback: try to use value from StatsLumora.py if present in env (discouraged for production)
    return None


class SalesService:
    def __init__(self, group_ids: List[str]):
        self.group_ids = group_ids
        self.session = requests.Session()
        cookie = get_cookie_from_env()
        headers = {
            "User-Agent": "Roblox/WinInet",
            "Accept": "application/json",
        }
        if cookie:
            headers["Cookie"] = f".ROBLOSECURITY={cookie}"
        self.session.headers.update(headers)
        self.latest_sale_time: Optional[datetime] = None
        # (date, item_id) -> daily total AFTER tax
        self.daily_totals_after_tax: Dict[str, int] = {}
        # Item metadata caches for leaderboard/display
        self.item_id_to_name: Dict[int, str] = {}
        self.item_id_to_image: Dict[int, str] = {}

    def _fetch_group_sales(self, group_ids: Optional[List[str]] = None, limit: int = 10) -> List[Dict]:
        all_sales: List[Dict] = []
        ids = group_ids or self.group_ids
        for group_id in ids:
            url = (
                f"https://economy.roblox.com/v2/groups/{group_id}/transactions"
                f"?transactionType=Sale&limit={int(limit)}"
            )
            resp = self.session.get(url, timeout=30)
            if resp.status_code >= 400:
                # Bubble up a clear error
                raise RuntimeError(f"Roblox API {resp.status_code}: {resp.text[:200]}")
            data = resp.json()
            all_sales.extend(data.get("data", []))
        return all_sales

    def _get_asset_image_url(self, asset_id: Optional[int]) -> str:
        if not asset_id:
            return ""
        url = (
            "https://thumbnails.roblox.com/v1/assets?"
            f"assetIds={asset_id}&size=420x420&format=Png&isCircular=false"
        )
        try:
            resp = self.session.get(url, timeout=30)
            resp.raise_for_status()
            data = resp.json()
            if data.get("data"):
                return data["data"][0].get("imageUrl", "")
        except Exception:
            pass
        return ""

    def _calc_after_tax(self, price: int) -> int:
        return int(price * 0.7)

    def _date_key(self, dt: datetime) -> str:
        return dt.strftime("%Y-%m-%d")

    def _daily_total_after_tax(self, item_id: int, created_dt: datetime, amount_after_tax: int) -> int:
        key = f"{self._date_key(created_dt)}:{item_id}"
        prev = self.daily_totals_after_tax.get(key, 0)
        new_total = prev + amount_after_tax
        self.daily_totals_after_tax[key] = new_total
        return new_total

    def get_new_sales(self, group_ids: Optional[List[str]] = None) -> List[Dict]:
        sales = self._fetch_group_sales(group_ids)
        # sort oldest -> newest
        sales_sorted = sorted(sales, key=lambda s: s.get("created"))
        out: List[Dict] = []

        for sale in sales_sorted:
            created_str: Optional[str] = sale.get("created")
            if not created_str:
                continue
            try:
                # Roblox time format example: 2024-05-02T15:20:40.123Z
                created_dt = datetime.strptime(created_str, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc)
            except ValueError:
                # Fallback without milliseconds
                created_dt = datetime.strptime(created_str, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)

            if self.latest_sale_time and created_dt <= self.latest_sale_time:
                continue

            details = sale.get("details", {}) or {}
            agent = sale.get("agent", {}) or {}
            currency = sale.get("currency", {}) or {}

            item_id = details.get("id")
            item_name = details.get("name", "Unknown Item")
            buyer_name = agent.get("name", "Unknown Buyer")
            price = int(currency.get("amount", 0))
            received_after_tax = self._calc_after_tax(price)
            tax_amount = max(0, price - received_after_tax)
            daily_total_after_tax = self._daily_total_after_tax(item_id or 0, created_dt, received_after_tax)
            img = self._get_asset_image_url(item_id)

            out.append(
                {
                    "itemId": item_id,
                    "itemName": item_name,
                    "price": price,
                    "receivedAfterTax": received_after_tax,
                    "tax": tax_amount,
                    "buyerName": buyer_name,
                    "created": created_dt.isoformat(),
                    "dailyTotalAfterTax": daily_total_after_tax,
                    "imageUrl": img,
                    "itemUrl": f"https://www.roblox.com/catalog/{item_id}" if item_id else "",
                    "saleId": sale.get("id"),
                    "quantity": sale.get("quantity", 1),
                }
            )

            # cache metadata for leaderboard
            if item_id:
                if item_name:
                    self.item_id_to_name[item_id] = item_name
                if img:
                    self.item_id_to_image[item_id] = img

            # update watermark to newest created time that we processed
            self.latest_sale_time = created_dt

        return out

    def get_daily_leaderboard(self, date_str: Optional[str] = None, limit: int = 50) -> List[Dict]:
        # Default to today's UTC date
        if not date_str:
            date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        prefix = f"{date_str}:"
        totals: Dict[int, int] = {}
        for key, total in self.daily_totals_after_tax.items():
            if not key.startswith(prefix):
                continue
            try:
                _, item_id_str = key.split(":", 1)
                item_id = int(item_id_str)
            except Exception:
                continue
            # value already represents the day's total for that item; summing is safe
            totals[item_id] = totals.get(item_id, 0) + total

        # Build leaderboard entries
        entries: List[Dict] = []
        for item_id, total_after_tax in totals.items():
            name = self.item_id_to_name.get(item_id, "Unknown Item")
            img = self.item_id_to_image.get(item_id, "")
            entries.append(
                {
                    "itemId": item_id,
                    "itemName": name,
                    "imageUrl": img,
                    "itemUrl": f"https://www.roblox.com/catalog/{item_id}",
                    "dailyTotalAfterTax": total_after_tax,
                }
            )

        entries.sort(key=lambda e: e.get("dailyTotalAfterTax", 0), reverse=True)
        if limit and limit > 0:
            entries = entries[:limit]
        return entries

    def get_daily_leaderboard_on_demand(self, date_str: Optional[str] = None, group_ids: Optional[List[str]] = None, limit_per_group: int = 50, limit: int = 50) -> List[Dict]:
        # Build leaderboard directly from recent transactions without relying on cached state
        if not date_str:
            date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        target_date = date_str
        try:
            sales = self._fetch_group_sales(group_ids=group_ids, limit=limit_per_group)
        except Exception:
            sales = []

        totals: Dict[int, int] = {}
        names: Dict[int, str] = {}
        for sale in sales:
            created_str: Optional[str] = sale.get("created")
            if not created_str:
                continue
            try:
                try:
                    created_dt = datetime.strptime(created_str, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc)
                except ValueError:
                    created_dt = datetime.strptime(created_str, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
            except Exception:
                continue
            if created_dt.strftime("%Y-%m-%d") != target_date:
                continue
            details = sale.get("details", {}) or {}
            currency = sale.get("currency", {}) or {}
            item_id = details.get("id")
            if not item_id:
                continue
            price = int(currency.get("amount", 0))
            received_after_tax = self._calc_after_tax(price)
            totals[item_id] = totals.get(item_id, 0) + received_after_tax
            if details.get("name"):
                names[item_id] = details["name"]

        # Compose entries and fetch images as needed (use cache if present)
        entries: List[Dict] = []
        for item_id, total_after_tax in totals.items():
            name = names.get(item_id) or self.item_id_to_name.get(item_id, "Unknown Item")
            img = self.item_id_to_image.get(item_id)
            if not img:
                img = self._get_asset_image_url(item_id)
                if img:
                    self.item_id_to_image[item_id] = img
            if name:
                self.item_id_to_name[item_id] = name
            entries.append(
                {
                    "itemId": item_id,
                    "itemName": name,
                    "imageUrl": img or "",
                    "itemUrl": f"https://www.roblox.com/catalog/{item_id}",
                    "dailyTotalAfterTax": total_after_tax,
                }
            )

        entries.sort(key=lambda e: e.get("dailyTotalAfterTax", 0), reverse=True)
        if limit and limit > 0:
            entries = entries[:limit]
        return entries

    def get_recent_sales(self, limit_per_group: int = 20, group_ids: Optional[List[str]] = None) -> List[Dict]:
        # Fetch recent transactions and normalize to the same shape as /api/sales items
        raw_sales = self._fetch_group_sales(group_ids=group_ids, limit=limit_per_group)
        # Sort oldest -> newest so we can compute running daily totals per item
        sales_sorted = sorted(raw_sales, key=lambda s: s.get("created"))
        per_day_item_totals: Dict[str, int] = {}
        normalized: List[Dict] = []

        for sale in sales_sorted:
            created_str: Optional[str] = sale.get("created")
            if not created_str:
                continue
            try:
                try:
                    created_dt = datetime.strptime(created_str, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc)
                except ValueError:
                    created_dt = datetime.strptime(created_str, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
            except Exception:
                continue

            details = sale.get("details", {}) or {}
            agent = sale.get("agent", {}) or {}
            currency = sale.get("currency", {}) or {}

            item_id = details.get("id")
            item_name = details.get("name", "Unknown Item")
            buyer_name = agent.get("name", "Unknown Buyer")
            price = int(currency.get("amount", 0))
            received_after_tax = self._calc_after_tax(price)
            tax_amount = max(0, price - received_after_tax)

            # compute daily total per item for that date within this fetched window
            date_key = created_dt.strftime("%Y-%m-%d")
            key = f"{date_key}:{item_id or 0}"
            prev = per_day_item_totals.get(key, 0)
            new_total = prev + received_after_tax
            per_day_item_totals[key] = new_total

            # image (cache helps reduce requests)
            img = self.item_id_to_image.get(item_id)
            if not img:
                img = self._get_asset_image_url(item_id)
                if img and item_id:
                    self.item_id_to_image[item_id] = img
            if item_id and item_name:
                self.item_id_to_name[item_id] = item_name

            normalized.append(
                {
                    "itemId": item_id,
                    "itemName": item_name,
                    "price": price,
                    "receivedAfterTax": received_after_tax,
                    "tax": tax_amount,
                    "buyerName": buyer_name,
                    "created": created_dt.isoformat(),
                    "dailyTotalAfterTax": new_total,
                    "imageUrl": img or "",
                    "itemUrl": f"https://www.roblox.com/catalog/{item_id}" if item_id else "",
                    "saleId": sale.get("id"),
                    "quantity": sale.get("quantity", 1),
                }
            )

        return normalized


app = FastAPI(title="Group Sale Checker API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

service = SalesService(GROUP_IDS)


@app.get("/api/health")
def health():
    return {
        "status": "ok",
        "time": datetime.now(timezone.utc).isoformat(),
        "cookiePresent": bool(get_cookie_from_env()),
        "groupIds": GROUP_IDS,
    }


@app.get("/api/sales")
def get_sales(groupId: Optional[str] = None, recent: bool = False):
    # Poll Roblox on demand and return only new sales since last request
    try:
        ids = None
        if groupId:
            ids = [groupId]
        if recent:
            new_sales = service.get_recent_sales(limit_per_group=50, group_ids=ids)
        else:
            new_sales = service.get_new_sales(ids)
        return {
            "sales": new_sales,
            "count": len(new_sales),
            "fetchedAt": datetime.now(timezone.utc).isoformat(),
            "groupIds": ids or GROUP_IDS,
        }
    except Exception as e:
        return {
            "sales": [],
            "count": 0,
            "error": str(e),
            "groupIds": [groupId] if groupId else GROUP_IDS,
        }


@app.get("/api/test-sale")
def test_sale():
    # Produce a single demo sale with current timestamp
    now = datetime.now(timezone.utc)
    price = 3150
    received = int(price * 0.7)
    tax = price - received
    item_id = 215718515  # Classic Fedora sample
    sale = {
        "itemId": item_id,
        "itemName": "Classic Fedora (Test)",
        "price": price,
        "receivedAfterTax": received,
        "tax": tax,
        "buyerName": "DemoBuyer",
        "created": now.isoformat(),
        "dailyTotalAfterTax": received,  # single sale example
        "imageUrl": service._get_asset_image_url(item_id),
        "itemUrl": f"https://www.roblox.com/catalog/{item_id}",
        "saleId": "TEST-123456",
        "quantity": 1,
    }
    return {"sales": [sale], "count": 1, "fetchedAt": now.isoformat()}


@app.get("/api/leaderboard")
def leaderboard(date: Optional[str] = None, limit: int = 50):
    try:
        entries = service.get_daily_leaderboard(date_str=date, limit=limit)
        # Fallback: if cache is empty, compute on demand from recent transactions
        if not entries:
            entries = service.get_daily_leaderboard_on_demand(date_str=date, group_ids=None, limit_per_group=100, limit=limit)
        return {
            "date": date or datetime.now(timezone.utc).strftime("%Y-%m-%d"),
            "items": entries,
            "count": len(entries),
        }
    except Exception as e:
        return {"date": date, "items": [], "count": 0, "error": str(e)}

if __name__ == "__main__":
    # Allow: python server.py
    import uvicorn

    port = int(os.getenv("PORT", "8000"))
    uvicorn.run("server:app", host="127.0.0.1", port=port, reload=True)


