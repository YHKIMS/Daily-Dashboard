"""코스피·코스닥 지수와 20일 ADR(등락비율) 차트 생성 스크립트.

데이터 출처:
- 지수 일별 종가: 네이버 금융 모바일 API (m.stock.naver.com)
- 20일 ADR 시계열: ADR 지표 사이트 (http://adrinfo.kr/chart)

출력 파일:
- kospi_kosdaq_adr.png
- kospi_kosdaq_adr_latest.json
"""

from __future__ import annotations

import json
import statistics
import re
import subprocess
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.font_manager as fm
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle

START_DATE = "2025-01-01"
OUT_PNG = Path("kospi_kosdaq_adr.png")
OUT_JSON = Path("kospi_kosdaq_adr_latest.json")

KST = timezone(timedelta(hours=9))
UA = {
    "User-Agent": (
        "Mozilla/5.0 (compatible; Google-Agent; "
        "+https://developers.google.com/crawling/docs/crawlers-fetchers/google-agent)"
    )
}

NAVY = "#14213d"
NAVY_LIGHT = "#243b67"
BG = "#f8fafc"
CARD_BG = "#ffffff"
GRID = "#e2e8f0"
TEXT = "#0f172a"
MUTED = "#64748b"
KOSPI_COLOR = "#1d4ed8"
KOSDAQ_COLOR = "#0f766e"
ADR_COLOR = "#b45309"
OVERHEAT = "#dc2626"
OVERSOLD = "#2563eb"


def configure_korean_font() -> str:
    """설치된 한글 폰트(.ttc 포함)를 matplotlib에 등록하고 기본 폰트로 설정한다."""
    preferred_paths = [
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/nanum/NanumGothic.ttf",
        "/usr/share/fonts/truetype/nanum/NanumBarunGothic.ttf",
    ]
    bold_paths = [
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf",
    ]
    for path in bold_paths:
        if Path(path).exists():
            fm.fontManager.addfont(path)

    for path in preferred_paths:
        if Path(path).exists():
            fm.fontManager.addfont(path)
            name = fm.FontProperties(fname=path).get_name()
            plt.rcParams["font.family"] = name
            plt.rcParams["axes.unicode_minus"] = False
            return name

    # fc-match 폴백 (Ubuntu GitHub Actions 환경 포함)
    try:
        out = subprocess.check_output(
            ["fc-match", ":lang=ko", "-f", "%{file}"], text=True
        ).strip()
        if out and Path(out).exists():
            fm.fontManager.addfont(out)
            name = fm.FontProperties(fname=out).get_name()
            plt.rcParams["font.family"] = name
            plt.rcParams["axes.unicode_minus"] = False
            return name
    except Exception:
        pass

    candidates = [
        "Noto Sans CJK KR",
        "Noto Sans KR",
        "NanumGothic",
        "Malgun Gothic",
        "AppleGothic",
    ]
    installed = {f.name for f in fm.fontManager.ttflist}
    chosen = next((name for name in candidates if name in installed), "DejaVu Sans")
    plt.rcParams["font.family"] = chosen
    plt.rcParams["axes.unicode_minus"] = False
    return chosen


def fetch_text(url: str, timeout: int = 25) -> str:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def fetch_naver_index(code: str, start_date: str = START_DATE, max_pages: int = 20) -> list[tuple[str, float]]:
    """네이버 금융 모바일 API에서 일별 종가를 수집한다."""
    rows: dict[str, float] = {}
    for page in range(1, max_pages + 1):
        url = f"https://m.stock.naver.com/api/index/{code}/price?pageSize=60&page={page}"
        data = json.loads(fetch_text(url))
        if not data:
            break
        stop = False
        for item in data:
            dt = item["localTradedAt"][:10]
            if dt < start_date:
                stop = True
                continue
            rows[dt] = float(str(item["closePrice"]).replace(",", ""))
        if stop:
            break
    return sorted(rows.items())


def fetch_adrinfo_series(start_date: str = START_DATE) -> dict[str, list[tuple[str, float]]]:
    """adrinfo.kr/chart HTML에 내장된 KOSPI/KOSDAQ 20일 ADR 시계열을 파싱한다."""
    html = fetch_text("http://adrinfo.kr/chart", timeout=25)
    result: dict[str, list[tuple[str, float]]] = {}
    for market, var_name in [("KOSPI", "kospi_adr"), ("KOSDAQ", "kosdaq_adr")]:
        match = re.search(rf"const\s+{var_name}\s*=\s*(\[.*?\])\s*;", html, re.S)
        if not match:
            raise RuntimeError(f"adrinfo.kr 응답에서 {var_name} 데이터를 찾지 못했습니다.")
        cleaned = re.sub(r",\s*\]", "]", match.group(1))
        raw = json.loads(cleaned)
        series = []
        for ts_ms, val in raw:
            if val is None:
                continue
            dt = datetime.fromtimestamp(ts_ms / 1000.0, tz=KST).strftime("%Y-%m-%d")
            if dt >= start_date:
                series.append((dt, float(val)))
        result[market] = sorted(dict(series).items())
    return result


