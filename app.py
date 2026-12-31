import streamlit as st
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import pandas as pd
from datetime import datetime
from dhan_client import DhanClient, DhanAPIError
from market_engine import enrich, confluence_zones, futures_positioning, trade_playbook

st.set_page_config(page_title="Market Pulse | Personal Pro", page_icon="📈", layout="wide")
st.markdown("""
<style>
.block-container{padding-top:1.2rem;max-width:1600px}
[data-testid="stMetric"]{background:rgba(128,128,128,.08);padding:12px;border-radius:10px}
</style>
""", unsafe_allow_html=True)
st.title("📈 Market Pulse — Personal Trading Workstation")
st.caption("DhanHQ • Live-refresh snapshots • OI • Price action • Dynamic support/resistance • Conditional trade plans")

with st.sidebar:
    st.header("Dhan connection")
    default_id, default_token = "", ""
    try:
        default_id=st.secrets.get("DHAN_CLIENT_ID","")
        default_token=st.secrets.get("DHAN_ACCESS_TOKEN","")
    except Exception:
        pass
    client_id=st.text_input("Dhan Client ID",value=default_id)
    token=st.text_input("Dhan Access Token",value=default_token,type="password")
    st.caption("Do not share your token or commit it to GitHub.")
    st.divider()
    st.header("Instrument")
    asset_class=st.selectbox("Market",["Index","NSE Stock","NSE Futures","MCX Futures","BSE Stock"])
    segment={"Index":"IDX_I","NSE Stock":"NSE_EQ","NSE Futures":"NSE_FNO","MCX Futures":"MCX_COMM","BSE Stock":"BSE_EQ"}[asset_class]
    defaults={"Index":"INDEX","NSE Stock":"EQUITY","NSE Futures":"FUTIDX","MCX Futures":"FUTCOM","BSE Stock":"EQUITY"}
    instrument=st.selectbox("Dhan instrument type",["INDEX","EQUITY","FUTIDX","FUTSTK","FUTCOM","OPTIDX","OPTSTK"],index=["INDEX","EQUITY","FUTIDX","FUTSTK","FUTCOM","OPTIDX","OPTSTK"].index(defaults[asset_class]))
    security_id=st.text_input("Dhan Security ID",value="13" if asset_class=="Index" else "",help="Use the current Dhan security master; futures IDs change with expiry.")
    interval=st.selectbox("Candle timeframe (minutes)",[1,5,15,25,60],index=2)
    days=st.slider("Lookback (calendar days)",2,90,15)
    auto_refresh=st.selectbox("Auto-refresh",["Off","15 seconds","30 seconds","1 minute","5 minutes"],index=3)
    include_oi=st.checkbox("Request OI candles",value=asset_class in ["NSE Futures","MCX Futures"])
    refresh_now=st.button("↻ REFRESH DATA & LEVELS",type="primary",use_container_width=True)

if auto_refresh!="Off":
    from streamlit_autorefresh import st_autorefresh
    seconds={"15 seconds":15,"30 seconds":30,"1 minute":60,"5 minutes":300}[auto_refresh]
    st_autorefresh(interval=seconds*1000,key="market_pulse_poll")

if not client_id or not token:
    st.info("Enter your Dhan Client ID and access token in the sidebar to begin.")
    st.stop()
if not security_id.strip():
    st.warning("Enter the Dhan Security ID for the selected instrument.")
    st.stop()

