import io, json, urllib.request
from datetime import datetime, timezone
import matplotlib.pyplot as plt
import pandas as pd

ASSETS = {
    "QQQ": "QQQ Growth", "IWM": "IWM Small", "EEM": "EEM EM",
    "IEF": "IEF 7-10Y", "EDV": "EDV LongBond", "HYG": "HYG HY",
    "GLD": "GLD Gold", "PDBC": "PDBC Commodity", "UUP": "UUP Dollar",
}
CHART_FILE = "asset_rs_chart.png"
OUT_JSON = "asset_rs_latest.json"

def fetch(symbol):
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?range=2y&interval=1d"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
    payload = json.loads(urllib.request.urlopen(req, timeout=30).read())
    res = payload["chart"]["result"][0]
    df = pd.DataFrame({"date": pd.to_datetime(res["timestamp"], unit="s"),
                       "value": res["indicators"]["quote"][0]["close"]})
    df["date"] = df["date"].dt.normalize()
    return df.dropna().drop_duplicates("date").set_index("date")["value"]

def main():
    spy = fetch("SPY")
    year = spy.index[-1].year
    spy_ytd = spy[spy.index >= f"{year}-01-01"]
    fig, ax = plt.subplots(figsize=(12, 5.5))
    latest = {}
    for sym, label in ASSETS.items():
        try:
            s = fetch(sym)
            df = pd.concat([s.rename("a"), spy.rename("spy")], axis=1).dropna()
            df = df[df.index >= f"{year}-01-01"]
            if df.empty:
                continue
            rs = (df["a"] / df["spy"])
            rs = rs / rs.iloc[0] * 100
            ax.plot(rs.index, rs.values, label=label, linewidth=1.6)
            latest[sym] = round(float(rs.iloc[-1]) - 100, 2)
        except Exception as e:
            print(f"[WARN] {sym} failed: {e}")
    ax.axhline(100, color="gray", linewidth=0.8, linestyle="--")
    ax.set_title(f"Asset class relative strength vs SPY ({year} YTD, start=100)")
    ax.set_ylabel("RS vs SPY")
    ax.grid(alpha=0.3)
    ax.legend(ncol=3, fontsize=9, loc="upper left")
    fig.tight_layout()
    fig.savefig(CHART_FILE, dpi=130)
    out = {"updated_at": datetime.now(timezone.utc).isoformat(),
           "range": {"end": str(spy_ytd.index[-1].date())},
           "rs_vs_spy_ytd_pct": latest, "chart_file": CHART_FILE}
    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(f"[Asset RS] {out['range']['end']} {latest}")

if __name__ == "__main__":
    main()