def adr_status(val: float) -> tuple[str, str]:
    if val >= 120:
        return "과열권 (≥120)", OVERHEAT
    if val <= 75:
        return "침체권 (≤75)", OVERSOLD
    return "중립권", MUTED


def plot_dashboard(
    idx_data: dict[str, list[tuple[str, float]]],
    adr_data: dict[str, list[tuple[str, float]]],
    out_png: Path = OUT_PNG,
) -> None:
    fig = plt.figure(figsize=(13.6, 8.2), dpi=160, facecolor=BG)

    # 다크 네이비 상단 헤더 바
    header_height = 0.115
    fig.patches.append(
        Rectangle(
            (0, 1 - header_height),
            1,
            header_height,
            transform=fig.transFigure,
            facecolor=NAVY,
            edgecolor="none",
            zorder=0,
        )
    )
    fig.patches.append(
        Rectangle(
            (0, 1 - header_height),
            1,
            0.004,
            transform=fig.transFigure,
            facecolor="#f59e0b",
            edgecolor="none",
            zorder=1,
        )
    )

    latest_date = max(
        idx_data["KOSPI"][-1][0],
        idx_data["KOSDAQ"][-1][0],
        adr_data["KOSPI"][-1][0],
        adr_data["KOSDAQ"][-1][0],
    )
    first_date = min(idx_data["KOSPI"][0][0], adr_data["KOSPI"][0][0])

    fig.text(
        0.032, 0.948,
        "코스피·코스닥과 20일 ADR",
        color="#ffffff", fontsize=19, fontweight="bold", va="center",
    )
    fig.text(
        0.032, 0.908,
        f"기간: {first_date} ~ {latest_date}  |  20일 ADR 기준선: 과열 120 · 중립 100 · 침체 75",
        color="#cbd5e1", fontsize=10.5, va="center",
    )

    k_idx = idx_data["KOSPI"][-1][1]
    kq_idx = idx_data["KOSDAQ"][-1][1]
    k_adr = adr_data["KOSPI"][-1][1]
    kq_adr = adr_data["KOSDAQ"][-1][1]
    fig.text(
        0.968, 0.935,
        f"KOSPI {k_idx:,.2f}  |  ADR {k_adr:.2f}\nKOSDAQ {kq_idx:,.2f}  |  ADR {kq_adr:.2f}",
        color="#f8fafc", fontsize=10.2, ha="right", va="center",
        linespacing=1.45,
        bbox=dict(boxstyle="round,pad=0.45", facecolor=NAVY_LIGHT, edgecolor="#3b5384", lw=0.8),
    )

    gs = fig.add_gridspec(
        2, 2,
        left=0.058, right=0.965, top=0.842, bottom=0.095,
        hspace=0.22, wspace=0.16,
        height_ratios=[1.15, 1.0],
    )

    configs = [
        ("KOSPI", "코스피 (KOSPI)", KOSPI_COLOR, 0),
        ("KOSDAQ", "코스닥 (KOSDAQ)", KOSDAQ_COLOR, 1),
    ]

    for market, label, line_color, col in configs:
        # 상단: 지수 종가
        ax_top = fig.add_subplot(gs[0, col], facecolor=CARD_BG)
        i_dates = [datetime.strptime(d, "%Y-%m-%d") for d, _ in idx_data[market]]
        i_vals = [v for _, v in idx_data[market]]
        ax_top.plot(i_dates, i_vals, color=line_color, lw=1.9, label="종가")
        ax_top.fill_between(i_dates, i_vals, min(i_vals) * 0.985, color=line_color, alpha=0.07)
        ax_top.scatter([i_dates[-1]], [i_vals[-1]], color=line_color, s=28, zorder=5)
        ax_top.annotate(
            f"{i_vals[-1]:,.2f}",
            xy=(i_dates[-1], i_vals[-1]),
            xytext=(8, 0), textcoords="offset points",
            ha="left", va="center", fontsize=9.2, fontweight="bold", color=line_color,
            bbox=dict(boxstyle="round,pad=0.22", facecolor="#ffffff", edgecolor=line_color, lw=0.8, alpha=0.95),
        )
        ax_top.set_title(f"{label} 일별 종가", loc="left", fontsize=12, fontweight="bold", color=TEXT, pad=8)
        ax_top.tick_params(axis="x", labelbottom=False)
        ax_top.tick_params(axis="y", labelsize=9, colors=MUTED)
        ax_top.yaxis.set_major_formatter(plt.FuncFormatter(lambda y, _: f"{y:,.0f}"))
        ax_top.grid(color=GRID, lw=0.7, alpha=0.9)
        for spine in ["top", "right"]:
            ax_top.spines[spine].set_visible(False)
        for spine in ["left", "bottom"]:
            ax_top.spines[spine].set_color("#cbd5e1")
        ax_top.set_xlim(i_dates[0] - timedelta(days=8), i_dates[-1] + timedelta(days=105))

        # 하단: 20일 ADR
        ax_bot = fig.add_subplot(gs[1, col], facecolor=CARD_BG, sharex=ax_top)
        a_dates = [datetime.strptime(d, "%Y-%m-%d") for d, _ in adr_data[market]]
        a_vals = [v for _, v in adr_data[market]]
        ymin = min(55, min(a_vals) - 6)
        ymax = max(145, max(a_vals) + 10)
        ax_bot.axhspan(120, ymax, color=OVERHEAT, alpha=0.08, zorder=0)
        ax_bot.axhspan(ymin, 75, color=OVERSOLD, alpha=0.08, zorder=0)
        ax_bot.axhline(120, color=OVERHEAT, ls="--", lw=1.0, alpha=0.8)
        ax_bot.axhline(100, color="#94a3b8", ls=":", lw=1.0)
        ax_bot.axhline(75, color=OVERSOLD, ls="--", lw=1.0, alpha=0.8)

        ax_bot.plot(a_dates, a_vals, color=ADR_COLOR, lw=1.8)
        ax_bot.scatter([a_dates[-1]], [a_vals[-1]], color=ADR_COLOR, s=28, zorder=5)
        status_txt, status_col = adr_status(a_vals[-1])
        pct = 100.0 * sum(1 for v in a_vals if v <= a_vals[-1]) / len(a_vals)
        ax_bot.annotate(
            f"{a_vals[-1]:.2f} (상위 {100-pct:.0f}%)\n{status_txt}",
            xy=(a_dates[-1], a_vals[-1]),
            xytext=(8, 0), textcoords="offset points",
            ha="left", va="center", fontsize=8.2, fontweight="bold", color=status_col,
            linespacing=1.25,
            bbox=dict(boxstyle="round,pad=0.22", facecolor="#ffffff", edgecolor=status_col, lw=0.8, alpha=0.95),
        )
        ax_bot.text(a_dates[0], 122.0, "과열 120", fontsize=7.8, color=OVERHEAT, va="bottom",
                    bbox=dict(boxstyle="square,pad=0.08", facecolor=CARD_BG, edgecolor="none", alpha=0.78))
        ax_bot.text(a_dates[0], 73.0, "침체 75", fontsize=7.8, color=OVERSOLD, va="top",
                    bbox=dict(boxstyle="square,pad=0.08", facecolor=CARD_BG, edgecolor="none", alpha=0.78))

        med_val = statistics.median(a_vals)
        hi_i = a_vals.index(max(a_vals)); lo_i = a_vals.index(min(a_vals))
        ax_bot.axhline(med_val, color="#7c3aed", ls="-.", lw=1.1, alpha=0.85)
        ax_bot.text(a_dates[0], med_val + 1.2, f"중위값 {med_val:.1f}", fontsize=7.8, color="#7c3aed", va="bottom",
                    bbox=dict(boxstyle="square,pad=0.08", facecolor=CARD_BG, edgecolor="none", alpha=0.78))
        ax_bot.scatter([a_dates[hi_i], a_dates[lo_i]], [a_vals[hi_i], a_vals[lo_i]], color=[OVERHEAT, OVERSOLD], s=34, zorder=6)
        ax_bot.annotate(f"최고 {a_vals[hi_i]:.1f}\n{a_dates[hi_i].strftime('%y-%m-%d')}", xy=(a_dates[hi_i], a_vals[hi_i]),
                        xytext=(0, 9), textcoords="offset points", ha="center", va="bottom", fontsize=7.6, fontweight="bold", color=OVERHEAT,
                        bbox=dict(boxstyle="round,pad=0.18", facecolor="#ffffff", edgecolor=OVERHEAT, lw=0.7, alpha=0.95))
        ax_bot.annotate(f"최저 {a_vals[lo_i]:.1f}\n{a_dates[lo_i].strftime('%y-%m-%d')}", xy=(a_dates[lo_i], a_vals[lo_i]),
                        xytext=(0, -9), textcoords="offset points", ha="center", va="top", fontsize=7.6, fontweight="bold", color=OVERSOLD,
                        bbox=dict(boxstyle="round,pad=0.18", facecolor="#ffffff", edgecolor=OVERSOLD, lw=0.7, alpha=0.95))
        # 주요 피크 표시 (전후 30거래일 내 최고 & 105 이상, 간격 45일 이상)
        peaks = []
        for i in range(len(a_vals)):
            lo, hi = max(0, i - 30), min(len(a_vals), i + 31)
            if a_vals[i] >= 105 and a_vals[i] == max(a_vals[lo:hi]):
                if peaks and (a_dates[i] - a_dates[peaks[-1]]).days < 45:
                    if a_vals[i] > a_vals[peaks[-1]]:
                        peaks[-1] = i
                else:
                    peaks.append(i)
        for i in peaks:
            if i in (hi_i, len(a_vals) - 1):
                continue
            ax_bot.scatter([a_dates[i]], [a_vals[i]], color=ADR_COLOR, s=16, zorder=5)
            ax_bot.annotate(f"{a_vals[i]:.0f}\n{a_dates[i].strftime('%y-%m-%d')}", xy=(a_dates[i], a_vals[i]),
                            xytext=(0, 6), textcoords="offset points", ha="center", va="bottom", fontsize=6.4, color=ADR_COLOR,
                            bbox=dict(boxstyle="round,pad=0.12", facecolor="#ffffff", edgecolor="#d6b48a", lw=0.5, alpha=0.9))
        ax_bot.set_ylim(ymin, ymax)
        ax_bot.set_title(f"{label} 20일 ADR (%)", loc="left", fontsize=11.5, fontweight="bold", color=TEXT, pad=7)
        ax_bot.xaxis.set_major_locator(mdates.MonthLocator(interval=3))
        ax_bot.xaxis.set_major_formatter(mdates.DateFormatter("%y.%m"))
        ax_bot.tick_params(axis="both", labelsize=9, colors=MUTED)
        ax_bot.grid(color=GRID, lw=0.7, alpha=0.9)
        for spine in ["top", "right"]:
            ax_bot.spines[spine].set_visible(False)
        for spine in ["left", "bottom"]:
            ax_bot.spines[spine].set_color("#cbd5e1")

    fig.text(
        0.032, 0.028,
        "출처: 네이버 금융(KOSPI·KOSDAQ 일별 종가), adrinfo.kr/chart(20일 ADR)  |  자동 갱신: 평일 16:30 KST",
        color=MUTED, fontsize=8.6, va="center",
    )
    fig.text(
        0.968, 0.028,
        f"생성: {datetime.now(KST).strftime('%Y-%m-%d %H:%M KST')}",
        color=MUTED, fontsize=8.6, ha="right", va="center",
    )

    fig.savefig(out_png, dpi=160, facecolor=BG)
    plt.close(fig)


