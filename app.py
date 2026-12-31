import streamlit as st
import pandas as pd
from datetime import date, datetime
from streamlit_autorefresh import st_autorefresh

from dhan_oi import DhanOIClient, DhanAPIError
from oi_engine import normalize_chain, add_observed_changes, analyse_oi, build_levels

st.set_page_config(page_title="Market Pulse | NIFTY OI", page_icon="📊", layout="wide")
st.markdown("""
<style>
.block-container{max-width:1700px;padding-top:1.1rem}
[data-testid="stMetric"]{background:rgba(35,65,90,.18);border:1px solid rgba(110,160,190,.22);padding:12px;border-radius:10px}
.mp-hero{padding:18px 22px;border-radius:14px;background:linear-gradient(110deg,#071a2a,#123550);border:1px solid #245574;margin-bottom:16px}
.mp-title{font-size:27px;font-weight:800;color:#f4f8fb}
.mp-sub{font-size:13px;color:#aac0d1}
</style>
""", unsafe_allow_html=True)
st.markdown('<div class="mp-hero"><div class="mp-title">📊 Market Pulse · NIFTY 50 Options OI</div><div class="mp-sub">Weekly expiry · Complete option-chain positioning · Direction · Support & resistance</div></div>', unsafe_allow_html=True)

with st.sidebar:
    st.header("Dhan connection")
    try:
        default_id = st.secrets.get("DHAN_CLIENT_ID", "")
        default_token = st.secrets.get("DHAN_ACCESS_TOKEN", "")
    except Exception:
        default_id, default_token = "", ""
    client_id = st.text_input("Dhan Client ID", value=default_id)
    access_token = st.text_input("Dhan Access Token", value=default_token, type="password")
    st.divider()
    st.markdown("**Analysis settings**")
    st.selectbox("Underlying", ["NIFTY 50"], disabled=True)
    st.selectbox("Expiry mode", ["Weekly · nearest available"], disabled=True)
    st.selectbox("Refresh interval", ["60 seconds"], disabled=True)
    refresh_now = st.button("↻ Refresh OI now", type="primary", use_container_width=True)

st_autorefresh(interval=60_000, key="nifty_weekly_oi_refresh")

if not client_id or not access_token:
    st.info("Enter your Dhan Client ID and access token in the sidebar, or configure DHAN_CLIENT_ID and DHAN_ACCESS_TOKEN in Streamlit Secrets.")
    st.stop()

