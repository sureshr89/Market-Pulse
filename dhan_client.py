"""Read-only DhanHQ v2 market-data client. No order APIs are implemented."""
from datetime import datetime, timedelta
import requests
import pandas as pd

BASE = "https://api.dhan.co/v2"

class DhanAPIError(RuntimeError):
    pass

class DhanClient:
    def __init__(self, client_id: str, access_token: str, timeout: int = 20):
        self.client_id = client_id.strip()
        self.access_token = access_token.strip()
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({
            "Accept": "application/json",
            "Content-Type": "application/json",
            "access-token": self.access_token,
            "client-id": self.client_id,
        })

    def _post(self, path: str, payload: dict):
        try:
            response = self.session.post(f"{BASE}/{path}", json=payload, timeout=self.timeout)
            if response.status_code in (401, 403):
                raise DhanAPIError("Authentication failed. Check the Dhan Client ID and access token.")
            response.raise_for_status()
            data = response.json()
            if isinstance(data, dict) and data.get("status") == "failure":
                raise DhanAPIError(str(data.get("remarks") or data))
            return data
        except requests.RequestException as exc:
            raise DhanAPIError(f"Dhan request failed: {exc}") from exc
        except ValueError as exc:
            raise DhanAPIError("Dhan returned a non-JSON response.") from exc

    def intraday(self, security_id: str, segment: str, instrument: str, interval: int, days: int = 5, include_oi: bool = True):
        end = datetime.now()
        start = end - timedelta(days=min(max(days, 1), 90))
        payload = {
            "securityId": str(security_id),
            "exchangeSegment": segment,
            "instrument": instrument,
            "interval": str(interval),
            "oi": bool(include_oi),
            "fromDate": start.strftime("%Y-%m-%d %H:%M:%S"),
            "toDate": end.strftime("%Y-%m-%d %H:%M:%S"),
        }
        raw = self._post("charts/intraday", payload)
        required = ("open", "high", "low", "close")
        if not all(k in raw for k in required):
            raise DhanAPIError(f"Unexpected candle response: {raw}")
        n = len(raw["close"])
        frame = pd.DataFrame({
            "open": raw["open"], "high": raw["high"], "low": raw["low"],
            "close": raw["close"],
            "volume": raw.get("volume", [0] * n),
        })
        if "oi" in raw:
            frame["oi"] = raw["oi"]
        ts = raw.get("timestamp")
        if ts is not None:
            frame["datetime"] = pd.to_datetime(ts, unit="s", errors="coerce")
            frame = frame.set_index("datetime")
        else:
            frame.index = pd.RangeIndex(len(frame), name="bar")
        frame = frame.apply(pd.to_numeric, errors="coerce").dropna(subset=["open","high","low","close"])
        return frame

    def quote(self, security_id: str, segment: str):
        raw = self._post("marketfeed/quote", {segment: [int(security_id)]})
        return raw.get("data", {}).get(segment, {}).get(str(security_id), {})
