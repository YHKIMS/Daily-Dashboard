import io
import json
import os
import urllib.request
from datetime import datetime, timezone
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import pandas as pd

MANUAL_FILE = "erp_manual.json"
HIST_FILE = "jpm_spread_history.json"
OUT_JSON = "jpm_spread_latest.json"
CHART_FILE = "jpm_spread_chart.png"

FRED_URLS = {
    "DGS10": "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DGS10",
    "IG_YIELD": "https://fred.stlouisfed.org/graph/fredgraph.csv?id=BAMLC0A0CMEY",
}


def http_get_text(url: str, accept: str = "*/*") -> str:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0.0.0 Safari/537.36",
            "Accept": accept,
        },
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read().decode("utf-8", errors="replace")


def fetch_fred(url: str) -> pd.DataFrame:
    raw = http_get_text(url, "text/csv,*/*;q=0.8")
    df = pd.read_csv(io.StringIO(raw)).iloc[:, :2].copy()
    df.columns = ["date", "value"]
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    df = df.dropna().sort_values("date").drop_duplicates("date").reset_index(drop=True)
    if df.empty:
        raise ValueError("Empty FRED series")
    return df


def fetch_yahoo_series(symbol: str, range_str: str = "max", interval: str = "1d") -> pd.DataFrame:
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?range={range_str}&interval={interval}"
    payload = json.loads(http_get_text(url, "application/json,*/*;q=0.8"))
    res = payload["chart"]["result"][0]
    ts = res["timestamp"]
    closes = res["indicators"]["quote"][0]["close"]
    df = pd.DataFrame({
        "date": pd.to_datetime(ts, unit="s").normalize(),
        "value": closes,
    })
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    df = df.dropna().sort_values("date").drop_duplicates("date").reset_index(drop=True)
    if df.empty:
        raise ValueError(f"Empty {symbol} series")
    return df


def load_history(manual: dict) -> pd.DataFrame:
    rows = []
    if isinstance(manual.get("history"), list):
        rows.extend(manual["history"])
    if os.path.exists(HIST_FILE):
        try:
            with open(HIST_FILE, "r", encoding="utf-8") as f:
                saved = json.load(f)
            if isinstance(saved, list):
                rows.extend(saved)
        except Exception:
            pass
    if not rows:
        return pd.DataFrame(columns=["date", "us_10y_pct", "us_ig_pct", "spread_10y", "spread_ig"])
    df = pd.DataFrame(rows)
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    for col in ["us_10y_pct", "us_ig_pct", "spread_10y", "spread_ig"]:
        if col not in df.columns:
            df[col] = float("nan")
        df[col] = pd.to_numeric(df[col], errors="coerce")
    return df.dropna(subset=["date"]).sort_values("date").drop_duplicates("date", keep="last").reset_index(drop=True)


