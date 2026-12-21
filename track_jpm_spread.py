import io
import json
import os
import urllib.request
from datetime import datetime, timezone
import matplotlib.dates as mdates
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
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    df = df.dropna().sort_values("date").drop_duplicates("date").reset_index(drop=True)
    if df.empty:
        raise ValueError("Empty FRED series")
    return df


def build_spread_df(ep: float, dgs10: pd.DataFrame | None, ig: pd.DataFrame | None) -> pd.DataFrame:
    frames = []
    if dgs10 is not None and not dgs10.empty:
        f10 = dgs10.rename(columns={"value": "dgs10"}).tail(260)
        frames.append(f10)
    if ig is not None and not ig.empty:
        fig_df = ig.rename(columns={"value": "ig_yield"}).tail(260)
        frames.append(fig_df)

    if len(frames) == 2:
        merged = pd.merge_asof(
            frames[0].sort_values("date"),
            frames[1].sort_values("date"),
            on="date",
            direction="nearest",
            tolerance=pd.Timedelta("5D"),
        ).dropna()
        merged["spread_10y"] = ep - merged["dgs10"]
        merged["spread_ig"] = ep - merged["ig_yield"]
        return merged

    if len(frames) == 1:
        one = frames[0].copy()
        if "dgs10" in one:
            one["spread_10y"] = ep - one["dgs10"]
            one["spread_ig"] = float("nan")
        else:
            one["spread_ig"] = ep - one["ig_yield"]
            one["spread_10y"] = float("nan")
        return one

    return pd.DataFrame(columns=["date", "spread_10y", "spread_ig"])


def main():
    with open(MANUAL_FILE, "r", encoding="utf-8") as f:
        manual = json.load(f)

    ep = float(manual.get("sp500_earnings_yield_pct", 6.0))
    prev = load_prev_json()

    dgs10 = None
    src_10y = "fallback_prev"
    try:
        dgs10 = fetch_fred(FRED_URLS["DGS10"])
        src_10y = "fred_live"
    except Exception as e:
        print(f"[WARN] DGS10 failed: {e}")

    ig = None
    src_ig = "fallback_prev"
    try:
        ig = fetch_fred(FRED_URLS["IG_YIELD"])
        src_ig = "fred_live"
    except Exception as e:
        print(f"[WARN] IG_YIELD failed: {e}")

    spread_df = build_spread_df(ep, dgs10, ig)

    # FRED가 둘 다 실패했을 때 manual history 또는 직전 JSON으로 시계열 복구
    history_rows = prev.get("series", [])
    if spread_df.empty and isinstance(manual.get("history"), list) and manual["history"]:
        hist_df = pd.DataFrame(manual["history"])
        hist_df["date"] = pd.to_datetime(hist_df["date"])
        hist_df["spread_10y"] = ep - pd.to_numeric(hist_df.get("us_10y_pct"), errors="coerce")
        hist_df["spread_ig"] = ep - pd.to_numeric(hist_df.get("us_ig_pct"), errors="coerce")
        spread_df = hist_df.sort_values("date").reset_index(drop=True)
    elif spread_df.empty and history_rows:
        hist_df = pd.DataFrame(history_rows)
        hist_df["date"] = pd.to_datetime(hist_df["date"])
        spread_df = hist_df.sort_values("date").reset_index(drop=True)

    latest_10y = float(dgs10.iloc[-1]["value"]) if dgs10 is not None else float(prev.get("us_10y_pct", 5.0))
    latest_ig = float(ig.iloc[-1]["value"]) if ig is not None else float(prev.get("us_ig_pct", 6.5))

    if not spread_df.empty and "spread_10y" in spread_df and spread_df["spread_10y"].notna().any():
        spread_10y = round(float(spread_df["spread_10y"].dropna().iloc[-1]), 2)
    else:
        spread_10y = round(ep - latest_10y, 2)

    if not spread_df.empty and "spread_ig" in spread_df and spread_df["spread_ig"].notna().any():
        spread_ig = round(float(spread_df["spread_ig"].dropna().iloc[-1]), 2)
    else:
        spread_ig = round(ep - latest_ig, 2)

    plt.style.use("seaborn-v0_8-darkgrid")
    fig, ax = plt.subplots(figsize=(10, 4.5))

    if not spread_df.empty:
        if "spread_10y" in spread_df and spread_df["spread_10y"].notna().any():
            ax.plot(
                spread_df["date"],
                spread_df["spread_10y"],
                label=f"E/P - 10Y ({spread_10y:+.2f} pp)",
                color="#2563eb",
                linewidth=2.0,
            )
        if "spread_ig" in spread_df and spread_df["spread_ig"].notna().any():
            ax.plot(
                spread_df["date"],
                spread_df["spread_ig"],
                label=f"E/P - IG ({spread_ig:+.2f} pp)",
                color="#d97706",
                linewidth=2.0,
            )
        ax.xaxis.set_major_locator(mdates.AutoDateLocator())
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y-%m-%d"))
        fig.autofmt_xdate()
    else:
        now_dt = datetime.now(timezone.utc).replace(tzinfo=None)
        ax.scatter([now_dt], [spread_10y], color="#2563eb", label=f"E/P - 10Y ({spread_10y:+.2f} pp)")
        ax.scatter([now_dt], [spread_ig], color="#d97706", label=f"E/P - IG ({spread_ig:+.2f} pp)")
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y-%m-%d"))

    ax.axhline(0, color="#64748b", linestyle="--", linewidth=1.2, label="Parity (0.00 pp)")
    ax.set_title(f"Spread Trend (E/P {ep:.2f}% - Bond Yields) | 10Y: {spread_10y:+.2f}pp, IG: {spread_ig:+.2f}pp")
    ax.set_xlabel("Date")
    ax.set_ylabel("Spread (%p)")
    ax.legend(loc="best")
    fig.tight_layout()
    fig.savefig(CHART_FILE, dpi=150)
    plt.close(fig)

    series_out = []
    if not spread_df.empty:
        for _, r in spread_df.tail(90).iterrows():
            series_out.append(
                {
                    "date": pd.Timestamp(r["date"]).strftime("%Y-%m-%d"),
                    "spread_10y": None if pd.isna(r.get("spread_10y")) else round(float(r["spread_10y"]), 2),
                    "spread_ig": None if pd.isna(r.get("spread_ig")) else round(float(r["spread_ig"]), 2),
                }
            )

    out = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "sp500_ep_pct": ep,
        "us_10y_pct": round(latest_10y, 2),
        "us_ig_pct": round(latest_ig, 2),
        "ep_minus_10y_pp": spread_10y,
        "ep_minus_ig_pp": spread_ig,
        "sources": {"DGS10": src_10y, "IG_YIELD": src_ig},
        "chart_file": CHART_FILE,
        "series": series_out,
    }
    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)

    print(f"[JPM Spread] E/P-10Y={spread_10y:+.2f}pp | E/P-IG={spread_ig:+.2f}pp | rows={len(series_out)}")


if __name__ == "__main__":
    main()
