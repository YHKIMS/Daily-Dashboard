import json
import urllib.request
from datetime import datetime, timezone

import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

OUT_JSON = "rv_vix_latest.json"
CHART_FILE = "rv_vix_chart.png"
CHART_YTD_FILE = "rv_vix_chart_ytd.png"
RV_WINDOW = 21  # 거래일


def fetch_yahoo_daily(symbol: str) -> pd.DataFrame:
    url = (
        f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
            "?period1=0&period2=9999999999&interval=1d"        
    )
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0.0.0 Safari/537.36",
            "Accept": "application/json,*/*;q=0.8",
        },
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        payload = json.loads(resp.read().decode("utf-8", errors="replace"))
    res = payload["chart"]["result"][0]
    df = pd.DataFrame(
        {
            "date": pd.to_datetime(res["timestamp"], unit="s", utc=True)
            .tz_convert("UTC")
            .tz_localize(None)
            .normalize(),
            "value": res["indicators"]["quote"][0]["close"],
        }
    )
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    return (
        df.dropna()
        .query("value > 0")
        .sort_values("date")
        .drop_duplicates("date", keep="last")
        .reset_index(drop=True)
    )


def main():
    spx = fetch_yahoo_daily("%5EGSPC").rename(columns={"value": "spx"})
    vix = fetch_yahoo_daily("%5EVIX").rename(columns={"value": "vix"})

    # 실현변동성: 최근 21거래일 로그수익률 표준편차의 연율화(%)
    spx["log_ret"] = np.log(spx["spx"] / spx["spx"].shift(1))
    spx["rv"] = spx["log_ret"].rolling(RV_WINDOW).std() * np.sqrt(252) * 100

    df = pd.merge(spx[["date", "spx", "rv"]], vix, on="date", how="inner").dropna()
    df["gap"] = df["vix"] - df["rv"]  # VIX - RV (%p)

    latest = df.iloc[-1]
    median_gap = float(df["gap"].median())
    mean_gap = float(df["gap"].mean())
    gap_percentile = float((df["gap"] <= latest["gap"]).mean() * 100)
    start_str = df["date"].min().strftime("%Y-%m-%d")
    end_str = df["date"].max().strftime("%Y-%m-%d")

    plt.style.use("seaborn-v0_8-darkgrid")
    fig, (ax1, ax2) = plt.subplots(
        2, 1, figsize=(11.5, 6.4), sharex=True,
        gridspec_kw={"height_ratios": [1, 1], "hspace": 0.08},
    )

    ax1.plot(df["date"], df["vix"], color="#d97706", linewidth=0.9,
             label=f"VIX ({latest['vix']:.2f})")
    ax1.plot(df["date"], df["rv"], color="#2563eb", linewidth=0.9,
             label=f"Realized Vol 21d ({latest['rv']:.2f}%)")
    ax1.set_ylabel("Volatility (%)")
    ax1.set_title(
        f"VIX vs Realized Volatility (21d) and Gap ({start_str} ~ {end_str})"
    )
    ax1.legend(loc="upper left", fontsize=8, ncol=2, framealpha=0.9)

    ax2.plot(df["date"], df["gap"], color="#0f766e", linewidth=0.9,
             label=f"Gap VIX-RV ({latest['gap']:+.2f} %p, pct {gap_percentile:.1f})")
    ax2.axhline(median_gap, color="#b91c1c", linestyle="--", linewidth=1.3,
                label=f"Median ({median_gap:+.2f} %p)")
    ax2.axhline(0, color="#64748b", linestyle="-.", linewidth=1.0,
                label="Zero")
    ax2.fill_between(df["date"], df["gap"], median_gap,
                     where=df["gap"] >= median_gap,
                     color="#0f766e", alpha=0.18, interpolate=True)
    ax2.fill_between(df["date"], df["gap"], median_gap,
                     where=df["gap"] < median_gap,
                     color="#b91c1c", alpha=0.18, interpolate=True)
    ax2.set_ylabel("Gap (%p)")
    ax2.set_xlabel("Date")

    # S&P500 겹치기: 오른쪽 로그 축, 옅게 깔아 격차 굴곡이 먼저 보이게
    ax3 = ax2.twinx()
    ax3.plot(df["date"], df["spx"], color="#94a3b8", linewidth=1.0, alpha=0.55,
             label=f"S&P 500 log ({latest['spx']:,.0f})")
    ax3.set_yscale("log")
    ax3.set_ylabel("S&P 500 (log)", color="#64748b")
    ax3.tick_params(axis="y", colors="#64748b")
    ax3.grid(False)
    ax2.set_zorder(ax3.get_zorder() + 1)
    ax2.patch.set_visible(False)

    handles, labels = ax2.get_legend_handles_labels()
    h3, l3 = ax3.get_legend_handles_labels()
    ax2.legend(handles + h3, labels + l3, loc="upper left", fontsize=8,
               ncol=4, framealpha=0.9)

    ax2.xaxis.set_major_locator(mdates.YearLocator(2))
    ax2.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
    ax2.xaxis.set_minor_locator(mdates.YearLocator(1))
    fig.tight_layout()
    fig.savefig(CHART_FILE, dpi=150)
    plt.close(fig)

    # YTD 차트: 세로축 확대 + 격차 고점·저점 표시
    ytd = df[df["date"] >= pd.Timestamp(df["date"].max().year, 1, 1)]
    if not ytd.empty:
        fig, (ax1, ax2) = plt.subplots(
            2, 1, figsize=(11.5, 6.8), sharex=True,
            gridspec_kw={"height_ratios": [1, 1], "hspace": 0.08},
        )
        ax1.plot(ytd["date"], ytd["vix"], color="#d97706", linewidth=1.3,
                 label=f"VIX ({latest['vix']:.2f})")
        ax1.plot(ytd["date"], ytd["rv"], color="#2563eb", linewidth=1.3,
                 label=f"Realized Vol 21d ({latest['rv']:.2f}%)")
        lo = min(float(ytd["vix"].min()), float(ytd["rv"].min()))
        hi = max(float(ytd["vix"].max()), float(ytd["rv"].max()))
        pad = max((hi - lo) * 0.10, 0.5)
        ax1.set_ylim(lo - pad, hi + pad)
        ax1.set_ylabel("Volatility (%)")
        ax1.set_title(
            f"VIX vs Realized Volatility (21d) and Gap YTD "
            f"({ytd['date'].min().strftime('%Y-%m-%d')} ~ {end_str})"
        )
        ax1.legend(loc="upper left", fontsize=8, ncol=2, framealpha=0.9)
        ax2.plot(ytd["date"], ytd["gap"], color="#0f766e", linewidth=1.3,
                 label=f"Gap VIX-RV ({latest['gap']:+.2f} %p, pct {gap_percentile:.1f})")
        ax2.axhline(median_gap, color="#b91c1c", linestyle="--", linewidth=1.3,
                    label=f"Long-run median ({median_gap:+.2f} %p)")
        ax2.axhline(0, color="#64748b", linestyle="-.", linewidth=1.0, label="Zero")
        ax2.fill_between(ytd["date"], ytd["gap"], median_gap,
                         where=ytd["gap"] >= median_gap,
                         color="#0f766e", alpha=0.18, interpolate=True)
        ax2.fill_between(ytd["date"], ytd["gap"], median_gap,
                         where=ytd["gap"] < median_gap,
                         color="#b91c1c", alpha=0.18, interpolate=True)
        lo2 = min(float(ytd["gap"].min()), median_gap, 0.0)
        hi2 = max(float(ytd["gap"].max()), median_gap, 0.0)
        pad2 = max((hi2 - lo2) * 0.12, 0.5)
        ax2.set_ylim(lo2 - pad2, hi2 + pad2)
        i_hi, i_lo = ytd["gap"].idxmax(), ytd["gap"].idxmin()
        for idx, va, dy in [(i_hi, "bottom", 4), (i_lo, "top", -4)]:
            ax2.scatter([ytd.loc[idx, "date"]], [ytd.loc[idx, "gap"]],
                        color="#0f766e", s=22, zorder=5)
            ax2.annotate(
                f"{ytd.loc[idx, 'gap']:+.2f} {ytd.loc[idx, 'date'].strftime('%m-%d')}",
                (ytd.loc[idx, "date"], ytd.loc[idx, "gap"]),
                textcoords="offset points", xytext=(0, dy),
                ha="center", va=va, fontsize=7.5, color="#0f766e",
            )
        ax2.set_ylabel("Gap (%p)")
        ax2.set_xlabel("Date")
        ax3 = ax2.twinx()
        ax3.plot(ytd["date"], ytd["spx"], color="#94a3b8", linewidth=1.0, alpha=0.55,
                 label=f"S&P 500 log ({latest['spx']:,.0f})")
        ax3.set_yscale("log")
        ax3.set_ylabel("S&P 500 (log)", color="#64748b")
        ax3.tick_params(axis="y", colors="#64748b")
        ax3.grid(False)
        ax2.set_zorder(ax3.get_zorder() + 1)
        ax2.patch.set_visible(False)
        handles, labels = ax2.get_legend_handles_labels()
        h3, l3 = ax3.get_legend_handles_labels()
        ax2.legend(handles + h3, labels + l3, loc="upper left", fontsize=8,
                   ncol=4, framealpha=0.9)
        ax2.xaxis.set_major_locator(mdates.MonthLocator())
        ax2.xaxis.set_major_formatter(mdates.DateFormatter("%Y-%m"))
        fig.autofmt_xdate(rotation=30)
        fig.tight_layout()
        fig.savefig(CHART_YTD_FILE, dpi=150)
        plt.close(fig)
    out = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "range": {"start": start_str, "end": end_str, "points": len(df)},
        "rv_window_days": RV_WINDOW,
        "vix": round(float(latest["vix"]), 2),
        "realized_vol_pct": round(float(latest["rv"]), 2),
        "gap_vix_minus_rv_pp": round(float(latest["gap"]), 2),
        "gap_median_pp": round(median_gap, 2),
        "gap_mean_pp": round(mean_gap, 2),
        "gap_percentile": round(gap_percentile, 1),
        "sources": {"VIX": "yahoo_vix_daily", "SP500": "yahoo_gspc_daily"},
        "chart_file": CHART_FILE,
        "chart_ytd_file": CHART_YTD_FILE,
    }
    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)

    print(f"[RV-VIX] {start_str}~{end_str} | VIX={latest['vix']:.2f} "
          f"RV={latest['rv']:.2f} gap={latest['gap']:+.2f} median={median_gap:+.2f}")


if __name__ == "__main__":
    main()
