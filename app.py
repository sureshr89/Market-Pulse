import streamlit as st
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import pandas as pd
from datetime import datetime
from dhan_client import DhanClient, DhanAPIError
from market_engine import enrich, confluence_zones, futures_positioning, trade_playbook

st.set_page_config(page_title="Market Pulse | Live Trading Dashboard", page_icon="📈", layout="wide")
st.markdown("""
<style>
.block-container{padding-top:1rem;max-width:1800px}
[data-testid="stMetric"]{background:linear-gradient(145deg,rgba(20,42,62,.72),rgba(10,22,36,.78));border:1px solid rgba(80,150,190,.22);padding:13px 15px;border-radius:12px}
[data-testid="stMetricLabel"]{color:#9fb4c8}
[data-testid="stMetricValue"]{font-weight:750}
.stTabs [data-baseweb="tab-list"]{gap:8px}
.stTabs [data-baseweb="tab"]{background:rgba(30,55,78,.45);border-radius:8px 8px 0 0;padding:10px 16px}
.mp-hero{background:linear-gradient(110deg,#071b2b,#102b40 60%,#0a1b2c);border:1px solid #1e4965;border-radius:14px;padding:18px 20px;margin:8px 0 16px}
.mp-kicker{color:#77b9df;font-size:12px;font-weight:700;letter-spacing:1.2px;text-transform:uppercase}
.mp-title{font-size:25px;font-weight:800;color:#f3f8fc;margin:4px 0}
.mp-sub{color:#a8bdcf;font-size:13px}
.mp-panel{background:rgba(15,35,52,.72);border:1px solid rgba(85,140,175,.25);border-radius:12px;padding:14px 16px;min-height:130px}
.mp-green{color:#35d48a;font-weight:750}.mp-red{color:#ff727b;font-weight:750}.mp-amber{color:#f4c56a;font-weight:750}
div[data-testid="stDataFrame"]{border:1px solid rgba(85,140,175,.2);border-radius:10px}
</style>
""", unsafe_allow_html=True)
st.markdown("""
<div class="mp-hero">
  <div class="mp-kicker">DhanHQ · Personal market intelligence</div>
  <div class="mp-title">📈 Market Pulse</div>
  <div class="mp-sub">Live market snapshot · Price action · OI context · Dynamic levels · Conditional trade plans</div>
</div>
""", unsafe_allow_html=True)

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
    mcx_commodity=""
    contract_label=""
    if asset_class=="MCX Futures":
        mcx_commodity=st.selectbox("MCX commodity",["GOLD","GOLD MINI","SILVER","SILVER MINI","CRUDEOIL","CRUDEOIL MINI","NATURALGAS","COPPER","ZINC","ALUMINIUM","LEAD","NICKEL"])
        contract_label=st.text_input("Contract / expiry label (optional)",placeholder="e.g. GOLD near-month expiry")
        instrument="FUTCOM"
        st.caption("MCX segment and FUTCOM instrument type are selected automatically.")
    else:
        instrument=st.selectbox("Dhan instrument type",["INDEX","EQUITY","FUTIDX","FUTSTK","FUTCOM","OPTIDX","OPTSTK"],index=["INDEX","EQUITY","FUTIDX","FUTSTK","FUTCOM","OPTIDX","OPTSTK"].index(defaults[asset_class]))
    security_id=st.text_input("Dhan Security ID",value="13" if asset_class=="Index" else "",help="Enter the exact current contract Security ID from Dhan security master. MCX contract IDs change with expiry; commodity name alone is not a valid ID.")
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
    key=f"{segment}:{security_id}:{instrument}:{mcx_commodity}:{contract_label}:{interval}:{days}:{include_oi}"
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
    instrument_title = f"{mcx_commodity} FUTURES" if asset_class=="MCX Futures" else asset_class
    if contract_label:
        instrument_title += f" · {contract_label}"
    st.subheader(instrument_title)
    st.caption(f"Data fetched: {cached['fetched_at']:%d %b %Y, %H:%M:%S} • Refresh fetches new candles and recalculates all levels.")

    # Descriptive market regime; this is context, not a predictive signal.
    ema_fast=float(last.ema_20) if pd.notna(last.ema_20) else float(last.close)
    ema_slow=float(last.ema_50) if pd.notna(last.ema_50) else float(last.close)
    rsi_value=float(last.rsi) if pd.notna(last.rsi) else 50.0
    if float(last.close)>ema_fast and ema_fast>ema_slow and rsi_value>=52:
        regime,regime_class,action_hint="Bullish bias","mp-green","Look for confirmed pullbacks or breakouts"
    elif float(last.close)<ema_fast and ema_fast<ema_slow and rsi_value<=48:
        regime,regime_class,action_hint="Bearish bias","mp-red","Look for confirmed rallies failing or breakdowns"
    else:
        regime,regime_class,action_hint="Mixed / sideways","mp-amber","Wait for a cleaner setup; avoid forcing a trade"
    st.markdown(f"""
    <div class="mp-panel">
      <div class="mp-kicker">Market action centre · selected instrument</div>
      <div style="display:flex;align-items:center;gap:18px;flex-wrap:wrap;margin-top:7px">
        <div style="font-size:23px;font-weight:800" class="{regime_class}">{regime}</div>
        <div style="color:#d7e5ef">{action_hint}</div>
      </div>
      <div class="mp-sub" style="margin-top:8px">Trend context: price {('above' if float(last.close)>ema_fast else 'below')} EMA 20 · RSI {rsi_value:.1f} · Refresh: {auto_refresh}</div>
    </div>
    """, unsafe_allow_html=True)

    tab1,tab2,tab3=st.tabs(["🎯 Action Centre & Levels","📊 Chart & Indicators","🧭 OI / Derivatives"])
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
        st.subheader("Trade playbook · what to do next")
        st.warning("Conditional setups only. Wait for the completed-candle trigger; a level touch alone is not an entry signal.")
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
        st.subheader("Options contract selector")
        if asset_class=="MCX Futures":
            st.warning("MCX options are not selected from this futures screen. Exact MCX option recommendations require live MCX option-chain contracts, strike-wise OI, IV, Greeks and bid/ask liquidity.")
            st.caption("This MCX view analyses the selected FUTCOM futures contract. It does not substitute a futures signal for an options-buy recommendation.")
        else:
            st.warning("Exact CE/PE contract recommendations are not enabled yet. This build does not have live strike-wise option-chain data, IV, Greeks, expiry liquidity or bid/ask analysis, so it will not invent an option contract.")
            st.caption("Next integration: Dhan option-chain feed → expiry and strike scan → liquidity/IV/Greeks filters → conditional premium entry, stop and target.")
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
