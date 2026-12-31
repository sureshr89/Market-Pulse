import streamlit as st
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import pandas as pd
from dhan_client import DhanClient, DhanAPIError
from market_engine import enrich, confluence_zones, futures_positioning

st.set_page_config(page_title="Market Pulse | Pro", page_icon="📈", layout="wide")
st.markdown("""
<style>
.block-container{padding-top:1.2rem;max-width:1600px}
[data-testid="stMetric"]{background:rgba(128,128,128,.08);padding:12px;border-radius:10px}
</style>
""", unsafe_allow_html=True)
st.title("📈 Market Pulse — Professional Market Intelligence")
st.caption("DhanHQ market data • Price action • OI • Volume • Dynamic support & resistance")

with st.sidebar:
    st.header("Dhan connection")
    default_id, default_token = "", ""
    try:
        default_id = st.secrets.get("DHAN_CLIENT_ID", "")
        default_token = st.secrets.get("DHAN_ACCESS_TOKEN", "")
    except Exception:
        pass
    client_id = st.text_input("Dhan Client ID", value=default_id)
    token = st.text_input("Dhan Access Token", value=default_token, type="password")
    st.caption("Credentials are used for this session only unless configured in Streamlit Secrets.")
    st.divider()
    st.header("Instrument")
    asset_class = st.selectbox("Market", ["Index", "NSE Stock", "NSE Futures", "MCX Futures", "BSE Stock"])
    segment_map = {"Index":"IDX_I", "NSE Stock":"NSE_EQ", "NSE Futures":"NSE_FNO",
                   "MCX Futures":"MCX_COMM", "BSE Stock":"BSE_EQ"}
    segment = segment_map[asset_class]
    instrument_default = "INDEX" if asset_class == "Index" else ("EQUITY" if "Stock" in asset_class else "FUTCOM" if asset_class=="MCX Futures" else "FUTIDX" if asset_class=="NSE Futures" else "INDEX")
    instrument = st.selectbox("Dhan instrument type", ["INDEX","EQUITY","FUTIDX","FUTSTK","FUTCOM","OPTIDX","OPTSTK"], index=["INDEX","EQUITY","FUTIDX","FUTSTK","FUTCOM","OPTIDX","OPTSTK"].index(instrument_default))
    security_id = st.text_input("Dhan Security ID", value="13" if asset_class=="Index" else "", help="Use the current Dhan security master. IDs vary by contract and expiry.")
    interval = st.selectbox("Candle timeframe (minutes)", [1,5,15,25,60], index=2)
    days = st.slider("Lookback (calendar days)", 2, 90, 10)
    refresh = st.selectbox("Auto-refresh interval", ["Manual", "15 seconds", "30 seconds", "1 minute", "5 minutes"])
    include_oi = st.checkbox("Request OI candles (derivatives)", value=asset_class in ["NSE Futures","MCX Futures"])
    run = st.button("↻ Fetch / Refresh analysis", type="primary", use_container_width=True)

if refresh != "Manual":
    from streamlit_autorefresh import st_autorefresh
    seconds = {"15 seconds":15,"30 seconds":30,"1 minute":60,"5 minutes":300}[refresh]
    st_autorefresh(interval=seconds*1000, key="market_pulse_refresh")

if not client_id or not token:
    st.info("Enter your Dhan Client ID and access token in the sidebar to connect.")
    st.stop()
if not security_id.strip():
    st.warning("Enter the Dhan Security ID for the selected instrument.")
    st.stop()

