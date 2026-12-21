import io
import json
import urllib.request
from datetime import datetime, timezone

import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import pandas as pd

URL = "https://www.federalreserve.gov/econres/notes/feds-notes/DKW_updates.csv"
OUT_JSON = "dkw_latest.json"
CHART_FILE = "dkw_chart.png"
CHART_YTD_FILE = "dkw_chart_ytd.png"

FACTORS = [
    ("exp.real.short.rate.10", "Expected real short rate", "#2563eb"),
    ("exp.inflation.10", "Expected inflation", "#d97706"),
    ("real.term.prem.10", "Real term premium", "#0f766e"),
    ("inflation.risk.prem.10", "Inflation risk premium", "#b91c1c"),
]


def fetch_dkw() -> pd.DataFrame:
    req = urllib.request.Request(
        URL,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0.0.0 Safari/537.36",
            "Accept": "text/csv,*/*;q=0.8",
        },
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        raw = resp.read().decode("utf-8-sig", errors="replace")
    lines = raw.splitlines()
    header = next(i for i, line in enumerate(lines) if line.startswith('"date"'))
    df = pd.read_csv(io.StringIO("\n".join(lines[header:])), na_values=["NA"])
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    cols = [c for c, _, _ in FACTORS] + ["nominal.yield.fitted.10", "nominal.yield.raw.10"]
    return df.dropna(subset=["date"] + cols).sort_values("date").reset_index(drop=True)


def main():
    df = fetch_dkw()
    latest = df.iloc[-1]
    start_str = df["date"].min().strftime("%Y-%m-%d")
    end_str = df["date"].max().strftime("%Y-%m-%d")

    plt.style.use("seaborn-v0_8-darkgrid")
    fig, (ax1, ax2) = plt.subplots(
        2, 1, figsize=(11.5, 6.8), sharex=True,
        gridspec_kw={"height_ratios": [1.15, 1], "hspace": 0.08},
    )

    # 위: 팩터 누적 분해 + 명목금리
    ax1.stackplot(
        df["date"],
        [df[c] for c, _, _ in FACTORS],
        labels=[f"{label} ({latest[c]:.2f}%)" for c, label, _ in FACTORS],
        colors=[color for _, _, color in FACTORS],
        alpha=0.78,
    )
    ax1.plot(df["date"], df["nominal.yield.fitted.10"], color="#111827",
             linewidth=1.2, label=f"Nominal yield fitted ({latest['nominal.yield.fitted.10']:.2f}%)")
    ax1.set_ylabel("Yield (%)")
    ax1.set_title(f"US 10Y Yield Decomposition - Fed DKW Model ({start_str} ~ {end_str})")
    ax1.legend(loc="upper right", fontsize=8, ncol=2, framealpha=0.9)

    # 아래: 팩터별 개별 추이
    for col, label, color in FACTORS:
        ax2.plot(df["date"], df[col], color=color, linewidth=1.0,
                 label=f"{label} ({latest[col]:.2f}%)")
    ax2.axhline(0, color="#64748b", linestyle="-.", linewidth=1.0)
    ax2.set_ylabel("Component (%)")
    ax2.set_xlabel("Date")
    ax2.legend(loc="upper right", fontsize=8, ncol=2, framealpha=0.9)

    ax2.xaxis.set_major_locator(mdates.YearLocator(5))
    ax2.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
    ax2.xaxis.set_minor_locator(mdates.YearLocator(1))
    fig.tight_layout()
    fig.savefig(CHART_FILE, dpi=150)
    plt.close(fig)

    # YTD 차트: 올해 구간만 같은 구성으로
    ytd = df[df["date"] >= pd.Timestamp(df["date"].max().year, 1, 1)]
    if not ytd.empty:
        fig, (ax1, ax2) = plt.subplots(
            2, 1, figsize=(11.5, 6.8), sharex=True,
            gridspec_kw={"height_ratios": [1.15, 1], "hspace": 0.08},
        )
        ax1.stackplot(
            ytd["date"],
            [ytd[c] for c, _, _ in FACTORS],
            labels=[f"{label} ({latest[c]:.2f}%)" for c, label, _ in FACTORS],
            colors=[color for _, _, color in FACTORS],
            alpha=0.78,
        )
        ax1.plot(ytd["date"], ytd["nominal.yield.fitted.10"], color="#111827",
                 linewidth=1.2, label=f"Nominal yield fitted ({latest['nominal.yield.fitted.10']:.2f}%)")
        ax1.set_ylabel("Yield (%)")
        ax1.set_title(
            f"US 10Y Yield Decomposition - Fed DKW Model YTD "
            f"({ytd['date'].min().strftime('%Y-%m-%d')} ~ {end_str})"
        )
        ax1.legend(loc="upper right", fontsize=8, ncol=2, framealpha=0.9)
        for col, label, color in FACTORS:
            ax2.plot(ytd["date"], ytd[col], color=color, linewidth=1.2,
                     label=f"{label} ({latest[col]:.2f}%)")
        ax2.axhline(0, color="#64748b", linestyle="-.", linewidth=1.0)
        ax2.set_ylabel("Component (%)")
        ax2.set_xlabel("Date")
        ax2.legend(loc="upper right", fontsize=8, ncol=2, framealpha=0.9)
        ax2.xaxis.set_major_locator(mdates.MonthLocator())
        ax2.xaxis.set_major_formatter(mdates.DateFormatter("%Y-%m"))
        fig.autofmt_xdate(rotation=30)
        fig.tight_layout()
        fig.savefig(CHART_YTD_FILE, dpi=150)
        plt.close(fig)

    # 연초대비 증감: 전년 마지막 거래일 대비 bp
    prev_year = df[df["date"] < pd.Timestamp(df["date"].max().year, 1, 1)]
    base = prev_year.iloc[-1] if not prev_year.empty else df.iloc[0]
    def ytd_bp(col):
        return round(float(latest[col] - base[col]) * 100)

    out = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "range": {"start": start_str, "end": end_str, "points": len(df)},
        "expected_real_short_rate_pct": round(float(latest["exp.real.short.rate.10"]), 2),
        "expected_inflation_pct": round(float(latest["exp.inflation.10"]), 2),
        "real_term_premium_pct": round(float(latest["real.term.prem.10"]), 2),
        "inflation_risk_premium_pct": round(float(latest["inflation.risk.prem.10"]), 2),
        "nominal_yield_fitted_pct": round(float(latest["nominal.yield.fitted.10"]), 2),
        "nominal_yield_raw_pct": round(float(latest["nominal.yield.raw.10"]), 2),
        "ytd_base_date": base["date"].strftime("%Y-%m-%d"),
        "ytd_change_bp": {
            "expected_real_short_rate": ytd_bp("exp.real.short.rate.10"),
            "expected_inflation": ytd_bp("exp.inflation.10"),
            "real_term_premium": ytd_bp("real.term.prem.10"),
            "inflation_risk_premium": ytd_bp("inflation.risk.prem.10"),
            "nominal_yield_fitted": ytd_bp("nominal.yield.fitted.10"),
        },
        "source": "Federal Reserve DKW model (monthly update, daily data)",
        "chart_file": CHART_FILE,
        "chart_ytd_file": CHART_YTD_FILE,
    }
    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)

    print(f"[DKW] {start_str}~{end_str} | fitted={latest['nominal.yield.fitted.10']:.2f} "
          f"real={latest['exp.real.short.rate.10']:.2f} infl={latest['exp.inflation.10']:.2f} "
          f"rtp={latest['real.term.prem.10']:.2f} irp={latest['inflation.risk.prem.10']:.2f}")


if __name__ == "__main__":
    main()
