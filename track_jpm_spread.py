import io
import json
import os
import urllib.request
from datetime import datetime, timezone
import matplotlib.pyplot as plt
import pandas as pd

MANUAL_FILE = "erp_manual.json"
OUT_JSON = "jpm_spread_latest.json"
CHART_FILE = "jpm_spread_chart.png"

FRED_URLS = {
    "DGS10": "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DGS10",
    "IG_YIELD": "https://fred.stlouisfed.org/graph/fredgraph.csv?id=BAMLC0A0CMEY",
}

def load_prev_json() -> dict:
    if not os.path.exists(OUT_JSON):
        return {}
    try:
        with open(OUT_JSON, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}

def fetch_fred(url: str) -> pd.DataFrame:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0.0.0 Safari/537.36",
            "Accept": "text/csv,*/*;q=0.8",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
    df = pd.read_csv(io.StringIO(raw)).iloc[:, :2].copy()
    df.columns = ["date", "value"]
    df["date"] = pd.to_datetime(df["date"])
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    return df.dropna().sort_values("date").reset_index(drop=True)

def main():
    with open(MANUAL_FILE, "r", encoding="utf-8") as f:
        manual = json.load(f)
    ep = float(manual["sp500_earnings_yield_pct"])
    prev = load_prev_json()

    try:
        dgs10 = fetch_fred(FRED_URLS["DGS10"]).tail(250)
        latest_10y = float(dgs10.iloc[-1]["value"])
        src_10y = "fred_live"
    except Exception as e:
        print(f"[WARN] DGS10 failed: {e}")
        dgs10 = None
        latest_10y = float(prev.get("us_10y_pct", 5.0))
        src_10y = "fallback_prev"

    try:
        ig = fetch_fred(FRED_URLS["IG_YIELD"]).tail(250)
        latest_ig = float(ig.iloc[-1]["value"])
        src_ig = "fred_live"
    except Exception as e:
        print(f"[WARN] IG_YIELD failed: {e}")
        ig = None
        latest_ig = float(prev.get("us_ig_pct", 6.5))
        src_ig = "fallback_prev"

    spread_10y = round(ep - latest_10y, 2)
    spread_ig = round(ep - latest_ig, 2)

    plt.style.use("seaborn-v0_8-darkgrid")
    fig, ax = plt.subplots(figsize=(10, 4.5))
    if dgs10 is not None and not dgs10.empty:
        ax.plot(dgs10["date"], dgs10["value"], label=f"US 10Y ({latest_10y:.2f}%)", color="#2563eb")
    if ig is not None and not ig.empty:
        ax.plot(ig["date"], ig["value"], label=f"US IG Yield ({latest_ig:.2f}%)", color="#d97706")
    ax.axhline(ep, linestyle="--", color="#16a34a", linewidth=2, label=f"S&P 500 E/P ({ep:.2f}%)")
    ax.set_title(f"S&P 500 E/P vs Bonds | E/P-10Y: {spread_10y}pp, E/P-IG: {spread_ig}pp")
    ax.set_ylabel("Yield (%)")
    ax.legend(loc="best")
    fig.tight_layout()
    fig.savefig(CHART_FILE, dpi=150)
    plt.close(fig)

    out = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "sp500_ep_pct": ep,
        "us_10y_pct": round(latest_10y, 2),
        "us_ig_pct": round(latest_ig, 2),
        "ep_minus_10y_pp": spread_10y,
        "ep_minus_ig_pp": spread_ig,
        "sources": {"DGS10": src_10y, "IG_YIELD": src_ig},
        "chart_file": CHART_FILE,
    }
    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(f"[JPM Spread] E/P-10Y={spread_10y}pp | E/P-IG={spread_ig}pp")

if __name__ == "__main__":
    main()