def main():
    with open(MANUAL_FILE, "r", encoding="utf-8") as f:
        manual = json.load(f)

    ep = float(manual.get("sp500_earnings_yield_pct", 6.0))
    hist_df = load_history(manual)

    dgs10 = None
    src_10y = "history_fallback"
    try:
        dgs10 = fetch_fred(FRED_URLS["DGS10"])
        src_10y = "fred_live"
    except Exception as e:
        print(f"[WARN] FRED DGS10 failed: {e}")
        try:
            dgs10 = fetch_yahoo_series("%5ETNX", range_str="max", interval="1d")
            src_10y = "yahoo_tnx_max"
        except Exception as e2:
            print(f"[WARN] Yahoo ^TNX max failed: {e2}")

    ig = None
    src_ig = "history_fallback"
    try:
        ig = fetch_fred(FRED_URLS["IG_YIELD"])
        src_ig = "fred_live"
    except Exception as e:
        print(f"[WARN] FRED IG_YIELD failed: {e}")

    spx = None
    src_spx = "unavailable"
    try:
        spx = fetch_yahoo_series("%5EGSPC", range_str="max", interval="1mo")
        src_spx = "yahoo_gspc_max"
    except Exception as e:
        print(f"[WARN] Yahoo ^GSPC max failed: {e}")

    base_df = (
        hist_df[["date", "us_10y_pct", "us_ig_pct"]].copy()
        if not hist_df.empty
        else pd.DataFrame(columns=["date", "us_10y_pct", "us_ig_pct"])
    )

    if dgs10 is not None and not dgs10.empty:
        f10 = dgs10.rename(columns={"value": "dgs10_live"})
        if base_df.empty:
            base_df = f10.rename(columns={"dgs10_live": "us_10y_pct"})
            base_df["us_ig_pct"] = float("nan")
        else:
            base_df = pd.merge(base_df, f10, on="date", how="outer").sort_values("date")
            base_df["us_10y_pct"] = base_df["dgs10_live"].combine_first(base_df["us_10y_pct"])
            base_df = base_df.drop(columns=["dgs10_live"])

    if ig is not None and not ig.empty:
        fig_df = ig.rename(columns={"value": "ig_live"})
        if base_df.empty:
            base_df = fig_df.rename(columns={"ig_live": "us_ig_pct"})
            base_df["us_10y_pct"] = float("nan")
        else:
            base_df = pd.merge(base_df, fig_df, on="date", how="outer").sort_values("date")
            base_df["us_ig_pct"] = base_df["ig_live"].combine_first(base_df["us_ig_pct"])
            base_df = base_df.drop(columns=["ig_live"])

    base_df = base_df.dropna(subset=["date"]).sort_values("date").drop_duplicates("date", keep="last").reset_index(drop=True)
    base_df["spread_10y"] = ep - pd.to_numeric(base_df["us_10y_pct"], errors="coerce")
    base_df["spread_ig"] = ep - pd.to_numeric(base_df["us_ig_pct"], errors="coerce")

    s10 = base_df.dropna(subset=["spread_10y"])
    sig = base_df.dropna(subset=["spread_ig"])

    latest_10y = float(s10["us_10y_pct"].iloc[-1]) if not s10.empty else 5.0
    latest_ig = float(sig["us_ig_pct"].iloc[-1]) if not sig.empty else 6.5
    spread_10y = round(ep - latest_10y, 2)
    spread_ig = round(ep - latest_ig, 2)

    mean_10y = round(float(s10["spread_10y"].mean()), 2) if not s10.empty else None
    median_10y = round(float(s10["spread_10y"].median()), 2) if not s10.empty else None
    mean_ig = round(float(sig["spread_ig"].mean()), 2) if not sig.empty else None
    median_ig = round(float(sig["spread_ig"].median()), 2) if not sig.empty else None

    plt.style.use("seaborn-v0_8-darkgrid")
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(11, 7.6), sharex=True, gridspec_kw={"height_ratios": [1.35, 1]})

    if not s10.empty:
        ax1.plot(s10["date"], s10["spread_10y"], label=f"E/P - 10Y ({spread_10y:+.2f} pp)", color="#2563eb", linewidth=1.8)
        ax1.axhline(mean_10y, linestyle="--", linewidth=1.3, color="#0ea5e9", label=f"10Y Mean ({mean_10y:+.2f} pp)")
        ax1.axhline(median_10y, linestyle=":", linewidth=1.6, color="#1e3a8a", label=f"10Y Median ({median_10y:+.2f} pp)")

    if not sig.empty:
        ax1.plot(sig["date"], sig["spread_ig"], label=f"E/P - IG ({spread_ig:+.2f} pp)", color="#d97706", linewidth=1.8)
        ax1.axhline(mean_ig, linestyle="--", linewidth=1.2, color="#f59e0b", label=f"IG Mean ({mean_ig:+.2f} pp)")
        ax1.axhline(median_ig, linestyle=":", linewidth=1.5, color="#92400e", label=f"IG Median ({median_ig:+.2f} pp)")

    ax1.axhline(0, color="#64748b", linestyle="-.", linewidth=1.1, label="Parity (0.00 pp)")
    start_str = base_df["date"].min().strftime("%Y-%m-%d") if not base_df.empty else "N/A"
    end_str = base_df["date"].max().strftime("%Y-%m-%d") if not base_df.empty else "N/A"
    ax1.set_title(f"Spread Trend ({start_str} ~ {end_str}) | E/P {ep:.2f}% - Bonds")
    ax1.set_ylabel("Spread (%p)")
    ax1.legend(loc="best", fontsize=8.5, ncol=2)

    latest_spx = None
    if spx is not None and not spx.empty:
        latest_spx = round(float(spx["value"].iloc[-1]), 2)
        ax2.plot(spx["date"], spx["value"], color="#0f766e", linewidth=1.8, label=f"S&P 500 ({latest_spx:,.2f})")
        ax2.legend(loc="upper left", fontsize=8.5)
    else:
        ax2.text(0.5, 0.5, "S&P 500 Unavailable", ha="center", va="center", transform=ax2.transAxes)
    ax2.set_ylabel("S&P 500")
    ax2.set_xlabel("Date")
    ax2.xaxis.set_major_locator(mdates.AutoDateLocator())
    ax2.xaxis.set_major_formatter(mdates.DateFormatter("%Y-%m-%d"))
    fig.autofmt_xdate()
    fig.tight_layout()
    fig.savefig(CHART_FILE, dpi=150)
    plt.close(fig)

    trimmed = base_df.tail(1500)
    hist_out = [
        {
            "date": pd.Timestamp(r["date"]).strftime("%Y-%m-%d"),
            "us_10y_pct": None if pd.isna(r["us_10y_pct"]) else round(float(r["us_10y_pct"]), 3),
            "us_ig_pct": None if pd.isna(r["us_ig_pct"]) else round(float(r["us_ig_pct"]), 3),
            "spread_10y": None if pd.isna(r["spread_10y"]) else round(float(r["spread_10y"]), 2),
            "spread_ig": None if pd.isna(r["spread_ig"]) else round(float(r["spread_ig"]), 2),
        }
        for _, r in trimmed.iterrows()
    ]
    with open(HIST_FILE, "w", encoding="utf-8") as f:
        json.dump(hist_out, f, ensure_ascii=False, indent=2)

    out = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "range": {"start": start_str, "end": end_str, "points": len(hist_out)},
        "sp500_ep_pct": ep,
        "sp500_level": latest_spx,
        "us_10y_pct": round(latest_10y, 2),
        "us_ig_pct": round(latest_ig, 2),
        "ep_minus_10y_pp": spread_10y,
        "ep_minus_ig_pp": spread_ig,
        "stats_10y": {"mean_pp": mean_10y, "median_pp": median_10y},
        "stats_ig": {"mean_pp": mean_ig, "median_pp": median_ig},
        "sources": {"DGS10": src_10y, "IG_YIELD": src_ig, "SP500": src_spx},
        "chart_file": CHART_FILE,
    }
    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)

    print(f"[JPM Spread] {start_str}~{end_str} | SPX={latest_spx} | src={src_10y}/{src_spx}")


if __name__ == "__main__":
    main()