try:
    client = DhanOIClient(client_id, access_token)
    expiry_key = f"nifty_expiries_{client_id}"
    if refresh_now or expiry_key not in st.session_state:
        with st.spinner("Loading available NIFTY expiries…"):
            st.session_state[expiry_key] = client.expiry_list()
    today = date.today().isoformat()
    expiries = [x for x in st.session_state[expiry_key] if x >= today]
    if not expiries:
        st.error("Dhan returned no upcoming NIFTY expiries. Check your Dhan API access and market calendar.")
        st.stop()
    expiry = expiries[0]

    chain_key = f"nifty_chain_{client_id}_{expiry}"
    previous_key = f"nifty_previous_{client_id}_{expiry}"
    with st.spinner("Fetching complete weekly option chain and calculating OI…"):
        data = client.option_chain(expiry)
    current = normalize_chain(data)
    previous = st.session_state.get(chain_key)
    analysed = add_observed_changes(current, previous)
    st.session_state[previous_key] = previous
    st.session_state[chain_key] = current[["strike", "ce_oi", "pe_oi"]].copy()
    spot = float(data.get("last_price") or 0)
    if spot <= 0:
        st.error("NIFTY spot price was missing from the option-chain response.")
        st.stop()

    summary = analyse_oi(analysed, spot)
    levels = build_levels(analysed, spot)
    st.caption(f"Selected weekly expiry: {expiry} · Underlying spot: {spot:,.2f} · Updated: {datetime.now():%d %b %Y, %H:%M:%S} · Refresh every 60 seconds")
    a,b,c,d,e = st.columns(5)
    a.metric("NIFTY Spot", f"{spot:,.2f}")
    b.metric("Market direction", summary["direction"])
    c.metric("PCR · total OI", f"{summary['pcr']:.2f}" if pd.notna(summary["pcr"]) else "N/A")
    d.metric("Max pain", f"{summary['max_pain']:,.0f}" if summary["max_pain"] is not None else "N/A")
    e.metric("Strikes analysed", f"{len(analysed)}")

    tab1,tab2,tab3 = st.tabs(["Market direction & levels", "360° OI analysis", "Complete option chain"])
    with tab1:
        st.subheader("NIFTY positioning bias")
        st.write("**" + summary["direction"] + "**")
        if summary["reasons"]:
            for reason in summary["reasons"]:
                st.write("• " + reason)
        else:
            st.write("• OI inputs are mixed; wait for more evidence.")
        left,right = st.columns(2)
        with left:
            st.metric("Largest PE OI support candidate", f"{summary['support_oi']:,.0f}" if summary["support_oi"] is not None else "N/A")
            st.metric("Largest PE OI addition strike", f"{summary['support_build']:,.0f}" if summary["support_build"] is not None else "N/A")
        with right:
            st.metric("Largest CE OI resistance candidate", f"{summary['resistance_oi']:,.0f}" if summary["resistance_oi"] is not None else "N/A")
            st.metric("Largest CE OI addition strike", f"{summary['resistance_build']:,.0f}" if summary["resistance_build"] is not None else "N/A")
        st.subheader("Nearby OI-based levels")
        if levels:
            level_df = pd.DataFrame(levels)
            st.dataframe(level_df, use_container_width=True, hide_index=True)
        else:
            st.info("No nearby levels could be calculated.")
        st.caption("These are OI positioning levels, not guaranteed price support/resistance. Confirm with spot price action.")
    with tab2:
        st.subheader("Call vs Put positioning")
        x,y = st.columns(2)
        x.metric("Total CE OI", f"{summary['ce_total_oi']:,.0f}", f"Previous-day change {summary['ce_day_change']:+,.0f}")
        y.metric("Total PE OI", f"{summary['pe_total_oi']:,.0f}", f"Previous-day change {summary['pe_day_change']:+,.0f}")
        st.subheader("OI change since this app started observing")
        if analysed["ce_observed_oi_change"].notna().any():
            st.write(f"CE observed OI change: {summary['ce_intraday_change']:+,.0f} · PE observed OI change: {summary['pe_intraday_change']:+,.0f}")
        else:
            st.info("First snapshot captured. The next 60-second refresh will calculate observed OI change against this snapshot.")
        chart = analysed.set_index("strike")[["ce_oi","pe_oi"]]
        st.bar_chart(chart, use_container_width=True)
        change_chart = analysed.set_index("strike")[["ce_day_oi_change","pe_day_oi_change"]]
        st.subheader("Previous-day OI change by strike")
        st.bar_chart(change_chart, use_container_width=True)
        st.caption("Dhan previous_oi is treated as previous-day OI. Observed change is measured between this app's snapshots and starts only after the first successful snapshot.")
    with tab3:
        st.subheader("Full weekly option chain")
        display = analysed.copy()
        st.dataframe(display, use_container_width=True, hide_index=True, height=650)
        csv = display.to_csv(index=False).encode("utf-8")
        st.download_button("Download complete OI table (CSV)", csv, "nifty_weekly_option_chain_oi.csv", "text/csv")

except DhanAPIError as exc:
    st.error(f"Dhan connection/API error: {exc}")
except Exception as exc:
    st.exception(exc)

st.divider()
st.caption("Read-only analysis. No orders are placed. Direction and OI levels are heuristic positioning context, not guaranteed forecasts or investment advice.")
