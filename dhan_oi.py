"""Minimal read-only DhanHQ option-chain client for NIFTY 50."""
from __future__ import annotations

import requests
import pandas as pd

BASE_URL = "https://api.dhan.co/v2"
NIFTY_SECURITY_ID = 13
UNDERLYING_SEGMENT = "IDX_I"


class DhanAPIError(RuntimeError):
    pass


class DhanOIClient:
    def __init__(self, client_id: str, access_token: str, timeout: int = 20):
        self.headers = {
            "accept": "application/json",
            "content-type": "application/json",
            "client-id": client_id.strip(),
            "access-token": access_token.strip(),
        }
        self.timeout = timeout
        self.session = requests.Session()

    def _post(self, endpoint: str, payload: dict) -> dict:
        try:
            response = self.session.post(
                f"{BASE_URL}/{endpoint}",
                headers=self.headers,
                json=payload,
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise DhanAPIError(f"Could not connect to Dhan: {exc}") from exc

        if response.status_code != 200:
            try:
                detail = response.json()
            except ValueError:
                detail = response.text[:500]
            raise DhanAPIError(f"Dhan API returned HTTP {response.status_code}: {detail}")

        try:
            body = response.json()
        except ValueError as exc:
            raise DhanAPIError("Dhan returned a non-JSON response.") from exc

        if str(body.get("status", "")).lower() not in ("success", ""):
            raise DhanAPIError(str(body.get("remarks") or body.get("message") or body))
        if body.get("errorCode"):
            raise DhanAPIError(str(body.get("errorMessage") or body))
        return body

    def expiry_list(self) -> list[str]:
        body = self._post(
            "optionchain/expirylist",
            {"UnderlyingScrip": NIFTY_SECURITY_ID, "UnderlyingSeg": UNDERLYING_SEGMENT},
        )
        data = body.get("data") or []
        if isinstance(data, dict):
            data = data.get("data") or data.get("expiries") or []
        return sorted(str(item) for item in data)

    def option_chain(self, expiry: str) -> dict:
        body = self._post(
            "optionchain",
            {
                "UnderlyingScrip": NIFTY_SECURITY_ID,
                "UnderlyingSeg": UNDERLYING_SEGMENT,
                "Expiry": expiry,
            },
        )
        data = body.get("data") or {}
        if not isinstance(data, dict) or not isinstance(data.get("oc"), dict):
            raise DhanAPIError(f"Unexpected option-chain response shape: {body}")
        return data

    def nifty_intraday(self, interval: str = "5", lookback_days: int = 5) -> dict:
        """Fetch NIFTY 50 index candles for price-action context."""
        from datetime import date, timedelta
        end_date = date.today()
        start_date = end_date - timedelta(days=lookback_days)
        result = self._post(
            "charts/intraday",
            {
                "securityId": str(NIFTY_SECURITY_ID),
                "exchangeSegment": UNDERLYING_SEGMENT,
                "instrument": "INDEX",
                "interval": str(interval),
                "oi": False,
                "fromDate": start_date.isoformat(),
                "toDate": end_date.isoformat(),
            },
        )
        # Dhan may return chart arrays at the response root or under "data".
        data = result.get("data")
        if isinstance(data, dict) and any(k in data for k in ("timestamp", "start_time")):
            return data
        return result

    def mcx_futures_list(self):
        """Load current MCX futures from Dhan's instrument master."""
        url = "https://images.dhan.co/api-data/api-scrip-master.csv"
        try:
            response = self.session.get(url, timeout=self.timeout)
            response.raise_for_status()
            from io import StringIO
            master = pd.read_csv(StringIO(response.text), low_memory=False)
        except Exception as exc:
            raise DhanAPIError(f"Could not load Dhan MCX instrument master: {exc}") from exc

        required = ["SEM_SMST_SECURITY_ID", "SEM_EXM_EXCH_ID",
                    "SEM_INSTRUMENT_NAME", "SEM_TRADING_SYMBOL",
                    "SEM_CUSTOM_SYMBOL", "SEM_EXPIRY_DATE"]
        missing = [col for col in required if col not in master.columns]
        if missing:
            raise DhanAPIError("Dhan instrument master schema changed; missing: " + ", ".join(missing))

        rows = master[
            (master["SEM_EXM_EXCH_ID"].astype(str).str.upper() == "MCX")
            & (master["SEM_INSTRUMENT_NAME"].astype(str).str.upper() == "FUTCOM")
        ].copy()
        rows["expiry_date"] = pd.to_datetime(rows["SEM_EXPIRY_DATE"], errors="coerce")
        rows = rows[rows["expiry_date"].notna() & (rows["expiry_date"].dt.date >= pd.Timestamp.now().date())]
        rows = rows.sort_values(["SEM_CUSTOM_SYMBOL", "expiry_date"])
        rows["label"] = rows["SEM_CUSTOM_SYMBOL"].fillna(rows["SEM_TRADING_SYMBOL"]).astype(str)
        rows["security_id"] = rows["SEM_SMST_SECURITY_ID"].astype(str)
        return rows[["label", "security_id", "SEM_TRADING_SYMBOL", "expiry_date"]].drop_duplicates()

    def mcx_intraday(self, security_id: str, interval: str = "5", lookback_days: int = 5) -> dict:
        from datetime import date, timedelta
        end_date = date.today()
        start_date = end_date - timedelta(days=lookback_days)
        result = self._post(
            "charts/intraday",
            {
                "securityId": str(security_id),
                "exchangeSegment": "MCX_COMM",
                "instrument": "FUTCOM",
                "interval": str(interval),
                "oi": True,
                "fromDate": start_date.isoformat(),
                "toDate": end_date.isoformat(),
            },
        )
        data = result.get("data")
        if isinstance(data, dict) and any(k in data for k in ("timestamp", "start_time")):
            return data
        return result