def main() -> None:
    font_used = configure_korean_font()
    idx_data = {
        "KOSPI": fetch_naver_index("KOSPI", START_DATE),
        "KOSDAQ": fetch_naver_index("KOSDAQ", START_DATE),
    }
    adr_data = fetch_adrinfo_series(START_DATE)
    plot_dashboard(idx_data, adr_data, OUT_PNG)

    summary = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "range": {"start": START_DATE, "end": adr_data["KOSPI"][-1][0]},
        "font": font_used,
        "chart_file": OUT_PNG.name,
        "markets": {},
    }
    for market in ["KOSPI", "KOSDAQ"]:
        adr_val = adr_data[market][-1][1]
        status_txt, _ = adr_status(adr_val)
        summary["markets"][market] = {
            "index_date": idx_data[market][-1][0],
            "index": round(idx_data[market][-1][1], 2),
            "adr_date": adr_data[market][-1][0],
            "adr_20d": round(adr_val, 2),
            "status": status_txt,
            "adr_percentile": round(100.0 * sum(1 for _, v in adr_data[market] if v <= adr_val) / len(adr_data[market]), 1),
            "adr_median": round(statistics.median([v for _, v in adr_data[market]]), 2),
            "adr_high": {"date": max(adr_data[market], key=lambda x: x[1])[0], "value": round(max(v for _, v in adr_data[market]), 2)},
            "adr_low": {"date": min(adr_data[market], key=lambda x: x[1])[0], "value": round(min(v for _, v in adr_data[market]), 2)},
        }
    OUT_JSON.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
