"""다모다란 월별 내재 주식위험프리미엄(ERP) 차트.

출처: NYU Stern Aswath Damodaran, Implied ERP by month (2008-09~)
https://pages.stern.nyu.edu/~adamodar/pc/implprem/ERPbymonth.xlsx
헤드라인 ERP = ERP (T12 m with sustainable payout), 없으면 ERP (T12m).
"""
import io
import json
import urllib.request
from datetime import datetime, timezone

import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import pandas as pd

URL = "https://pages.stern.nyu.edu/~adamodar/pc/implprem/ERPbymonth.xlsx"
OUT_JSON = "erp_latest.json"
CHART_FILE = "erp_chart.png"


def download(url: str) -> bytes:
    # 서버가 중간에 끊기는 일이 있어 Range 이어받기로 받는다
    data = b""
    total = None
    for _ in range(12):
        headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
        if data:
            headers["Range"] = f"bytes={len(data)}-"
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                if total is None:
                    cr = resp.headers.get("Content-Range", "")
                    if "/" in cr:
                        total = int(cr.rsplit("/", 1)[1])
                    elif resp.headers.get("Content-Length"):
                        total = len(data) + int(resp.headers["Content-Length"])
                chunk = resp.read()
        except Exception as e:
            chunk = getattr(e, "partial", b"") or b""
            if not chunk:
                raise
        if not chunk:
            break
        data += chunk
        if total and len(data) >= total:
            break
    return data


def main():
    raw = download(URL)
    df = pd.read_excel(io.BytesIO(raw), sheet_name="Historical ERP", header=None)
    df = df.iloc[1:].copy()
    out = pd.DataFrame({
        "date": pd.to_datetime(df[0], errors="coerce"),
        "spx": pd.to_numeric(df[1], errors="coerce"),
        "tbond": pd.to_numeric(df[2], errors="coerce") * 100,
        "erp": pd.to_numeric(df[8], errors="coerce") * 100,
        "erp_t12m": pd.to_numeric(df[9], errors="coerce") * 100,
        "expected_return": pd.to_numeric(df[15], errors="coerce") * 100,
    }).dropna(subset=["date"])
    out["erp"] = out["erp"].fillna(out["erp_t12m"])
    out = out.dropna(subset=["erp"]).sort_values("date")
    latest = out.iloc[-1]
    prev = out.iloc[-2]
    median_erp = float(out["erp"].median())
    start_str = out["date"].min().strftime("%Y-%m-%d")
    end_str = out["date"].max().strftime("%Y-%m-%d")

    plt.style.use("seaborn-v0_8-darkgrid")
    fig, (ax1, ax2) = plt.subplots(
        2, 1, figsize=(11.5, 6.8), sharex=True,
        gridspec_kw={"height_ratios": [1, 1], "hspace": 0.08},
    )
    ax1.plot(out["date"], out["erp"], color="#7c3aed", linewidth=1.2,
             label=f"Implied ERP ({latest['erp']:.2f}%)")
    ax1.axhline(median_erp, color="#b91c1c", linestyle="--", linewidth=1.3,
                label=f"Median since 2008 ({median_erp:.2f}%)")
    ax1.set_ylabel("ERP (%)")
    ax1.set_title(f"Damodaran Implied Equity Risk Premium, Monthly ({start_str} ~ {end_str})")
    ax1.legend(loc="upper left", fontsize=8, ncol=2, framealpha=0.9)

    ax2.plot(out["date"], out["expected_return"], color="#2563eb", linewidth=1.2,
             label=f"Implied expected return ({latest['expected_return']:.2f}%)")
    ax2.plot(out["date"], out["tbond"], color="#b91c1c", linewidth=1.2,
             label=f"US 10Y ({latest['tbond']:.2f}%)")
    ax2.set_ylabel("Return / Yield (%)")
    ax2.set_xlabel("Date")
    ax2.legend(loc="upper left", fontsize=8, ncol=2, framealpha=0.9)
    ax2.xaxis.set_major_locator(mdates.YearLocator(2))
    ax2.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
    fig.tight_layout()
    fig.savefig(CHART_FILE, dpi=150)
    plt.close(fig)

    result = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "range": {"start": start_str, "end": end_str, "points": len(out)},
        "erp_pct": round(float(latest["erp"]), 2),
        "erp_prev_pct": round(float(prev["erp"]), 2),
        "erp_change_pp": round(float(latest["erp"] - prev["erp"]), 2),
        "erp_median_pct": round(median_erp, 2),
        "expected_return_pct": round(float(latest["expected_return"]), 2),
        "us_10y_pct": round(float(latest["tbond"]), 2),
        "sp500_level": round(float(latest["spx"]), 2),
        "source": "Damodaran implied ERP by month (NYU Stern)",
        "chart_file": CHART_FILE,
    }
    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(f"[ERP] {start_str}~{end_str} | ERP={latest['erp']:.2f} median={median_erp:.2f}")


if __name__ == "__main__":
    main()
