"""Transparent indicator and dynamic support/resistance engine."""
import numpy as np
import pandas as pd

def enrich(frame: pd.DataFrame) -> pd.DataFrame:
    d = frame.copy()
    c, h, l, v = d.close, d.high, d.low, d.volume.fillna(0)
    d["ema_9"] = c.ewm(span=9, adjust=False).mean()
    d["ema_20"] = c.ewm(span=20, adjust=False).mean()
    d["ema_50"] = c.ewm(span=50, adjust=False).mean()
    d["ema_200"] = c.ewm(span=200, adjust=False).mean()
    delta = c.diff()
    gain, loss = delta.clip(lower=0), -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1/14, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1/14, adjust=False).mean().replace(0, np.nan)
    d["rsi"] = 100 - 100 / (1 + avg_gain / avg_loss)
    tr = pd.concat([h-l, (h-c.shift()).abs(), (l-c.shift()).abs()], axis=1).max(axis=1)
    d["atr"] = tr.ewm(alpha=1/14, adjust=False).mean()
    typical = (h+l+c)/3
    if isinstance(d.index, pd.DatetimeIndex):
        session = pd.Series(d.index.date, index=d.index)
        d["vwap"] = (typical*v).groupby(session).cumsum() / v.groupby(session).cumsum().replace(0, np.nan)
    else:
        d["vwap"] = (typical*v).cumsum() / v.replace(0, np.nan).cumsum()
    fast, slow = c.ewm(span=12, adjust=False).mean(), c.ewm(span=26, adjust=False).mean()
    d["macd"] = fast-slow
    d["macd_signal"] = d.macd.ewm(span=9, adjust=False).mean()
    d["vol_sma20"] = v.rolling(20, min_periods=3).mean()
    return d

def _prior_session_pivots(d):
    if not isinstance(d.index, pd.DatetimeIndex):
        return []
    session = pd.Series(d.index.date, index=d.index)
    daily = d.groupby(session).agg(high=("high","max"), low=("low","min"), close=("close","last"))
    if len(daily) < 2:
        return []
    # Last row is usually the current, incomplete session. Use the previous date.
    prev = daily.iloc[-2]
    h, l, c = float(prev.high), float(prev.low), float(prev.close)
    p = (h+l+c)/3
    return [(p,"Prior-day pivot"), (2*p-l,"Prior R1"), (2*p-h,"Prior S1"),
            (p+(h-l),"Prior R2"), (p-(h-l),"Prior S2")]

def _pivot_candidates(d):
    points = []
    # Confirmed swing pivots only; avoids using an unconfirmed last-bar pivot.
    for i in range(2, len(d)-2):
        hi, lo = float(d.high.iloc[i]), float(d.low.iloc[i])
        if hi >= float(d.high.iloc[i-2:i+3].max()):
            points.append((hi,"Swing high"))
        if lo <= float(d.low.iloc[i-2:i+3].min()):
            points.append((lo,"Swing low"))
    points.extend(_prior_session_pivots(d))
    last = d.iloc[-1]
    if pd.notna(last.get("vwap")):
        points.append((float(last.vwap),"Session VWAP"))
    return points

