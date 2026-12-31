"""Indicator, positioning and confluence-zone calculations."""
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
    rs = avg_gain / avg_loss
    d["rsi"] = 100 - 100 / (1 + rs)
    tr = pd.concat([h-l, (h-c.shift()).abs(), (l-c.shift()).abs()], axis=1).max(axis=1)
    d["atr"] = tr.ewm(alpha=1/14, adjust=False).mean()
    d["vwap"] = ((h+l+c)/3 * v).cumsum() / v.replace(0, np.nan).cumsum()
    fast = c.ewm(span=12, adjust=False).mean()
    slow = c.ewm(span=26, adjust=False).mean()
    d["macd"] = fast - slow
    d["macd_signal"] = d.macd.ewm(span=9, adjust=False).mean()
    d["vol_sma20"] = v.rolling(20, min_periods=3).mean()
    return d

def _pivot_candidates(d: pd.DataFrame):
    p = []
    # Local turning points; use confirmed bars only (2 bars on either side).
    for i in range(2, len(d)-2):
        hi, lo = d.high.iloc[i], d.low.iloc[i]
        if hi >= d.high.iloc[i-2:i+3].max():
            p.append((float(hi), "Swing high"))
        if lo <= d.low.iloc[i-2:i+3].min():
            p.append((float(lo), "Swing low"))
    # Classical pivots from the most recent completed daily-like session in the loaded sample.
    last = d.iloc[-1]
    pp = (float(last.high) + float(last.low) + float(last.close))/3
    rng = float(last.high) - float(last.low)
    p += [(pp, "Pivot"), (2*pp-float(last.low), "R1"), (2*pp-float(last.high), "S1"),
          (pp+rng, "R2"), (pp-rng, "S2")]
    # VWAP is a dynamic reference, not a guaranteed support/resistance.
    last = d.iloc[-1]
    if pd.notna(last.get("vwap")):
        p.append((float(last.vwap), "VWAP"))
    return p

def confluence_zones(d: pd.DataFrame, max_zones: int = 8):
    if len(d) < 10:
        return pd.DataFrame(columns=["zone_low","zone_high","mid","score","sources","side"])
    d = enrich(d)
    px = float(d.close.iloc[-1])
    atr = float(d.atr.iloc[-1]) if pd.notna(d.atr.iloc[-1]) else px * .005
    tol = max(atr * .22, px * .0005)
    candidates = _pivot_candidates(d)
    # Volume-at-price proxy from OHLC typical price bins (not exchange tick-by-tick volume profile).
    typical = (d.high+d.low+d.close)/3
    bins = max(12, min(60, int(np.sqrt(len(d))*2)))
    hist, edges = np.histogram(typical, bins=bins, weights=d.volume.fillna(0))
    for j in np.argsort(hist)[-min(5, len(hist)):]:
        candidates.append(((edges[j]+edges[j+1])/2, "Volume node"))
    candidates = sorted(candidates, key=lambda x:x[0])
    clusters = []
    for price, source in candidates:
        if not np.isfinite(price):
            continue
        if clusters and abs(price - np.mean([x[0] for x in clusters[-1]["items"]])) <= tol:
            clusters[-1]["items"].append((price, source))
        else:
            clusters.append({"items":[(price, source)]})
    rows = []
    for cl in clusters:
        vals = [x[0] for x in cl["items"]]
        sources = sorted(set(x[1] for x in cl["items"]))
        mid = float(np.mean(vals))
        if abs(mid-px) > max(atr*12, px*.12):
            continue
        # Score is a transparent heuristic, not a probability of a bounce.
        score = min(100, 22 + 13*len(sources) + 3*min(len(vals),5))
        side = "Support" if mid < px else "Resistance"
        rows.append({"zone_low":min(vals)-tol/2, "zone_high":max(vals)+tol/2,
                     "mid":mid, "score":score, "sources":", ".join(sources), "side":side,
                     "distance_atr":abs(mid-px)/max(atr, 1e-9)})
    out = pd.DataFrame(rows)
    if out.empty:
        return out
    out = out.sort_values(["score","distance_atr"], ascending=[False,True]).head(max_zones)
    return out.sort_values("mid").reset_index(drop=True)

def futures_positioning(d: pd.DataFrame) -> str:
    if "oi" not in d or d.oi.dropna().shape[0] < 2:
        return "OI not supplied by this instrument/feed."
    price_change = d.close.iloc[-1] - d.close.iloc[-2]
    oi_change = d.oi.iloc[-1] - d.oi.iloc[-2]
    if price_change > 0 and oi_change > 0: return "Long buildup (price ↑, OI ↑)"
    if price_change < 0 and oi_change > 0: return "Short buildup (price ↓, OI ↑)"
    if price_change > 0 and oi_change < 0: return "Short covering (price ↑, OI ↓)"
    if price_change < 0 and oi_change < 0: return "Long unwinding (price ↓, OI ↓)"
    return "Mixed / unchanged positioning"
