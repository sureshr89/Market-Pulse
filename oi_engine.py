"""OI calculations for a complete NIFTY option chain."""
from __future__ import annotations

import math
import pandas as pd


def _num(obj: dict | None, *keys: str, default: float = 0.0) -> float:
    if not isinstance(obj, dict):
        return default
    for key in keys:
        value = obj.get(key)
        if value is not None:
            try:
                number = float(value)
                if math.isfinite(number):
                    return number
            except (TypeError, ValueError):
                pass
    return default


def normalize_chain(data: dict) -> pd.DataFrame:
    rows = []
    oc = data.get("oc", {})
    for strike_text, pair in oc.items():
        try:
            strike = float(strike_text)
        except (TypeError, ValueError):
            continue
        ce = pair.get("ce") if isinstance(pair, dict) else None
        pe = pair.get("pe") if isinstance(pair, dict) else None
        ce = ce if isinstance(ce, dict) else {}
        pe = pe if isinstance(pe, dict) else {}
        rows.append({
            "strike": strike,
            "ce_ltp": _num(ce, "last_price"),
            "ce_oi": _num(ce, "oi"),
            "ce_prev_oi": _num(ce, "previous_oi"),
            "ce_volume": _num(ce, "volume"),
            "ce_iv": _num(ce, "implied_volatility", "iv"),
            "ce_bid": _num(ce, "top_bid_price"),
            "ce_ask": _num(ce, "top_ask_price"),
            "ce_delta": _num((ce.get("greeks") or {}), "delta", default=float("nan")),
            "pe_ltp": _num(pe, "last_price"),
            "pe_oi": _num(pe, "oi"),
            "pe_prev_oi": _num(pe, "previous_oi"),
            "pe_volume": _num(pe, "volume"),
            "pe_iv": _num(pe, "implied_volatility", "iv"),
            "pe_bid": _num(pe, "top_bid_price"),
            "pe_ask": _num(pe, "top_ask_price"),
            "pe_delta": _num((pe.get("greeks") or {}), "delta", default=float("nan")),
        })
    if not rows:
        raise ValueError("The selected expiry returned no option strikes.")
    df = pd.DataFrame(rows).sort_values("strike").reset_index(drop=True)
    for side in ("ce", "pe"):
        df[f"{side}_day_oi_change"] = df[f"{side}_oi"] - df[f"{side}_prev_oi"]
    return df


def add_observed_changes(df: pd.DataFrame, previous: pd.DataFrame | None) -> pd.DataFrame:
    out = df.copy()
    for side in ("ce", "pe"):
        col = f"{side}_oi"
        name = f"{side}_observed_oi_change"
        if previous is None or previous.empty or "strike" not in previous:
            out[name] = float("nan")
            continue
        old = previous.set_index("strike")[col] if col in previous else pd.Series(dtype=float)
        out[name] = out.apply(
            lambda row: float(row[col]) - float(old.get(row["strike"], float("nan")))
            if pd.notna(old.get(row["strike"], float("nan"))) else float("nan"),
            axis=1,
        )
    return out