def confluence_zones(frame: pd.DataFrame, max_zones: int = 12, current_price: float = None) -> pd.DataFrame:
    columns = ["zone_low","zone_high","mid","score","sources","side","distance_atr"]
    if len(frame) < 10:
        return pd.DataFrame(columns=columns)
    d = enrich(frame)
    px = float(current_price) if current_price is not None else float(d.close.iloc[-1])
    atr = float(d.atr.iloc[-1]) if pd.notna(d.atr.iloc[-1]) else px*.005
    atr = max(atr, px*0.0001)
    tolerance = max(atr*.20, px*.0004)
    candidates = _pivot_candidates(d)

    # Candle-volume price nodes are an approximation, not exchange tick-level volume profile.
    typical = (d.high+d.low+d.close)/3
    bins = max(12, min(60, int(np.sqrt(len(d))*2)))
    hist, edges = np.histogram(typical, bins=bins, weights=d.volume.fillna(0))
    for j in np.argsort(hist)[-min(6,len(hist)):]:
        candidates.append(((edges[j]+edges[j+1])/2,"Candle-volume node"))

    candidates = sorted((float(p),s) for p,s in candidates if np.isfinite(p))
    clusters = []
    for price, source in candidates:
        if clusters and abs(price-np.mean([x[0] for x in clusters[-1]])) <= tolerance:
            clusters[-1].append((price,source))
        else:
            clusters.append([(price,source)])

    rows=[]
    for cluster in clusters:
        vals=[x[0] for x in cluster]
        sources=sorted(set(x[1] for x in cluster))
        mid=float(np.mean(vals))
        if abs(mid-px) > max(atr*12,px*.12):
            continue
        # Retests are counted as candle touches around the zone, capped to limit score inflation.
        touches=int(((d.low <= max(vals)+tolerance) & (d.high >= min(vals)-tolerance)).sum())
        score=min(95, 25+12*len(sources)+min(touches,6)*3)
        rows.append({
            "zone_low":min(vals)-tolerance/2, "zone_high":max(vals)+tolerance/2,
            "mid":mid, "score":score, "sources":", ".join(sources),
            "side":"Support" if mid < px else "Resistance",
            "distance_atr":abs(mid-px)/atr
        })
    out=pd.DataFrame(rows,columns=columns)
    if out.empty:
        return out
    # Keep closest meaningful levels on both sides, not only the highest-scoring distant levels.
    below=out[out.mid < px].sort_values("distance_atr").head(max_zones//2)
    above=out[out.mid >= px].sort_values("distance_atr").head(max_zones-max_zones//2)
    return pd.concat([below,above]).sort_values("mid").reset_index(drop=True)

def nearest_levels(zones: pd.DataFrame, price: float):
    if zones.empty:
        return None, None
    supports=zones[(zones.side=="Support") & (zones.zone_high < price)].sort_values("distance_atr")
    resistances=zones[(zones.side=="Resistance") & (zones.zone_low >= price)].sort_values("distance_atr")
    support=supports.iloc[0].to_dict() if not supports.empty else None
    resistance=resistances.iloc[0].to_dict() if not resistances.empty else None
    return support,resistance

def trade_playbook(d: pd.DataFrame, zones: pd.DataFrame, price: float):
    """Conditional scenarios; these are not automatic trade calls."""
    last=d.iloc[-1]
    atr=float(last.atr) if pd.notna(last.atr) else price*.005
    atr=max(atr,price*.0005)
    support,resistance=nearest_levels(zones,price)
    lower_levels=zones[(zones.side=="Support") & (zones.zone_high < price)].sort_values("distance_atr")
    upper_levels=zones[(zones.side=="Resistance") & (zones.zone_low >= price)].sort_values("distance_atr")
    next_support=lower_levels.iloc[1].to_dict() if len(lower_levels)>1 else None
    next_resistance=upper_levels.iloc[1].to_dict() if len(upper_levels)>1 else None
    ema20=float(last.ema_20) if pd.notna(last.ema_20) else price
    ema50=float(last.ema_50) if pd.notna(last.ema_50) else price
    rsi=float(last.rsi) if pd.notna(last.rsi) else 50
    vol=float(last.volume) if pd.notna(last.volume) else 0
    volavg=float(last.vol_sma20) if pd.notna(last.vol_sma20) else 0
    volume_ok=volavg>0 and vol>volavg*1.2
    trend="Bullish" if price>ema20 and ema20>ema50 else "Bearish" if price<ema20 and ema20<ema50 else "Mixed"
    result={"trend":trend,"support":support,"resistance":resistance,"scenarios":[]}
    buffer=max(atr*.15,price*.0003)
    if support:
        entry_low=float(support["zone_low"])
        entry_high=float(support["zone_high"])
        result["scenarios"].append({
            "title":"BUY setup — support bounce",
            "trigger":f"Only consider after price tests {entry_low:,.2f}–{entry_high:,.2f} and a completed candle reclaims the zone high ({entry_high:,.2f}). Prefer bullish candle, RSI improving and volume confirmation.",
            "entry":f"After confirmed reclaim above {entry_high:,.2f}; avoid buying while price is still falling into support.",
            "stop":f"Below {entry_low-buffer:,.2f} (zone low minus 0.15 ATR buffer).",
            "target":f"First target: {resistance['zone_low']:,.2f}" if resistance else "First target: next confirmed resistance zone; no target available in current sample.",
            "status":"Trend-aligned" if trend=="Bullish" else "Counter-trend / wait for stronger confirmation",
            "side":"BUY"
        })
        result["scenarios"].append({
            "title":"SELL setup — support breakdown",
            "trigger":f"Only consider after a completed candle closes below {entry_low-buffer:,.2f}, ideally with volume above 1.2× its 20-bar average.",
            "entry":f"Breakdown close below {entry_low-buffer:,.2f}, or a failed retest from underneath.",
            "stop":f"Above {entry_high+buffer:,.2f}.",
            "target":f"Next lower support: {next_support['zone_high']:,.2f}" if next_support else "No second lower support is available in the loaded sample; do not assume a target.",
            "status":"Needs downside confirmation",
            "side":"SELL"
        })
    if resistance:
        entry_low=float(resistance["zone_low"])
        entry_high=float(resistance["zone_high"])
        result["scenarios"].append({
            "title":"BUY setup — resistance breakout",
            "trigger":f"Only consider after a completed candle closes above {entry_high+buffer:,.2f}; prefer volume expansion and price holding above the zone on retest.",
            "entry":f"Close above {entry_high+buffer:,.2f}, or successful retest from above.",
            "stop":f"Below {entry_low-buffer:,.2f}.",
            "target":f"Next higher resistance: {next_resistance['zone_low']:,.2f}" if next_resistance else "No second higher resistance is available in the loaded sample; trail with ATR rather than inventing a target.",
            "status":"Trend-aligned" if trend=="Bullish" else "Needs trend confirmation",
            "side":"BUY"
        })
        result["scenarios"].append({
            "title":"SELL setup — resistance rejection",
            "trigger":f"Only consider after price rejects {entry_low:,.2f}–{entry_high:,.2f} and a completed candle closes back below {entry_low:,.2f}.",
            "entry":f"After confirmed close back below {entry_low:,.2f}.",
            "stop":f"Above {entry_high+buffer:,.2f}.",
            "target":f"First target: {support['zone_high']:,.2f}" if support else "First target: next confirmed support zone; no target available in current sample.",
            "status":"Trend-aligned" if trend=="Bearish" else "Counter-trend / wait for stronger confirmation",
            "side":"SELL"
        })
    result["filters"]={"rsi":rsi,"volume_confirmation":volume_ok,"volume":vol,"volume_average":volavg}
    return result

def futures_positioning(d: pd.DataFrame) -> str:
    if "oi" not in d or d.oi.dropna().shape[0] < 2:
        return "OI not supplied by this instrument/feed."
    valid=d[["close","oi"]].dropna()
    if len(valid)<2:
        return "Insufficient valid OI observations."
    price_change=valid.close.iloc[-1]-valid.close.iloc[-2]
    oi_change=valid.oi.iloc[-1]-valid.oi.iloc[-2]
    if price_change>0 and oi_change>0: return "Long buildup (price ↑, OI ↑)"
    if price_change<0 and oi_change>0: return "Short buildup (price ↓, OI ↑)"
    if price_change>0 and oi_change<0: return "Short covering (price ↑, OI ↓)"
    if price_change<0 and oi_change<0: return "Long unwinding (price ↓, OI ↓)"
    return "Mixed / unchanged positioning"
