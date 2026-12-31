# Market Pulse — DhanHQ Streamlit Analytics

Read-only market analytics dashboard for NSE indices, NSE equities, NSE futures, BSE equities and MCX futures.

## Current features
- DhanHQ v2 access token + client ID entered in the Streamlit sidebar (password field).
- Historical intraday OHLCV candles and optional OI candles.
- Quote snapshot with LTP, volume, OI and VWAP/average-price fields when supplied.
- Candlesticks, volume, EMA 9/20/50/200, VWAP, RSI, MACD and ATR.
- Heuristic dynamic support/resistance zones combining confirmed swing points, pivot references, VWAP and candle-volume price nodes.
- Futures price/OI interpretation: long buildup, short buildup, short covering and long unwinding.
- Manual refresh fetches a fresh Dhan snapshot and recalculates nearest support/resistance zones.
- Conditional playbook for support bounce buys, resistance rejection sells, breakouts and breakdowns, with trigger, entry condition, stop reference and next-zone target where available.
- CSV export and configurable polling refresh.

## Run locally
```bash
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\\Scripts\\activate
pip install -r requirements.txt
pip install streamlit-autorefresh
streamlit run app.py
```

## Streamlit Community Cloud
1. Deploy this repository from Streamlit Community Cloud.
2. Add `DHAN_CLIENT_ID` and `DHAN_ACCESS_TOKEN` under App → Settings → Secrets, **or** enter them in the sidebar at runtime.
3. Never commit tokens, API keys, secrets.toml or .env files.

Example secrets:
```toml
DHAN_CLIENT_ID = "your-client-id"
DHAN_ACCESS_TOKEN = "your-access-token"
```

Dhan access tokens have limited validity and must be renewed according to Dhan's current authentication rules. Data APIs require the relevant Dhan data subscription. Confirm the current API documentation and entitlement before deployment.

## Instrument setup
Enter the exact Dhan Security ID and choose the matching exchange segment and instrument type. Use Dhan's current security master for contracts and expiries; do not assume an ID remains valid for a rolled futures contract.

## Important limitations / next development phase
- The support/resistance score is a transparent heuristic, not a statistical probability or guarantee. Zones use confirmed swing points, prior-session pivots when enough timestamped history exists, session VWAP and candle-volume price nodes. The volume-at-price feature is an OHLCV candle-bin approximation, not tick-by-tick volume profile.
- Buy/sell playbook items are conditional scenarios. They require completed-candle confirmation and user risk checks; they are not automatic orders or personalised investment advice.
- Option-chain strike-level PCR, max pain, CE/PE OI walls, Greeks, IV and OI-change history need a dedicated option-chain module with underlying/expiry resolution and data validation.
- MCX and F&O symbol resolution should use the current Dhan security master rather than hardcoded contract IDs.
- This initial version uses REST polling. For lower-latency live streaming, implement Dhan market-feed WebSocket ingestion with reconnect, heartbeat, stale-data detection and a controlled cache.
- For commercial multi-user distribution, do not ask customers to paste a personal Dhan token into a shared public app without reviewing Dhan's partner/API terms, redistribution permissions, market-data licensing, security controls and SEBI obligations. Individual API credentials are personal; a commercial platform should pursue the appropriate partner/data licensing route.
- No order placement or trade execution is implemented.

## Data references
- DhanHQ API documentation: https://docs.dhanhq.co/docs/api/dhanhq-api
- Market quote API: https://dhanhq.co/docs/v2/market-quote/
- Historical candle API: https://dhanhq.co/docs/v2/historical-data/
- Authentication: https://dhanhq.co/docs/v2/authentication/

## Disclaimer
For research and education only. Not investment advice. Market data can be delayed, incomplete or unavailable. Always independently validate levels and risk.
