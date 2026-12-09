"""Backtest simple strategies on every downloaded coin, with CoinDCX costs and Indian crypto tax.

Rules to avoid fooling ourselves:
  * Signals use only finished candles; trades fill at the NEXT candle's open.
  * Costs per side = trading fee + half the live bid/ask spread.
  * Tax: 30% of each winning trade's profit (losses can't be set off in India).
  * Data is split: first 70% = "train", last 30% = "test" (unseen). A strategy only
    counts if it makes money in BOTH halves.
"""
import json
import numpy as np
import pandas as pd

FEE = 0.005        # 0.5% per side (CoinDCX INR spot, conservative) - adjust if your tier is lower
TAX = 0.30
TF = "4h"          # candles are resampled from 1h
SPLIT = 0.7


def load(sym):
    df = pd.read_csv(f"data/{sym}.csv", parse_dates=["time"]).set_index("time")
    return df.resample(TF).agg(dict(open="first", high="max", low="min", close="last", volume="sum")).dropna()


def indicators(df):
    c = df.close
    df["ema21"], df["ema55"], df["ema200"] = (c.ewm(span=n, adjust=False).mean() for n in (21, 55, 200))
    tr = pd.concat([df.high - df.low, (df.high - c.shift()).abs(), (df.low - c.shift()).abs()], axis=1).max(axis=1)
    df["atr"] = tr.rolling(14).mean()
    d = c.diff()
    rs = d.clip(lower=0).ewm(alpha=1 / 14).mean() / (-d.clip(upper=0)).ewm(alpha=1 / 14).mean()
    df["rsi"] = 100 - 100 / (1 + rs)
    df["hi20"] = df.high.rolling(20).max().shift()
    df["lo10"] = df.low.rolling(10).min().shift()
    return df


# Each strategy: (entry(row), exit(row, entry_price, bars_held, peak)) -> bool
def trend_entry(r):  return r.ema21 > r.ema55 and r.close > r.ema200
def trend_exit(r, e, n, pk): return r.ema21 < r.ema55 or r.close < pk - 3 * r.atr

def brk_entry(r):  return r.close > r.hi20 and r.close > r.ema200
def brk_exit(r, e, n, pk): return r.close < r.lo10

def mr_entry(r):  return r.rsi < 30 and r.close > r.ema200 * 0.95
def mr_exit(r, e, n, pk): return r.rsi > 55 or r.close < e - 2 * r.atr or n >= 30

STRATS = {"trend": (trend_entry, trend_exit), "breakout": (brk_entry, brk_exit), "meanrev": (mr_entry, mr_exit)}


def run(df, entry, exit_, cost):
    equity, pos, trades, curve = 1.0, None, [], []
    rows = list(df.itertuples())
    for i in range(200, len(rows) - 1):
        r, nxt = rows[i], rows[i + 1]
        if pos is None:
            if entry(r):
                pos = dict(px=nxt.open * (1 + cost), n=0, pk=nxt.open)
        else:
            pos["n"] += 1
            pos["pk"] = max(pos["pk"], r.high)
            if exit_(r, pos["px"], pos["n"], pos["pk"]):
                out = nxt.open * (1 - cost)
                ret = out / pos["px"] - 1
                if ret > 0:
                    ret *= (1 - TAX)
                equity *= 1 + ret
                trades.append(ret)
                pos = None
        mark = equity * (r.close * (1 - cost) / pos["px"]) if pos else equity
        curve.append(mark)
    curve = np.array(curve) if curve else np.array([1.0])
    dd = (curve / np.maximum.accumulate(curve) - 1).min()
    t = np.array(trades)
    return dict(ret=(equity - 1) * 100, trades=len(t), win=(t > 0).mean() * 100 if len(t) else 0, maxdd=dd * 100)


universe = json.load(open("data/universe.json"))
results = []
for u in universe:
    df = indicators(load(u["symbol"]))
    cost = FEE + u["spread_pct"] / 200
    cut = int(len(df) * SPLIT)
    # test half keeps 200 bars of warm-up history for indicators
    halves = {"train": df.iloc[:cut], "test": df.iloc[cut - 200:]}
    hold = (df.close.iloc[-1] / df.close.iloc[200] - 1) * 100
    for name, (en, ex) in STRATS.items():
        a, b = run(halves["train"], en, ex, cost), run(halves["test"], en, ex, cost)
        results.append(dict(coin=u["symbol"].replace("INR", ""), strat=name, spread=u["spread_pct"],
                            train=a["ret"], test=b["ret"], trades=a["trades"] + b["trades"],
                            win=b["win"], test_dd=b["maxdd"], hold=hold))

res = pd.DataFrame(results)
res["both_ok"] = (res.train > 0) & (res.test > 0)
pd.set_option("display.width", 200)
print(f"Timeframe {TF}, fee {FEE*100:.1f}%/side + half spread, 30% tax on wins\n")
print(res.sort_values("test", ascending=False).round(1).to_string(index=False))
res.to_csv("results.csv", index=False)
print("\nProfitable in BOTH train and test:")
print(res[res.both_ok].sort_values("test", ascending=False).round(1).to_string(index=False))