# Refresh on each Streamlit rerun when auto-refresh is enabled; manual button is also available.
try:
    client = DhanClient(client_id, token)
    cache_key = f"{segment}:{security_id}:{instrument}:{interval}:{days}:{include_oi}"
    if run or cache_key not in st.session_state:
        with st.spinner("Fetching candles and quote from DhanHQ…"):
            candles = client.intraday(security_id, segment, instrument, interval, days, include_oi)
            quote = client.quote(security_id, segment)
            st.session_state[cache_key] = {"candles": candles, "quote": quote}
    elif refresh != "Manual":
        with st.spinner("Refreshing market data…"):
            candles = client.intraday(security_id, segment, instrument, interval, days, include_oi)
            quote = client.quote(security_id, segment)
            st.session_state[cache_key] = {"candles": candles, "quote": quote}
    data = st.session_state[cache_key]
    raw = data["candles"]
    quote = data["quote"]
    if raw.empty:
        st.warning("Dhan returned no candles for this instrument/time range.")
        st.stop()
    d = enrich(raw)
    last = d.iloc[-1]
    ltp = float(quote.get("last_price", last.close))
    prev = float(d.close.iloc[-2]) if len(d)>1 else float(last.close)
    change = ltp-prev
    pct = change/prev*100 if prev else 0
    oi_now = quote.get("oi")
    volume_now = quote.get("volume", last.volume)
    a,b,c,e,f = st.columns(5)
    a.metric("Last traded price", f"{ltp:,.2f}", f"{change:+,.2f} ({pct:+.2f}%)")
    b.metric("Volume", f"{float(volume_now or 0):,.0f}")
    c.metric("Open interest", f"{float(oi_now or last.get('oi',0) or 0):,.0f}" if oi_now is not None or "oi" in d else "N/A")
    e.metric("RSI (14)", f"{last.rsi:.1f}" if pd.notna(last.rsi) else "N/A")
    f.metric("ATR (14)", f"{last.atr:,.2f}" if pd.notna(last.atr) else "N/A")

    zones = confluence_zones(d)
    tab1,tab2,tab3 = st.tabs(["📊 Price & Levels","🧭 Derivatives / OI","📋 Indicator Matrix"])
    with tab1:
        fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=.04,
                            row_heights=[.75,.25])
        x = d.index
        fig.add_trace(go.Candlestick(x=x,open=d.open,high=d.high,low=d.low,close=d.close,name="Price"),row=1,col=1)
        for col,name in [("ema_9","EMA 9"),("ema_20","EMA 20"),("ema_50","EMA 50"),("vwap","VWAP")]:
            fig.add_trace(go.Scatter(x=x,y=d[col],name=name,mode="lines"),row=1,col=1)
        for _,z in zones.iterrows():
            fig.add_hrect(y0=z.zone_low,y1=z.zone_high,fillcolor="green" if z.side=="Support" else "red",
                          opacity=.10,line_width=0,row=1,col=1,
                          annotation_text=f"{z.side} {z.score}/100",annotation_position="top left")
        fig.add_trace(go.Bar(x=x,y=d.volume,name="Volume"),row=2,col=1)
        fig.update_layout(height=740,xaxis_rangeslider_visible=False,template="plotly_dark",
                          legend_orientation="h",margin=dict(l=20,r=20,t=35,b=20))
        st.plotly_chart(fig,use_container_width=True)
        st.subheader("Dynamic confluence zones")
        if zones.empty:
            st.info("Not enough history to calculate reliable zones.")
        else:
            show = zones.copy()
            for col in ["zone_low","zone_high","mid"]:
                show[col] = show[col].map(lambda x:f"{x:,.2f}")
            st.dataframe(show[["side","zone_low","zone_high","mid","score","sources","distance_atr"]],
                         use_container_width=True,hide_index=True)
            st.caption("Score is a heuristic confluence score, not a probability or guaranteed reaction. Volume nodes are estimated from candle OHLCV, not tick-level volume-at-price.")
    with tab2:
        st.subheader("Futures price / OI interpretation")
        st.info(futures_positioning(d))
        if "oi" in d and d.oi.notna().any():
            figoi=go.Figure()
            figoi.add_trace(go.Scatter(x=d.index,y=d.oi,name="Open Interest",mode="lines"))
            figoi.update_layout(template="plotly_dark",height=350)
            st.plotly_chart(figoi,use_container_width=True)
        else:
            st.warning("This instrument/timeframe did not return OI candles. For option-chain PCR, strike-wise Call/Put OI walls and Greeks, connect the relevant Dhan option-chain endpoint and expiry contract mapping in the next module.")
        st.subheader("Quote snapshot")
        st.json({k:quote.get(k) for k in ["last_price","oi","volume","average_price","buy_quantity","sell_quantity","oi_day_high","oi_day_low"] if k in quote})
    with tab3:
        st.subheader("Indicator matrix")
        cols=["close","ema_9","ema_20","ema_50","ema_200","vwap","rsi","atr","macd","macd_signal","volume","oi"]
        available=[x for x in cols if x in d.columns]
        st.dataframe(d[available].tail(30).sort_index(ascending=False),use_container_width=True)
        trend = "Bullish" if ltp>last.ema_20>last.ema_50 else "Bearish" if ltp<last.ema_20<last.ema_50 else "Mixed"
        st.metric("EMA trend filter",trend)
    st.caption(f"Last candle: {d.index[-1]} • Data source: DhanHQ • Refresh is snapshot/polling based.")
    st.download_button("Download candles + indicators CSV",d.to_csv().encode("utf-8"),"market_pulse_analysis.csv","text/csv")
except DhanAPIError as exc:
    st.error(str(exc))
except Exception as exc:
    st.exception(exc)

st.divider()
st.caption("Market Pulse is an analytical tool, not investment advice. No order placement is enabled. Validate instrument IDs, feed entitlements, API limits and data freshness before relying on any output.")
