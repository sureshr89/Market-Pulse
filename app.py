import streamlit as st
import pandas as pd
from datetime import date, datetime
from streamlit_autorefresh import st_autorefresh

from dhan_oi import DhanOIClient, DhanAPIError
from oi_engine import normalize_chain, add_observed_changes, analyse_oi, build_levels, detailed_oi_tables

st.set_page_config(page_title="Market Pulse | India Markets", page_icon="📊", layout="wide")
st.markdown("""
<style>
.block-container{max-width:1450px;padding-top:1.1rem}
[data-testid="stMetric"]{background:rgba(35,65,90,.18);border:1px solid rgba(110,160,190,.22);padding:12px;border-radius:10px}
.mp-hero{padding:18px 22px;border-radius:14px;background:linear-gradient(110deg,#071a2a,#123550);border:1px solid #245574;margin-bottom:16px}
.mp-title{font-size:27px;font-weight:800;color:#f4f8fb}
.mp-sub{font-size:13px;color:#aac0d1}
</style>
""", unsafe_allow_html=True)
st.markdown('<div class="mp-hero"><div class="mp-title">📊 Market Pulse</div><div class="mp-sub">Indian markets · OI, price action and trade levels</div></div>', unsafe_allow_html=True)

def candles_frame(payload):
    if not isinstance(payload, dict):
        raise ValueError("Dhan candle response is not an object.")

    # Dhan chart APIs return parallel OHLC arrays. Accept both documented
    # timestamp and SDK-style start_time field names.
    timestamp_key = "timestamp" if "timestamp" in payload else "start_time"
    required = [timestamp_key, "open", "high", "low", "close"]
    missing = [key for key in required if key not in payload]
    if missing:
        available = ", ".join(str(k) for k in payload.keys())
        raise ValueError(
            "Dhan candle response is missing " + ", ".join(missing)
            + ". Fields received: " + (available or "none")
        )

    lengths = [len(payload[k]) for k in required if hasattr(payload[k], "__len__")]
    if len(lengths) != len(required) or not lengths or min(lengths) == 0:
        raise ValueError("Dhan returned empty or invalid candle arrays.")
    if len(set(lengths)) != 1:
        raise ValueError("Dhan candle arrays have mismatched lengths.")

    frame = pd.DataFrame({
        "timestamp": payload[timestamp_key],
        "open": payload["open"],
        "high": payload["high"],
        "low": payload["low"],
        "close": payload["close"],
    })
    numeric_ts = pd.to_numeric(frame["timestamp"], errors="coerce")
    if numeric_ts.notna().all():
        # Dhan timestamps are seconds from 1980-01-01, not Unix epoch.
        frame["time"] = pd.to_datetime(
            numeric_ts, unit="s", origin="1980-01-01", errors="coerce"
        )
    else:
        frame["time"] = pd.to_datetime(frame["timestamp"], errors="coerce")
    frame = frame.dropna(subset=["time"]).set_index("time").sort_index()
    for col in ["open", "high", "low", "close"]:
        frame[col] = pd.to_numeric(frame[col], errors="coerce")
    return frame.dropna(subset=["open", "high", "low", "close"])
def analyse_price(frame):
    d = frame.copy()
    d["ema20"] = d.close.ewm(span=20, adjust=False).mean()
    d["ema50"] = d.close.ewm(span=50, adjust=False).mean()
    d["swing_high"] = d.high.rolling(30, min_periods=10).max().shift(1)
    d["swing_low"] = d.low.rolling(30, min_periods=10).min().shift(1)
    d["swing_high"] = d.high.rolling(30, min_periods=10).max().shift(1)
    d["swing_low"] = d.low.rolling(30, min_periods=10).min().shift(1)
    last = d.iloc[-1]
    if last.close > last.ema20 > last.ema50:
        bias = "Bullish"
    elif last.close < last.ema20 < last.ema50:
        bias = "Bearish"
    else:
        bias = "Neutral / range-bound"
    return d, bias

with st.sidebar:
    st.header("Market section")
    section = st.radio("Choose market", ["1. NIFTY 50 Options", "2. MCX Futures", "3. NSE Stocks"], index=0)
    st.divider()
    st.header("Dhan connection")
    try:
        default_id = st.secrets.get("DHAN_CLIENT_ID", "")
        default_token = st.secrets.get("DHAN_ACCESS_TOKEN", "")
    except Exception:
        default_id, default_token = "", ""
    client_id = st.text_input("Dhan Client ID", value=default_id)
    access_token = st.text_input("Dhan Access Token", value=default_token, type="password")
    st.divider()
    st.caption("NIFTY 50 · nearest weekly expiry · 5-minute price data · 90-second refresh")
    refresh_now = st.button("↻ Refresh analysis now", type="primary", use_container_width=True)

