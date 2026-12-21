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


def fetch_tnx_yahoo_1y() -> pd.DataFrame:
    url = "https://query1.finance.yahoo.com/v8/finance/chart/%5ETNX?range=1y&interval=1d"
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
        raise ValueError("Empty ^TNX series")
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
        dgs10 = fetch_fred(FRED_URLS["DGS10"]).tail(260)
        src_10y = "fred_live"
    except Exception as e:
        print(f"[WARN] FRED DGS10 failed: {e}")
        try:
            dgs10 = fetch_tnx_yahoo_1y()
            src_10y = "yahoo_tnx_1y"
        except Exception as e2:
            print(f"[WARN] Yahoo ^TNX failed: {e2}")

    ig = None
    src_ig = "history_fallback"
    try:
        ig = fetch_fred(FRED_URLS["IG_YIELD"]).tail(260)
        src_ig = "fred_live"
    except Exception as e:
        print(f"[WARN] FRED IG_YIELD failed: {e}")

    # 시계열 병합
    base_df = hist_df[["date", "us_10y_pct", "us_ig_pct"]].copy() if not hist_df.empty else pd.DataFrame(columns=["date", "us_10y_pct", "us_ig_pct"])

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

    plot_df = base_df.tail(260).copy()

    latest_10y = float(plot_df["us_10y_pct"].dropna().iloc[-1]) if plot_df["us_10y_pct"].notna().any() else 5.0
    latest_ig = float(plot_df["us_ig_pct"].dropna().iloc[-1]) if plot_df["us_ig_pct"].notna().any() else 6.5
    spread_10y = round(ep - latest_10y, 2)
    spread_ig = round(ep - latest_ig, 2)

    plt.style.use("seaborn-v0_8-darkgrid")
    fig, ax = plt.subplots(figsize=(10, 4.5))

    s10 = plot_df.dropna(subset=["spread_10y"])
    sig = plot_df.dropna(subset=["spread_ig"])

    if not s10.empty:
        ax.plot(s10["date"], s10["spread_10y"], label=f"E/P - 10Y ({spread_10y:+.2f} pp)", color="#2563eb", linewidth=2.0)
    if not sig.empty:
        ax.plot(sig["date"], sig["spread_ig"], label=f"E/P - IG ({spread_ig:+.2f} pp)", color="#d97706", linewidth=2.0)

    ax.axhline(0, color="#64748b", linestyle="--", linewidth=1.2, label="Parity (0.00 pp)")
    ax.set_title(f"Spread Trend (E/P {ep:.2f}% - Bonds) | 10Y: {spread_10y:+.2f}pp, IG: {spread_ig:+.2f}pp")
    ax.set_xlabel("Date")
    ax.set_ylabel("Spread (%p)")
    ax.xaxis.set_major_locator(mdates.AutoDateLocator())
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y-%m-%d"))
    fig.autofmt_xdate()
    ax.legend(loc="best")
    fig.tight_layout()
    fig.savefig(CHART_FILE, dpi=150)
    plt.close(fig)

    # 누적 이력 저장 (최근 400일치 유지)
    hist_out = []
    for _, r in base_df.tail(400).iterrows():
        hist_out.append({
            "date": pd.Timestamp(r["date"]).strftime("%Y-%m-%d"),
            "us_10y_pct": None if pd.isna(r["us_10y_pct"]) else round(float(r["us_10y_pct"]), 3),
            "us_ig_pct": None if pd.isna(r["us_ig_pct"]) else round(float(r["us_ig_pct"]), 3),
            "spread_10y": None if pd.isna(r["spread_10y"]) else round(float(r["spread_10y"]), 2),
            "spread_ig": None if pd.isna(r["spread_ig"]) else round(float(r["spread_ig"]), 2),
        })
    with open(HIST_FILE, "w", encoding="utf-8") as f:
        json.dump(hist_out, f, ensure_ascii=False, indent=2)

    out = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "sp500_ep_pct": ep,
        "us_10y_pct": round(latest_10y, 2),
        "us_ig_pct": round(latest_ig, 2),
        "ep_minus_10y_pp": spread_10y,
        "ep_minus_ig_pp": spread_ig,
        "sources": {"DGS10": src_10y, "IG_YIELD": src_ig},
        "points": len(hist_out),
        "chart_file": CHART_FILE,
    }
    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)

    print(f"[JPM Spread] points={len(hist_out)} | 10Y={src_10y} | IG={src_ig}")


if __name__ == "__main__":
    main()
