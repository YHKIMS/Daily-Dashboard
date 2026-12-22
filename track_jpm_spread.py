import io
import json
import os
import re
import urllib.request
from datetime import datetime, timedelta, timezone
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import pandas as pd

MANUAL_FILE = "erp_manual.json"
HIST_FILE = "jpm_spread_history.json"
OUT_JSON = "jpm_spread_latest.json"
CHART_FILE = "jpm_spread_chart.png"
CHART_YTD_FILE = "jpm_spread_chart_ytd.png"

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


def normalize_dates(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    dt = pd.to_datetime(out["date"], errors="coerce")
    if getattr(dt.dt, "tz", None) is not None:
        dt = dt.dt.tz_convert("UTC").dt.tz_localize(None)
    out["date"] = dt.dt.normalize()
    out["value"] = pd.to_numeric(out["value"], errors="coerce")
    return out.dropna(subset=["date", "value"]).sort_values("date").drop_duplicates("date", keep="last").reset_index(drop=True)


def fetch_fred(url: str) -> pd.DataFrame:
    raw = http_get_text(url, "text/csv,*/*;q=0.8")
    df = pd.read_csv(io.StringIO(raw)).iloc[:, :2].copy()
    df.columns = ["date", "value"]
    df = normalize_dates(df)
    if df.empty:
        raise ValueError("Empty FRED series")
    return df


def fetch_yahoo_series(symbol: str, range_str: str = "max", interval: str = "1d") -> pd.DataFrame:
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?range={range_str}&interval={interval}"
    payload = json.loads(http_get_text(url, "application/json,*/*;q=0.8"))
    res = payload["chart"]["result"][0]
    ts = res["timestamp"]
    closes = res["indicators"]["quote"][0]["close"]
    df = pd.DataFrame({"date": pd.to_datetime(ts, unit="s"), "value": closes})
    df = normalize_dates(df)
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
    dt = pd.to_datetime(df["date"], errors="coerce")
    if getattr(dt.dt, "tz", None) is not None:
        dt = dt.dt.tz_convert("UTC").dt.tz_localize(None)
    df["date"] = dt.dt.normalize()
    for col in ["us_10y_pct", "us_ig_pct", "spread_10y", "spread_ig"]:
        if col not in df.columns:
            df[col] = float("nan")
        df[col] = pd.to_numeric(df[col], errors="coerce")
    return df.dropna(subset=["date"]).sort_values("date").drop_duplicates("date", keep="last").reset_index(drop=True)


def fetch_factset_forward_eps():
    try:
        from pypdf import PdfReader
    except Exception as e:
        print(f"[WARN] pypdf unavailable: {e}")
        return None, None
    today = datetime.now(timezone.utc).date()
    friday = today - timedelta(days=(today.weekday() - 4) % 7)
    for weeks_back in range(4):
        d = friday - timedelta(weeks=weeks_back)
        url = ("https://go.factset.com/hubfs/Website/Resources%20Section/Research%20Desk/"
               f"Earnings%20Insight/EarningsInsight_{d:%m%d%y}.pdf")
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=60) as resp:
                data = resp.read()
            if len(data) < 100000:
                continue
            reader = PdfReader(io.BytesIO(data))
            text = "\n".join((pg.extract_text() or "") for pg in reader.pages[:20])
            pe_m = re.search(r"forward 12-month P/E ratio for the S&P 500 is ([0-9]+\.[0-9]+)", text)
            close_m = re.search(r"above the closing price of ([0-9,]+\.[0-9]+)", text)
            if pe_m and close_m:
                pe = float(pe_m.group(1))
                close = float(close_m.group(1).replace(",", ""))
                eps = round(close / pe, 2)
                print(f"[JPM Spread] FactSet {d} forward EPS {eps} (close {close} / PE {pe})")
                return eps, d.isoformat()
        except Exception as e:
            print(f"[WARN] FactSet {d} failed: {e}")
    return None, None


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

    # EP 매일 갱신: 고정된 포워드 EPS 앵커를 최신 S&P500 종가로 나눈다.
    # EPS 앵커는 erp_manual.json의 sp500_forward_eps (JPM 기준 갱신 시 함께 수정).
    forward_eps = manual.get("sp500_forward_eps")
    eps_source = "manual_anchor"
    eps_asof = manual.get("as_of")
    fs_eps, fs_date = fetch_factset_forward_eps()
    if fs_eps:
        forward_eps = fs_eps
        eps_source = "factset_weekly"
        eps_asof = fs_date
    latest_spx_close = None
    try:
        spx_daily = fetch_yahoo_series("%5EGSPC", range_str="5d", interval="1d")
        spx_daily = spx_daily[spx_daily["value"] > 0]
        if not spx_daily.empty:
            latest_spx_close = float(spx_daily["value"].iloc[-1])
    except Exception as e:
        print(f"[WARN] Yahoo ^GSPC daily failed: {e}")
    if latest_spx_close is None and spx is not None and not spx.empty:
        spx_pos = spx[spx["value"] > 0]
        if not spx_pos.empty:
            latest_spx_close = float(spx_pos["value"].iloc[-1])
    if forward_eps and latest_spx_close:
        ep = float(forward_eps) / latest_spx_close * 100
        print(f"[JPM Spread] EP daily: EPS {forward_eps} / SPX {latest_spx_close:.2f} = {ep:.2f}%")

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

    base_df = normalize_dates(base_df.assign(value=base_df.get("us_10y_pct", 0.0)).drop(columns=["value"], errors="ignore")) if False else (
        base_df.dropna(subset=["date"]).sort_values("date").drop_duplicates("date", keep="last").reset_index(drop=True)
    )
    base_df["spread_10y"] = ep - pd.to_numeric(base_df["us_10y_pct"], errors="coerce")
    base_df["spread_ig"] = ep - pd.to_numeric(base_df["us_ig_pct"], errors="coerce")

    s10 = base_df.dropna(subset=["spread_10y"])
    sig = base_df.dropna(subset=["spread_ig"])

    latest_10y = float(s10["us_10y_pct"].iloc[-1]) if not s10.empty else 5.0
    latest_ig = float(sig["us_ig_pct"].iloc[-1]) if not sig.empty else None
    spread_10y = round(ep - latest_10y, 2)
    spread_ig = round(ep - latest_ig, 2) if latest_ig is not None else None

    mean_10y = round(float(s10["spread_10y"].mean()), 2) if not s10.empty else None
    median_10y = round(float(s10["spread_10y"].median()), 2) if not s10.empty else None
    mean_ig = round(float(sig["spread_ig"].mean()), 2) if not sig.empty else None
    median_ig = round(float(sig["spread_ig"].median()), 2) if not sig.empty else None

    plt.style.use("seaborn-v0_8-darkgrid")
    fig, ax1 = plt.subplots(figsize=(11.5, 5.4))
    ax2 = ax1.twinx()
    ax2.grid(False)

    handles, labels = [], []

    if not s10.empty:
        l, = ax1.plot(s10["date"], s10["spread_10y"], label=f"E/P - 10Y ({spread_10y:+.2f} pp)", color="#2563eb", linewidth=1.8)
        handles.append(l); labels.append(l.get_label())
        h_mean = ax1.axhline(mean_10y, linestyle="--", linewidth=1.2, color="#0ea5e9", label=f"10Y Mean ({mean_10y:+.2f} pp)")
        h_med = ax1.axhline(median_10y, linestyle=":", linewidth=1.5, color="#1e3a8a", label=f"10Y Median ({median_10y:+.2f} pp)")
        handles.extend([h_mean, h_med]); labels.extend([h_mean.get_label(), h_med.get_label()])

    if not sig.empty:
        l, = ax1.plot(sig["date"], sig["spread_ig"], label=f"E/P - IG ({spread_ig:+.2f} pp)", color="#d97706", linewidth=1.8)
        handles.append(l); labels.append(l.get_label())
        h_mean = ax1.axhline(mean_ig, linestyle="--", linewidth=1.1, color="#f59e0b", label=f"IG Mean ({mean_ig:+.2f} pp)")
        h_med = ax1.axhline(median_ig, linestyle=":", linewidth=1.4, color="#92400e", label=f"IG Median ({median_ig:+.2f} pp)")
        handles.extend([h_mean, h_med]); labels.extend([h_mean.get_label(), h_med.get_label()])

    h_par = ax1.axhline(0, color="#64748b", linestyle="-.", linewidth=1.1, label="Parity (0.00 pp)")
    handles.append(h_par); labels.append(h_par.get_label())

    latest_spx = None
    if spx is not None and not spx.empty:
        spx_pos = spx[spx["value"] > 0]
        if not spx_pos.empty:
            latest_spx = round(float(spx_pos["value"].iloc[-1]), 2)
            l_spx, = ax2.plot(
                spx_pos["date"],
                spx_pos["value"],
                color="#0f766e",
                linewidth=1.6,
                alpha=0.85,
                label=f"S&P 500 log ({latest_spx:,.2f})",
            )
            ax2.set_yscale("log")
            handles.append(l_spx); labels.append(l_spx.get_label())

    start_str = base_df["date"].min().strftime("%Y-%m-%d") if not base_df.empty else "N/A"
    end_str = base_df["date"].max().strftime("%Y-%m-%d") if not base_df.empty else "N/A"
    ax1.set_title(f"Spread vs S&P 500 Overlay ({start_str} ~ {end_str}) | E/P {ep:.2f}%")
    ax1.set_xlabel("Date")
    ax1.set_ylabel("Spread (%p)", color="#1e3a8a")
    ax2.set_ylabel("S&P 500 (log scale)", color="#0f766e")
    ax1.xaxis.set_major_locator(mdates.AutoDateLocator())
    ax1.xaxis.set_major_formatter(mdates.DateFormatter("%Y-%m-%d"))
    fig.autofmt_xdate()
    ax1.legend(handles, labels, loc="upper left", fontsize=8, ncol=2, framealpha=0.9)
    fig.tight_layout()
    fig.savefig(CHART_FILE, dpi=150)
    plt.close(fig)

    # YTD 차트: EP vs 10년물 일자별 + 스프레드
    try:
        spx_ytd = fetch_yahoo_series("%5EGSPC", range_str="ytd", interval="1d").rename(columns={"value": "spx"})
        tnx_ytd = fetch_yahoo_series("%5ETNX", range_str="ytd", interval="1d").rename(columns={"value": "tnx"})
        ytd = pd.merge(spx_ytd, tnx_ytd, on="date", how="inner").dropna()
        ytd = ytd[(ytd["spx"] > 0) & (ytd["tnx"] > 0)]
        if forward_eps and not ytd.empty:
            ytd["ep"] = float(forward_eps) / ytd["spx"] * 100
            ytd["spread"] = ytd["ep"] - ytd["tnx"]
            fig, (ax1, ax2) = plt.subplots(
                2, 1, figsize=(11.5, 6.8), sharex=True,
                gridspec_kw={"height_ratios": [1, 1], "hspace": 0.08},
            )
            ax1.plot(ytd["date"], ytd["ep"], color="#2563eb", linewidth=1.3,
                     label=f"S&P500 E/P ({ytd['ep'].iloc[-1]:.2f}%)")
            ax1.plot(ytd["date"], ytd["tnx"], color="#b91c1c", linewidth=1.3,
                     label=f"US 10Y ({ytd['tnx'].iloc[-1]:.2f}%)")
            lo = min(float(ytd["ep"].min()), float(ytd["tnx"].min()))
            hi = max(float(ytd["ep"].max()), float(ytd["tnx"].max()))
            pad = max((hi - lo) * 0.12, 0.05)
            ax1.set_ylim(lo - pad, hi + pad)
            ax1.set_ylabel("Yield (%)")
            ax1.set_title(
                f"Stock Earnings Yield vs Bond Yield YTD "
                f"({ytd['date'].min().strftime('%Y-%m-%d')} ~ {ytd['date'].max().strftime('%Y-%m-%d')})"
            )
            ax1.legend(loc="upper left", fontsize=8, ncol=2, framealpha=0.9)
            ax2.plot(ytd["date"], ytd["spread"], color="#0f766e", linewidth=1.3,
                     label=f"E/P - 10Y ({ytd['spread'].iloc[-1]:+.2f} %p)")
            if median_10y is not None:
                ax2.axhline(median_10y, color="#1e3a8a", linestyle=":", linewidth=1.3,
                            label=f"Long-run median ({median_10y:+.2f} %p)")
            ax2.axhline(0, color="#64748b", linestyle="-.", linewidth=1.0, label="Parity")
            lo2, hi2 = float(ytd["spread"].min()), float(ytd["spread"].max())
            pad2 = max((hi2 - lo2) * 0.15, 0.05)
            ax2.set_ylim(lo2 - pad2, hi2 + pad2)
            i_hi, i_lo = ytd["spread"].idxmax(), ytd["spread"].idxmin()
            for idx, va, dy in [(i_hi, "bottom", 4), (i_lo, "top", -4)]:
                ax2.scatter([ytd.loc[idx, "date"]], [ytd.loc[idx, "spread"]],
                            color="#0f766e", s=22, zorder=5)
                ax2.annotate(
                    f"{ytd.loc[idx, 'spread']:+.2f} {ytd.loc[idx, 'date'].strftime('%m-%d')}",
                    (ytd.loc[idx, "date"], ytd.loc[idx, "spread"]),
                    textcoords="offset points", xytext=(0, dy),
                    ha="center", va=va, fontsize=7.5, color="#0f766e",
                )
            ax2.set_ylabel("Spread (%p)")
            ax2.set_xlabel("Date")
            ax2.legend(loc="upper left", fontsize=8, ncol=3, framealpha=0.9)
            ax2.xaxis.set_major_locator(mdates.MonthLocator())
            ax2.xaxis.set_major_formatter(mdates.DateFormatter("%Y-%m"))
            fig.autofmt_xdate(rotation=30)
            fig.tight_layout()
            fig.savefig(CHART_YTD_FILE, dpi=150)
            plt.close(fig)
    except Exception as e:
        print(f"[WARN] JPM YTD chart failed: {e}")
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
        "sp500_ep_pct": round(ep, 2),
        "sp500_forward_eps": forward_eps,
        "eps_source": eps_source,
        "eps_asof": eps_asof,
        "sp500_level": latest_spx,
        "us_10y_pct": round(latest_10y, 2),
        "us_ig_pct": round(latest_ig, 2) if latest_ig is not None else None,
        "ep_minus_10y_pp": spread_10y,
        "ep_minus_ig_pp": spread_ig,
        "stats_10y": {"mean_pp": mean_10y, "median_pp": median_10y},
        "stats_ig": {"mean_pp": mean_ig, "median_pp": median_ig},
        "sources": {"DGS10": src_10y, "IG_YIELD": src_ig, "SP500": src_spx},
        "chart_file": CHART_FILE,
        "chart_ytd_file": CHART_YTD_FILE,
    }
    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)

    print(f"[JPM Spread] overlay {start_str}~{end_str} | SPX={latest_spx} | src={src_10y}/{src_spx}")


if __name__ == "__main__":
    main()