if section == "2. MCX Futures":
    st_autorefresh(interval=90_000, key="mcx_futures_refresh")
    st.caption("MCX Futures · active contracts · 5-minute price and OI data · 90-second refresh")
    if not client_id or not access_token:
        st.info("Enter your Dhan Client ID and access token in the sidebar, or configure Streamlit Secrets.")
        st.stop()
    try:
        client = DhanOIClient(client_id, access_token)
        master_key = "mcx_master_" + client_id
        master_time_key = master_key + "_time"
        master_time = st.session_state.get(master_time_key)
        if master_key not in st.session_state or not master_time or (datetime.now() - master_time).total_seconds() > 3600:
            with st.spinner("Loading current MCX futures contracts…"):
                st.session_state[master_key] = client.mcx_futures_list()
                st.session_state[master_time_key] = datetime.now()
        contracts = st.session_state[master_key]
        if contracts.empty:
            st.warning("No active MCX futures contracts were found in Dhan's instrument master.")
            st.stop()
        labels = contracts["label"].astype(str).tolist()
        selected_label = st.selectbox("Select MCX futures contract", labels)
        selected = contracts[contracts["label"].astype(str) == selected_label].iloc[0]
        contract_id = str(selected["security_id"])
        st.caption("Contract: " + str(selected["SEM_TRADING_SYMBOL"]) + " · Expiry: " + selected["expiry_date"].strftime("%d %b %Y"))
        cache_key = "mcx_data_" + client_id + "_" + contract_id
        time_key = cache_key + "_time"
        cached = st.session_state.get(cache_key)
        cached_time = st.session_state.get(time_key)
        age = (datetime.now() - cached_time).total_seconds() if cached_time else None
        if cached is None or age is None or age >= 90:
            with st.spinner("Loading five-minute MCX price and OI candles…"):
                fresh = client.mcx_intraday(contract_id, interval="5", lookback_days=5)
                st.session_state[cache_key] = fresh
                st.session_state[time_key] = datetime.now()
                cached = fresh
        mcx_frame = candles_frame(cached)
        if mcx_frame.empty:
            raise ValueError("Dhan returned no MCX futures candles for this contract.")
        price_data, price_bias = analyse_price(mcx_frame)
        last = price_data.iloc[-1]
        latest_oi = None
        oi_change = None
        if "open_interest" in cached and len(cached["open_interest"]) == len(mcx_frame):
            oi_values = pd.to_numeric(pd.Series(cached["open_interest"]), errors="coerce").dropna()
            if not oi_values.empty:
                latest_oi = float(oi_values.iloc[-1])
                oi_change = float(oi_values.iloc[-1] - oi_values.iloc[-2]) if len(oi_values) > 1 else None
        if price_bias == "Bullish" and oi_change is not None and oi_change > 0:
            mcx_direction = "BULLISH"
            mcx_reason = "Price trend is bullish and futures OI is increasing (long build-up is a possible interpretation)."
        elif price_bias == "Bearish" and oi_change is not None and oi_change > 0:
            mcx_direction = "BEARISH"
            mcx_reason = "Price trend is bearish and futures OI is increasing (short build-up is a possible interpretation)."
        elif price_bias == "Bullish" and oi_change is not None and oi_change < 0:
            mcx_direction = "MIXED"
            mcx_reason = "Price is rising while OI is falling; possible short covering, not confirmed fresh longs."
        elif price_bias == "Bearish" and oi_change is not None and oi_change < 0:
            mcx_direction = "MIXED"
            mcx_reason = "Price is falling while OI is falling; possible long unwinding, not confirmed fresh shorts."
        else:
            mcx_direction = "NEUTRAL / MIXED"
            mcx_reason = "Price trend and OI do not provide a clear combined directional signal."
        a, b, c, d = st.columns(4)
        a.metric("Last price", format(float(last.close), ",.2f"))
        b.metric("Combined direction", mcx_direction)
        c.metric("Latest futures OI", format(latest_oi, ",.0f") if latest_oi is not None else "N/A")
        d.metric("Latest OI change", format(oi_change, "+,.0f") if oi_change is not None else "N/A")
        st.subheader("Market direction")
        st.write(mcx_reason)
        st.caption("Price-action view: " + price_bias + " · EMA 20/50 and rolling 30-bar levels on five-minute candles.")
        st.subheader("Price-action levels")
        p, q = st.columns(2)
        p.metric("Previous 30-bar high", format(float(last.swing_high), ",.2f") if pd.notna(last.swing_high) else "N/A")
        q.metric("Previous 30-bar low", format(float(last.swing_low), ",.2f") if pd.notna(last.swing_low) else "N/A")
        with st.expander("Detailed MCX futures data · OHLC, volume and OI", expanded=False):
            detail = mcx_frame.copy()
            if "open_interest" in cached and len(cached["open_interest"]) == len(detail):
                detail["open_interest"] = cached["open_interest"]
            if "volume" in cached and len(cached["volume"]) == len(detail):
                detail["volume"] = cached["volume"]
            st.dataframe(detail.tail(150).reset_index(), use_container_width=True, hide_index=True)
    except DhanAPIError as exc:
        st.error("Dhan API error: " + str(exc))
    except Exception as exc:
        st.error("MCX analysis error: " + str(exc))
    st.stop()

