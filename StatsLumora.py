import requests
import time
from datetime import datetime, timezone, timedelta
import logging
from typing import Optional, Dict, List

# Constants
GROUP_IDS = ["284427511"]  # group id
COOKIE = "_|WARNING:-DO-NOT-SHARE-THIS.--Sharing-this-will-allow-someone-to-log-in-as-you-and-to-steal-your-ROBUX-and-items.|_CAEaAhAB.153A0FB296683498973E79C88C52B71F70A83263910F38FA0D4DF8F7DE9B70847158E6FE21D1809CC5515003E3D128094A04F9A458B0E2011E7E753A87D03D3935037D711E72D189E963EB3A858D93D7FD3E97C620AE70C78091C495E53366FB8BEA77DDA70E17747A10D1C34A9A1F46A713FD84A11C8ED188F46F4EA083B2AA96FE81CBEAF3046FE5031586D0FA2FCAFCB1AF4615C924CD26B393F621321B6945F8F5720F3E5B4BDDB47A8A5A6F9E42CA4D295530245E8DB7F1BB2872308533D8375AF57656FA5448A29A99E152A122ED4AE56D7D531271F3BAC0CF5992F7D1868AAE574C37DD186D709682F9FFAFBDE841C4FF57F46E43B2145C34C0AEFDE47DA16C9F99960CC93A89732E5D78973F0C27A25DC401B144A9CD49F88F5EEF56B2B593AF00EC8E3E30886614D808B3226D1611C3C1D9D08D845D57BA7BBB33D1946DC571C845552123ACDE403E6DB485F4DC322C5118360D6E7F798E16CE12CD328C751D583A78C3658767F262A07CDE2C589FCF95A971B6236E4B4F02BE4FA3FA1C9ECD212220E27B52EB1EC34D8E9CEB8B6B16682170FFF25798079EDD8BE97120565D387385D28D69311255ED0FE5CB3A9B7E0F469D0C801EDA872A9B221441C6A0FE8C9D48D7B7DAA174E911A11D1FD16854597C96E93D93823FDA98E53B8F8DBCEC87BCD1BED4B8916AC81EDD591203B00527579C30D872588AEBB1FB35B6D3C748ACF93EC1911A4C37F869477F1796D5B6893D7FFA03B21F2B8730120200B516A767F44E27358C92EE4BC46FA7371DF1053B24C1A0DEC2CAB3195E466FE7B7604AF5BBDB7FF59E794C46DA6FBE15AFED6A57EA7FDA59FCE1A91DDE1E0C11236E35AB0350A5C2B9B5F905C5EEAFC85FCE6BC832556932CFCB3B5ACB498034704866FA47A3A2600A52E3B121C494B2E33B1EE8F3974F4A88E8AF15CB296195A7CE3B07E79A8D1A835A79977A37CC38FA993301B6B79C9DBF2C6DE2B311301C8EE3BA052849FF855060ED6F90AAE481E6D743252D67D2842C7D5F1E060B44B41F92C34506A47A3662AED3CB2DF727189BD5308AC7065320C44D69A0F11224FC44CAE16259FD025C43FD0654DB7FCFB141605AA84C77ADE8FE589B05DE0AE6C3B52BCF3C043DE3B536A9F1F3F238FE8D8EAAA9E2DEEDD5EED8AD4377DEB2087154A49F"
DISCORD_WEBHOOK = "https://discord.com/api/webhooks/1403115954686136400/NPh3SZOW74Qp4fZx4utJruQafr5WGVNy0V7a5GcYsA-8PgxTCQ-8G25uPh-LNIrv49IY"

# API Configuration
HEADERS = {
    "Cookie": f".ROBLOSECURITY={COOKIE}",
    "User-Agent": "Roblox/WinInet",
    "Accept": "application/json",
}

# Logging setup
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[logging.StreamHandler()]
)
logger = logging.getLogger(__name__)