try:
    client=DhanClient(client_id,token)
    key=f"{segment}:{security_id}:{instrument}:{interval}:{days}:{include_oi}"
    should_fetch=refresh_now or auto_refresh!="Off" or key not in st.session_state
    if should_fetch:
        with st.spinner("Fetching latest Dhan candles and quote; recalculating levels…"):
            candles=client.intraday(security_id,segment,instrument,interval,days,include_oi)
            quote=client.quote(security_id,segment)
            st.session_state[key]={"candles":candles,"quote":quote,"fetched_at":datetime.now()}
    cached=st.session_state[key]
    raw,quote=cached["candles"],cached["quote"]
    if raw.empty:
        st.warning("Dhan returned no candles. Check security ID, segment, instrument type and date range.")
        st.stop()
    d=enrich(raw)
    last=d.iloc[-1]
    ltp=float(quote.get("last_price",last.close))
    prev=float(d.close.iloc[-2]) if len(d)>1 else float(last.close)
    change=ltp-prev
    pct=change/prev*100 if prev else 0
    zones=confluence_zones(d,current_price=ltp)
    plan=trade_playbook(d,zones,ltp)
    support,resistance=plan["support"],plan["resistance"]
    oi_now=quote.get("oi")
    volume_now=quote.get("volume",last.volume)
    a,b,c,e,f=st.columns(5)
    a.metric("LTP",f"{ltp:,.2f}",f"{change:+,.2f} ({pct:+.2f}%)")
    b.metric("Volume",f"{float(volume_now or 0):,.0f}")
    c.metric("Open interest",f"{float(oi_now):,.0f}" if oi_now is not None else (f"{float(last.oi):,.0f}" if "oi" in d and pd.notna(last.get("oi")) else "N/A"))
    e.metric("RSI (14)",f"{last.rsi:.1f}" if pd.notna(last.rsi) else "N/A")
    f.metric("ATR (14)",f"{last.atr:,.2f}" if pd.notna(last.atr) else "N/A")
    st.caption(f"Data fetched: {cached['fetched_at']:%d %b %Y, %H:%M:%S} • Refresh fetches new candles and recalculates all levels.")

    tab1,tab2,tab3=st.tabs(["🎯 Action plan & levels","📊 Chart & indicators","🧭 OI / derivatives"])
    with tab1:
        st.subheader("Nearest live support and resistance")
        left,right=st.columns(2)
        with left:
            st.markdown("**Nearest support**")
            if support:
                st.metric("Support zone",f"{support['zone_low']:,.2f} – {support['zone_high']:,.2f}",f"Confluence {support['score']}/100")
                st.caption(support["sources"])
            else: st.info("No reliable support below current price in the loaded sample.")
        with right:
            st.markdown("**Nearest resistance**")
            if resistance:
                st.metric("Resistance zone",f"{resistance['zone_low']:,.2f} – {resistance['zone_high']:,.2f}",f"Confluence {resistance['score']}/100")
                st.caption(resistance["sources"])
            else: st.info("No reliable resistance above current price in the loaded sample.")
        st.metric("Trend filter",plan["trend"])
        st.subheader("What to do when price reaches a level")
        st.warning("These are conditional setups, not instant buy/sell calls. Wait for the candle-close trigger; do not enter merely because price touches a zone.")
        for item in plan["scenarios"]:
            with st.expander(item["title"],expanded=False):
                st.write(f"**Status:** {item['status']}")
                st.write(f"**Trigger:** {item['trigger']}")
                st.write(f"**Entry condition:** {item['entry']}")
                st.write(f"**Stop-loss reference:** {item['stop']}")
                st.write(f"**Target reference:** {item['target']}")
        filters=plan["filters"]
        st.caption(f"Confirmation checks: RSI {filters['rsi']:.1f} • Volume {filters['volume']:,.0f} vs 20-bar average {filters['volume_average']:,.0f} • Volume expansion: {'Yes' if filters['volume_confirmation'] else 'No'}")
        st.subheader("All calculated zones")
        if zones.empty:
            st.info("Insufficient candles to calculate zones.")
        else:
            show=zones.copy()
            for col in ["zone_low","zone_high","mid"]:
                show[col]=show[col].map(lambda x:f"{x:,.2f}")
            st.dataframe(show[["side","zone_low","zone_high","mid","score","sources","distance_atr"]],use_container_width=True,hide_index=True)
            st.caption("Confluence score is a heuristic ranking, not a probability. Zones are recalculated from the latest fetched candles; volume nodes are candle-OHLCV approximations.")
    with tab2:
        fig=make_subplots(rows=2,cols=1,shared_xaxes=True,vertical_spacing=.04,row_heights=[.75,.25])
        x=d.index
        fig.add_trace(go.Candlestick(x=x,open=d.open,high=d.high,low=d.low,close=d.close,name="Price"),row=1,col=1)
        for col,name in [("ema_9","EMA 9"),("ema_20","EMA 20"),("ema_50","EMA 50"),("vwap","Session VWAP")]:
            fig.add_trace(go.Scatter(x=x,y=d[col],name=name,mode="lines"),row=1,col=1)
        for _,z in zones.iterrows():
            fig.add_hrect(y0=z.zone_low,y1=z.zone_high,fillcolor="green" if z.side=="Support" else "red",opacity=.10,line_width=0,row=1,col=1,annotation_text=f"{z.side} {z.score}/100",annotation_position="top left")
        fig.add_trace(go.Bar(x=x,y=d.volume,name="Volume"),row=2,col=1)
        fig.update_layout(height=740,xaxis_rangeslider_visible=False,template="plotly_dark",legend_orientation="h",margin=dict(l=20,r=20,t=35,b=20))
        st.plotly_chart(fig,use_container_width=True)
        st.subheader("Indicator matrix")
        cols=["close","ema_9","ema_20","ema_50","ema_200","vwap","rsi","atr","macd","macd_signal","volume","oi"]
        st.dataframe(d[[c for c in cols if c in d.columns]].tail(40).sort_index(ascending=False),use_container_width=True)
    with tab3:
        st.subheader("Futures price / OI interpretation")
        st.info(futures_positioning(d))
        if "oi" in d and d.oi.notna().any():
            figoi=go.Figure(go.Scatter(x=d.index,y=d.oi,name="Open Interest",mode="lines"))
            figoi.update_layout(template="plotly_dark",height=350)
            st.plotly_chart(figoi,use_container_width=True)
        else:
            st.warning("OI candles are not present for this instrument/feed. Strike-wise option-chain OI, PCR and max pain are a separate integration phase.")
        st.subheader("Quote snapshot")
        st.json({k:quote.get(k) for k in ["last_price","oi","volume","average_price","buy_quantity","sell_quantity","oi_day_high","oi_day_low"] if k in quote})
    st.download_button("Download candles + indicators CSV",d.to_csv().encode("utf-8"),"market_pulse_analysis.csv","text/csv")
except DhanAPIError as exc:
    st.error(str(exc))
except Exception as exc:
    st.exception(exc)

st.divider()
st.caption("Personal analytical workstation only. No orders are placed. I'm not a financial advisor; all setups are conditional, require independent validation and carry trading risk.")
