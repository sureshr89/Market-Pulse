"""Minimal read-only DhanHQ option-chain client for NIFTY 50."""
from __future__ import annotations

import requests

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
