"""Download hourly candles for the most-traded CoinDCX INR coins (public API, no key needed)."""
import json, os, time, requests
import pandas as pd

URL = "https://public.coindcx.com/market_data/candles"
STABLE = {"USDT", "USDC", "DAI", "FDUSD", "TUSD"}
N_COINS = 25
PAGES = 6  # 6 x 1000 hourly candles ~ 250 days

os.makedirs("data", exist_ok=True)

ticker = requests.get("https://api.coindcx.com/exchange/ticker", timeout=20).json()
markets = {m["coindcx_name"]: m for m in requests.get(
    "https://api.coindcx.com/exchange/v1/markets_details", timeout=20).json()}

rows = []
for t in ticker:
    m = markets.get(t["market"])
    if not m or m["base_currency_short_name"] != "INR" or m["status"] != "active":
        continue
    if m["target_currency_short_name"] in STABLE:
        continue
    bid, ask = float(t.get("bid") or 0), float(t.get("ask") or 0)
    spread = (ask - bid) / ask if ask > 0 and bid > 0 else 1.0
    rows.append(dict(symbol=t["market"], pair=m["pair"], volume_inr=float(t.get("volume") or 0),
                     spread_pct=spread * 100, min_notional=m["min_notional"]))

universe = sorted(rows, key=lambda r: -r["volume_inr"])[:N_COINS]
json.dump(universe, open("data/universe.json", "w"), indent=1)

for u in universe:
    candles, end = [], None
    for _ in range(PAGES):
        p = {"pair": u["pair"], "interval": "1h", "limit": 1000}
        if end:
            p.update(endTime=end - 1, startTime=end - 1000 * 3600 * 1000)
        r = requests.get(URL, params=p, timeout=20).json()
        if not isinstance(r, list) or not r:
            break
        candles += r
        end = min(c["time"] for c in r)
        time.sleep(0.25)
    df = pd.DataFrame(candles).drop_duplicates("time").sort_values("time")
    df["time"] = pd.to_datetime(df["time"], unit="ms")
    df.to_csv(f"data/{u['symbol']}.csv", index=False)
    print(f"{u['symbol']:<12} {len(df):>5} candles  from {df.time.iloc[0]:%Y-%m-%d}  spread {u['spread_pct']:.2f}%")
