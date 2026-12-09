"""Multi-year backtest (2020 -> today) on Binance price history, charged at CoinDCX costs + Indian tax.

All strategy settings are standard textbook values, fixed in advance (NOT tuned to this data),
so a good result can't come from curve-fitting. Each coin+strategy is judged year by year.
"""
import json
import numpy as np
import pandas as pd

FEE = 0.005   # per side
TAX = 0.30    # on each winning trade (no loss set-off in India)
COINS = json.load(open("data_long/spreads.json"))

fng = pd.read_csv("data_long/fng.csv", parse_dates=["date"]).set_index("date").fng


def load(c, tf):
    df = pd.read_csv(f"data_long/{c}.csv", parse_dates=["time"]).set_index("time")
    if tf != "4h":
        df = df.resample(tf).agg(dict(open="first", high="max", low="min", close="last", volume="sum")).dropna()
    c_ = df.close
    for n in (21, 55, 200):
        df[f"ema{n}"] = c_.ewm(span=n, adjust=False).mean()
    df["sma50"] = c_.rolling(50).mean()
    tr = pd.concat([df.high - df.low, (df.high - c_.shift()).abs(), (df.low - c_.shift()).abs()], axis=1).max(axis=1)
    df["atr"] = tr.rolling(14).mean()
    d = c_.diff()
    rs = d.clip(lower=0).ewm(alpha=1 / 14).mean() / (-d.clip(upper=0)).ewm(alpha=1 / 14).mean()
    df["rsi"] = 100 - 100 / (1 + rs)
    df["hi20"] = df.high.rolling(20).max().shift()
    df["lo10"] = df.low.rolling(10).min().shift()
    # Fear & Greed is published daily -> use YESTERDAY's value to avoid peeking
    df["fng"] = fng.shift(1).reindex(df.index.normalize(), method="ffill").values
    return df


# BTC regime: is BTC above its 200-day average? (computed daily, applied from next day)
btc_d = load("BTC", "1D")
btc_bull = (btc_d.close > btc_d.close.rolling(200).mean()).shift(1)

S = {  # name: (timeframe, entry, exit)
    "trend_4h":     ("4h", lambda r: r.ema21 > r.ema55 and r.close > r.ema200,
                           lambda r, e, n, pk: r.ema21 < r.ema55 or r.close < pk - 3 * r.atr),
    "breakout_4h":  ("4h", lambda r: r.close > r.hi20 and r.close > r.ema200,
                           lambda r, e, n, pk: r.close < r.lo10),
    "meanrev_4h":   ("4h", lambda r: r.rsi < 30 and r.close > r.ema200 * 0.95,
                           lambda r, e, n, pk: r.rsi > 55 or r.close < e - 2 * r.atr or n >= 30),
    "sma50_daily":  ("1D", lambda r: r.close > r.sma50,
                           lambda r, e, n, pk: r.close < r.sma50),
    "trend_daily":  ("1D", lambda r: r.ema21 > r.ema55 and r.close > r.ema200,
                           lambda r, e, n, pk: r.ema21 < r.ema55 or r.close < pk - 3 * r.atr),
    "fear_greed":   ("1D", lambda r: r.fng <= 20,
                           lambda r, e, n, pk: r.fng >= 70),
    "trend_daily+btc": ("1D", lambda r: r.ema21 > r.ema55 and r.close > r.ema200 and r.btc_bull,
                              lambda r, e, n, pk: r.ema21 < r.ema55 or r.close < pk - 3 * r.atr or not r.btc_bull),
}


def run(df, entry, exit_, cost, warm=200):
    eq, pos, trades, curve = 1.0, None, [], []
    rows = list(df.itertuples())
    for i in range(warm, len(rows) - 1):
        r, nxt = rows[i], rows[i + 1]
        if pos is None:
            if entry(r):
                pos = dict(px=nxt.open * (1 + cost), n=0, pk=nxt.open)
        else:
            pos["n"] += 1
            pos["pk"] = max(pos["pk"], r.high)
            if exit_(r, pos["px"], pos["n"], pos["pk"]):
                ret = nxt.open * (1 - cost) / pos["px"] - 1
                ret *= (1 - TAX) if ret > 0 else 1
                eq *= 1 + ret
                trades.append(ret)
                pos = None
        curve.append(eq * (r.close * (1 - cost) / pos["px"]) if pos else eq)
    return pd.Series(curve, index=[r.Index for r in rows[warm:len(rows) - 1]]), np.array(trades)


def summarize(curve, trades):
    yearly = curve.groupby(curve.index.year).agg(lambda s: s.iloc[-1] / s.iloc[0] - 1) * 100
    dd = (curve / curve.cummax() - 1).min() * 100
    return (curve.iloc[-1] - 1) * 100, dd, yearly, len(trades), ((trades > 0).mean() * 100 if len(trades) else 0)


out, yearly_tbl = [], {}
for coin, spread in COINS.items():
    cost = FEE + spread / 200
    frames = {"4h": load(coin, "4h"), "1D": load(coin, "1D")}
    for f in frames.values():
        f["btc_bull"] = btc_bull.reindex(f.index.normalize(), method="ffill").fillna(False).values
    # buy & hold benchmark, from the same start date as the daily strategies
    d = frames["1D"].iloc[200:]
    g = d.close.iloc[-1] / d.open.iloc[0] * (1 - cost) / (1 + cost) - 1
    hold_curve = d.close / d.open.iloc[0]
    out.append(dict(coin=coin, strat="buy&hold", total=(g * (1 - TAX) if g > 0 else g) * 100,
                    maxdd=(hold_curve / hold_curve.cummax() - 1).min() * 100, trades=1, win=np.nan, yrs_up=np.nan))
    for name, (tf, en, ex) in S.items():
        tot, dd, yr, n, win = summarize(*run(frames[tf], en, ex, cost))
        yearly_tbl[(coin, name)] = yr.round(0)
        out.append(dict(coin=coin, strat=name, total=tot, maxdd=dd, trades=n, win=win,
                        yrs_up=f"{(yr > 0).sum()}/{len(yr)}"))

res = pd.DataFrame(out)
pd.set_option("display.width", 220)
pd.set_option("display.max_rows", 500)
res.to_csv("results_long.csv", index=False)

print("=== Average across all coins, per strategy ===")
agg = res.groupby("strat").agg(avg_total=("total", "mean"), median_total=("total", "median"),
                               coins_profitable=("total", lambda s: f"{(s > 0).sum()}/{len(s)}"),
                               avg_maxdd=("maxdd", "mean"), avg_trades=("trades", "mean"))
print(agg.sort_values("median_total", ascending=False).round(1).to_string())

print("\n=== Best 20 coin+strategy (total % after costs+tax) ===")
print(res[res.strat != "buy&hold"].sort_values("total", ascending=False).head(20).round(1).to_string(index=False))

print("\n=== Year-by-year % for each strategy, averaged over coins ===")
yt = pd.DataFrame(yearly_tbl).T
yt.index.names = ["coin", "strat"]
print(yt.groupby("strat").mean().round(0).to_string())