class SaleMonitor:
    def __init__(self):
        self.latest_sale_time: Optional[datetime] = None
        self.daily_totals = 0
        self.current_day = datetime.now(timezone.utc).date()
        self.session = requests.Session()
        self.session.headers.update(HEADERS)

    def fetch_sales(self) -> List[Dict]:
        all_sales = []
        for group_id in GROUP_IDS:
            api_url = f"https://economy.roblox.com/v2/groups/{group_id}/transactions?transactionType=Sale&limit=10"
            try:
                resp = self.session.get(api_url)
                resp.raise_for_status()
                data = resp.json()
                sales = data.get("data", [])
                all_sales.extend(sales)
            except requests.exceptions.RequestException as e:
                logger.error(f"Failed to fetch sales for group {group_id}: {e}")
        return all_sales

    def get_asset_image_url(self, asset_id: int) -> str:
        if not asset_id:
            return ""
        try:
            url = f"https://thumbnails.roblox.com/v1/assets?assetIds={asset_id}&size=420x420&format=Png&isCircular=false"
            resp = self.session.get(url)
            resp.raise_for_status()
            data = resp.json()
            if "data" in data and len(data["data"]) > 0:
                return data["data"][0].get("imageUrl", "")
            return ""
        except Exception as e:
            logger.error(f"Error fetching UGC image for asset {asset_id}: {e}")
            return ""

    @staticmethod
    def format_time_ago(created_str: str) -> str:
        try:
            created_time = datetime.strptime(created_str, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc)
            now = datetime.now(timezone.utc)
            diff = now - created_time
            seconds = diff.total_seconds()

            if seconds < 60:
                return f"{int(seconds)} seconds ago"
            elif seconds < 3600:
                mins = int(seconds // 60)
                return f"{mins} minute{'s' if mins != 1 else ''} ago"
            elif seconds < 86400:
                hours = int(seconds // 3600)
                return f"{hours} hour{'s' if hours != 1 else ''} ago"
            else:
                days = int(seconds // 86400)
                return f"{days} day{'s' if days != 1 else ''} ago"
        except Exception as e:
            logger.error(f"Error parsing time string {created_str}: {e}")
            return "N/A"

    def send_discord_message(self, sale: Dict) -> None:
        try:
            asset_name = sale.get("details", {}).get("name", "Unknown Item")
            buyer_name = sale.get("agent", {}).get("name", "Unknown Buyer")
            price = sale.get("currency", {}).get("amount", 0)
            purchase_date = sale.get("created", "N/A")
            asset_id = sale.get("details", {}).get("id")

            # Update daily total based on UTC date
            now_utc = datetime.now(timezone.utc)
            if now_utc.date() != self.current_day:
                self.daily_totals = 0
                self.current_day = now_utc.date()

            self.daily_totals += price

            embed = {
                "title": f"🛒 New UGC Sale: {asset_name}",
                "color": 0x1ABC9C,  # Teal
                "fields": [
                    {"name": "Price", "value": f"💰 {price:,} Robux", "inline": True},
                    {"name": "Sold", "value": self.format_time_ago(purchase_date), "inline": True},
                    {"name": "Made Today", "value": f"💰 {self.daily_totals:,} Robux", "inline": False}
                ],
                "footer": {
                    "text": "Roblox UGC Sales Monitor (GMT)"
                },
                "timestamp": purchase_date
            }

            # Attach big UGC image
            ugc_image_url = self.get_asset_image_url(asset_id)
            if ugc_image_url:
                embed["image"] = {"url": ugc_image_url}

            payload = {"embeds": [embed]}
            resp = requests.post(DISCORD_WEBHOOK, json=payload)
            resp.raise_for_status()
            logger.info(f"Notified Discord: {asset_name} sold to {buyer_name} for {price} Robux")
        except Exception as e:
            logger.error(f"Failed to send Discord message: {e}")

    def process_sales(self, sales: List[Dict]) -> None:
        if not sales:
            return

        sales_sorted = sorted(sales, key=lambda x: x.get("created"))
        for sale in sales_sorted:
            created_str = sale.get("created")
            if not created_str:
                continue
            try:
                created_time = datetime.strptime(created_str, "%Y-%m-%dT%H:%M:%S.%fZ")
                if self.latest_sale_time is None or created_time > self.latest_sale_time:
                    self.send_discord_message(sale)
                    self.latest_sale_time = created_time
            except Exception as e:
                logger.error(f"Error processing sale timestamp {created_str}: {e}")

    def run(self) -> None:
        logger.info("Starting Roblox UGC sales monitor...")
        while True:
            try:
                sales = self.fetch_sales()
                self.process_sales(sales)
                time.sleep(10)
            except KeyboardInterrupt:
                logger.info("Shutting down monitor...")
                break
            except Exception as e:
                logger.error(f"Unexpected error in main loop: {e}")
                time.sleep(30)

if __name__ == "__main__":
    monitor = SaleMonitor()
    monitor.run()