if section == "3. NSE Stocks":
    st.info("NSE Stocks is the third section and will be added after MCX Futures is verified.")
    st.stop()

st_autorefresh(interval=90_000, key="nifty_direction_levels_refresh")
if not client_id or not access_token:
    st.info("Enter your Dhan Client ID and access token in the sidebar, or configure DHAN_CLIENT_ID and DHAN_ACCESS_TOKEN in Streamlit Secrets.")
    st.stop()

try:
    client = DhanOIClient(client_id, access_token)
    expiry_key = "nifty_weekly_expiries_" + client_id
    if expiry_key not in st.session_state:
        with st.spinner("Loading NIFTY weekly expiry list…"):
            st.session_state[expiry_key] = client.expiry_list()
    today = date.today().isoformat()
    expiries = [x for x in st.session_state[expiry_key] if x >= today]
    if not expiries:
        st.error("No upcoming NIFTY expiry was returned by Dhan.")
        st.stop()
    expiry = expiries[0]
    data_key = "nifty_market_data_" + client_id + "_" + expiry
    fetched_at_key = data_key + "_fetched_at"
    cached = st.session_state.get(data_key)
    fetched_at = st.session_state.get(fetched_at_key)
    cache_age = (datetime.now() - fetched_at).total_seconds() if fetched_at else None
    should_fetch = cached is None or cache_age is None or cache_age >= 90
    if should_fetch:
        with st.spinner("Reading option-chain OI and NIFTY price data…"):
            try:
                fresh_chain = client.option_chain(expiry)
                fresh_candles = client.nifty_intraday(interval="5", lookback_days=5)
                cached = (fresh_chain, fresh_candles)
                st.session_state[data_key] = cached
                st.session_state[fetched_at_key] = datetime.now()
            except DhanAPIError as api_exc:
                if "429" in str(api_exc) and cached is not None:
                    st.warning("Dhan rate limit reached. Showing the last successful snapshot. Please wait before refreshing again.")
                else:
                    raise
    chain_data, candle_payload = cached
    chain = normalize_chain(chain_data)
    spot = float(chain_data.get("last_price") or 0)
    if spot <= 0:
        raise ValueError("NIFTY spot price is missing from Dhan option-chain data.")
    candle_data = candles_frame(candle_payload)
    if candle_data.empty:
        raise ValueError("Dhan returned no NIFTY price candles.")
    price_data, price_bias = analyse_price(candle_data)
    price_last = price_data.iloc[-1]
    chain_key = "nifty_weekly_oi_previous_" + client_id + "_" + expiry
    previous = st.session_state.get(chain_key)
    analysed = add_observed_changes(chain, previous)
    st.session_state[chain_key] = chain[["strike", "ce_oi", "pe_oi"]].copy()
    oi = analyse_oi(analysed, spot)
    oi_levels = build_levels(analysed, spot, width=5)
    oi_detail = detailed_oi_tables(analysed, spot)

    if oi["direction"] == "Bullish" and price_bias == "Bullish":
        direction = "BULLISH"
        explanation = "OI positioning and NIFTY price structure agree on the upside."
    elif oi["direction"] == "Bearish" and price_bias == "Bearish":
        direction = "BEARISH"
        explanation = "OI positioning and NIFTY price structure agree on the downside."
    elif oi["direction"] == "Neutral / mixed":
        direction = "NEUTRAL"
        explanation = "Option positioning is mixed; wait for a clearer directional edge."
    else:
        direction = "MIXED"
        explanation = "OI and price action do not agree. Avoid forcing a directional view."

    st.caption("Weekly expiry: " + expiry + " · Updated: " + datetime.now().strftime("%d %b %Y, %H:%M:%S") + " · Refresh: 90 seconds")
    a, b, c, d = st.columns(4)
    a.metric("NIFTY spot", format(spot, ",.2f"))
    b.metric("Combined direction", direction)
    c.metric("PCR", format(oi["pcr"], ".2f") if pd.notna(oi["pcr"]) else "N/A")
    d.metric("Max pain", format(oi["max_pain"], ",.0f") if oi["max_pain"] is not None else "N/A")
    st.subheader("Market direction")
    st.write(explanation)
    st.caption("OI view: " + oi["direction"] + " · Price-action view: " + price_bias + " · Price is checked against EMA 20 and EMA 50 on 5-minute candles.")

    support_candidates = [x for x in oi_levels if x["type"] == "Support candidate"]
    resistance_candidates = [x for x in oi_levels if x["type"] == "Resistance candidate"]
    with st.expander("Key trade levels · support and resistance", expanded=False):
        left, right = st.columns(2)
        with left:
            st.markdown("**Support candidates · PE OI below spot**")
            if support_candidates:
                st.dataframe(pd.DataFrame(support_candidates).rename(columns={"strike":"Level","oi":"PE OI","change":"Day OI change"})[["Level","PE OI","Day OI change"]], use_container_width=True, hide_index=True)
            else:
                st.info("No nearby PE support candidate.")
        with right:
            st.markdown("**Resistance candidates · CE OI above spot**")
            if resistance_candidates:
                st.dataframe(pd.DataFrame(resistance_candidates).rename(columns={"strike":"Level","oi":"CE OI","change":"Day OI change"})[["Level","CE OI","Day OI change"]], use_container_width=True, hide_index=True)
            else:
                st.info("No nearby CE resistance candidate.")

    st.subheader("Price-action levels")
    p, q = st.columns(2)
    p.metric("Previous 30-bar high (5-minute candles)", format(price_last.swing_high, ",.2f") if pd.notna(price_last.swing_high) else "N/A")
    q.metric("Previous 30-bar low (5-minute candles)", format(price_last.swing_low, ",.2f") if pd.notna(price_last.swing_low) else "N/A")
    st.caption("Price levels use the previous 30 five-minute bars, excluding the current bar. These are reference levels, not guaranteed turning points.")

    with st.expander("Complete 360° OI analysis · option chain, concentration, additions and unwinding", expanded=False):
        st.dataframe(oi_detail["chain"], use_container_width=True, hide_index=True)
        col1, col2 = st.columns(2)
        with col1:
            st.markdown("**Call OI concentration and additions**")
            st.dataframe(oi_detail["call_concentration"][["strike","ce_oi","ce_day_oi_change","ce_volume","ce_iv"]], use_container_width=True, hide_index=True)
            st.dataframe(oi_detail["call_additions"][["strike","ce_oi","ce_day_oi_change"]], use_container_width=True, hide_index=True)
            st.dataframe(oi_detail["call_unwinding"][["strike","ce_oi","ce_day_oi_change"]], use_container_width=True, hide_index=True)
        with col2:
            st.markdown("**Put OI concentration and additions**")
            st.dataframe(oi_detail["put_concentration"][["strike","pe_oi","pe_day_oi_change","pe_volume","pe_iv"]], use_container_width=True, hide_index=True)
            st.dataframe(oi_detail["put_additions"][["strike","pe_oi","pe_day_oi_change"]], use_container_width=True, hide_index=True)
            st.dataframe(oi_detail["put_unwinding"][["strike","pe_oi","pe_day_oi_change"]], use_container_width=True, hide_index=True)

    st.subheader("OI confirmation")
    x, y, z = st.columns(3)
    x.metric("Total CE OI", format(oi["ce_total_oi"], ",.0f"), format(oi["ce_day_change"], "+,.0f") + " vs previous OI")
    y.metric("Total PE OI", format(oi["pe_total_oi"], ",.0f"), format(oi["pe_day_change"], "+,.0f") + " vs previous OI")
    z.metric("OI support / resistance", str(oi["support_oi"]) + " / " + str(oi["resistance_oi"]))
    st.caption("Observed OI change is compared with the prior app snapshot; it starts after two successful refreshes. Previous-day OI change is sourced from Dhan previous_oi.")

except DhanAPIError as exc:
    st.error("Dhan API error: " + str(exc))
except Exception as exc:
    st.error("Analysis error: " + str(exc))

st.divider()
st.caption("Direction and levels only. No charts, option-buy calls or order placement. OI and price-action levels are analytical references, not guaranteed forecasts.")