def analyse_oi(df: pd.DataFrame, spot: float) -> dict:
    ce_total = float(df.ce_oi.sum())
    pe_total = float(df.pe_oi.sum())
    pcr = pe_total / ce_total if ce_total else float("nan")
    ce_day = float(df.ce_day_oi_change.sum())
    pe_day = float(df.pe_day_oi_change.sum())
    ce_intraday = float(df.ce_observed_oi_change.sum(min_count=1))
    pe_intraday = float(df.pe_observed_oi_change.sum(min_count=1))

    pe_support = df.loc[df.pe_oi.idxmax()] if len(df) else None
    ce_resistance = df.loc[df.ce_oi.idxmax()] if len(df) else None
    pe_build = df.loc[df.pe_day_oi_change.idxmax()] if len(df) else None
    ce_build = df.loc[df.ce_day_oi_change.idxmax()] if len(df) else None

    # Compare OI concentration on either side of spot. These are positioning clues,
    # not a standalone directional trading signal.
    ce_above = float(df.loc[df.strike >= spot, "ce_oi"].sum())
    pe_below = float(df.loc[df.strike <= spot, "pe_oi"].sum())
    score = 0
    reasons = []
    if pcr >= 1.15:
        score += 1
        reasons.append("Aggregate PCR is above 1.15")
    elif pcr <= 0.85:
        score -= 1
        reasons.append("Aggregate PCR is below 0.85")
    if pe_day > 0 and pe_day > abs(ce_day):
        score += 1
        reasons.append("Previous-day put OI addition exceeds call OI addition")
    elif ce_day > 0 and ce_day > abs(pe_day):
        score -= 1
        reasons.append("Previous-day call OI addition exceeds put OI addition")
    if pe_below > ce_above * 1.15:
        score += 1
        reasons.append("Put OI below spot outweighs call OI above spot")
    elif ce_above > pe_below * 1.15:
        score -= 1
        reasons.append("Call OI above spot outweighs put OI below spot")

    if score >= 2:
        direction = "Bullish"
    elif score <= -2:
        direction = "Bearish"
    else:
        direction = "Neutral / mixed"

    return {
        "ce_total_oi": ce_total, "pe_total_oi": pe_total, "pcr": pcr,
        "ce_day_change": ce_day, "pe_day_change": pe_day,
        "ce_intraday_change": ce_intraday, "pe_intraday_change": pe_intraday,
        "direction": direction, "score": score, "reasons": reasons,
        "support_oi": float(pe_support.strike) if pe_support is not None else None,
        "resistance_oi": float(ce_resistance.strike) if ce_resistance is not None else None,
        "support_build": float(pe_build.strike) if pe_build is not None else None,
        "resistance_build": float(ce_build.strike) if ce_build is not None else None,
        "max_pain": calculate_max_pain(df),
    }


def calculate_max_pain(df: pd.DataFrame) -> float | None:
    strikes = df.strike.tolist()
    if not strikes:
        return None
    ce_oi = df.ce_oi.tolist()
    pe_oi = df.pe_oi.tolist()
    payouts = []
    for settlement in strikes:
        call_payout = sum(max(settlement - strike, 0) * oi for strike, oi in zip(strikes, ce_oi))
        put_payout = sum(max(strike - settlement, 0) * oi for strike, oi in zip(strikes, pe_oi))
        payouts.append(call_payout + put_payout)
    return float(strikes[int(min(range(len(payouts)), key=payouts.__getitem__))])


def build_levels(df: pd.DataFrame, spot: float, width: int = 3) -> list[dict]:
    """Show nearby high-OI clusters around spot; labels are positioning levels."""
    near = df.assign(distance=(df.strike - spot).abs()).nsmallest(max(width * 6, 18), "distance")
    levels = []
    for _, row in near.iterrows():
        if row.strike <= spot:
            levels.append({"type": "Support candidate", "strike": row.strike, "oi": row.pe_oi, "change": row.pe_day_oi_change, "side": "PE"})
        if row.strike >= spot:
            levels.append({"type": "Resistance candidate", "strike": row.strike, "oi": row.ce_oi, "change": row.ce_day_oi_change, "side": "CE"})
    levels = sorted(levels, key=lambda x: (abs(x["strike"] - spot), -x["oi"]))
    chosen = []
    used = set()
    for item in levels:
        key = (item["type"], item["strike"])
        if key not in used:
            chosen.append(item)
            used.add(key)
    return chosen[:width * 2]



def detailed_oi_tables(df: pd.DataFrame, spot: float) -> dict:
    """Return strike-wise OI tables and positioning/buildup summaries."""
    out = df.copy()
    out["ce_oi_change_pct"] = out.apply(
        lambda r: (r.ce_day_oi_change / r.ce_prev_oi * 100) if r.ce_prev_oi else float("nan"), axis=1
    )
    out["pe_oi_change_pct"] = out.apply(
        lambda r: (r.pe_day_oi_change / r.pe_prev_oi * 100) if r.pe_prev_oi else float("nan"), axis=1
    )
    calls = out[out.strike >= spot].nlargest(8, "ce_oi")
    puts = out[out.strike <= spot].nlargest(8, "pe_oi")
    call_add = out[out.ce_day_oi_change > 0].nlargest(8, "ce_day_oi_change")
    put_add = out[out.pe_day_oi_change > 0].nlargest(8, "pe_day_oi_change")
    call_unwind = out[out.ce_day_oi_change < 0].nsmallest(8, "ce_day_oi_change")
    put_unwind = out[out.pe_day_oi_change < 0].nsmallest(8, "pe_day_oi_change")
    return {
        "chain": out, "call_concentration": calls, "put_concentration": puts,
        "call_additions": call_add, "put_additions": put_add,
        "call_unwinding": call_unwind, "put_unwinding": put_unwind,
    }
