# Market Pulse — Phase 1: NIFTY 50 Weekly OI

A read-only Streamlit dashboard focused only on NIFTY 50 weekly option-chain analysis.

## Scope
- NIFTY 50 underlying (Dhan security ID 13, segment IDX_I)
- Nearest upcoming expiry returned by Dhan's expiry-list API (weekly mode)
- Automatic refresh every 60 seconds
- Complete returned CE/PE strike-chain table
- Aggregate CE/PE OI, PCR, previous-day OI change
- App-observed OI change between consecutive successful snapshots
- OI concentration and nearby support/resistance candidates
- Heuristic bullish / bearish / neutral positioning summary
- Max pain estimate and CSV export

No order placement, option-buy recommendations, NSE stock analysis, or MCX analysis is included in this phase.

## Run locally
```bash
pip install -r requirements.txt
streamlit run app.py
```

Enter your Dhan Client ID and access token in the sidebar. Alternatively, configure Streamlit secrets:

```toml
DHAN_CLIENT_ID = "your-client-id"
DHAN_ACCESS_TOKEN = "your-access-token"
```

Never commit credentials to GitHub.

## Deploy
Deploy this repository on Streamlit Community Cloud using branch `main` and main file `app.py`. Add the two secrets above in the app's Secrets settings.

## Data and interpretation notes
- The option-chain API provides the current chain snapshot, including OI, previous OI, volume, LTP, IV, Greeks and top bid/ask where returned by Dhan.
- Previous-day OI change is calculated as current OI minus Dhan's `previous_oi`.
- Observed OI change is calculated by comparing successive snapshots captured by this app. It begins after the first successful snapshot and resets when the app session/restarts or the selected expiry changes.
- The app selects the earliest upcoming expiry date returned by Dhan. This is intended as the nearest weekly expiry; verify the displayed date against the exchange calendar, especially around holidays and special sessions.
- Support and resistance are OI concentration candidates, not guaranteed technical levels.
- PCR, max pain and direction are descriptive heuristics, not predictive certainty.
- Dhan option-chain API access may require an active Data API subscription/entitlement and is subject to Dhan's rate limits.
