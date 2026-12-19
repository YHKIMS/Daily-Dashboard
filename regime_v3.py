"""레짐 축별 상대변화 계산 v3

v2 대비 변경점
1) 3개월·6개월 기준일을 '가장 가까운 월말 종가'로 고정 (주간 비교 안정화)
2) 금리 보조 패널 추가: 2년·10년·30년, 10년 실질금리, 10년 BE, 2s10s, 10s30s,
   곡선 변화 자동 분류(베어/불 스티프닝/플래트닝), 달러지수 변화
3) 신용 스프레드 패널 추가: HY OAS, IG OAS, HY−IG (기간별 bp 변화, 확대(+) = 위험회피)
"""
import io
import json
import os
import re
from contextlib import redirect_stdout
import pandas as pd

# 종가(가격수익률) 기준이면 False, 배당 포함 총수익률이면 True
USE_TOTAL_RETURN = False

# (이름, 앞 자산, 뒤 자산, 방식)  방식: "diff" = 수익률 차이(%p), "ratio" = 비율의 변화율(%)
PAIRS = [
    ("금/은 ratio", "GC=F", "SI=F", "ratio"),
    ("EDV−SHY", "EDV", "SHY", "diff"),
    ("SOXX−IGV", "SOXX", "IGV", "diff"),
    ("SPY−RSP", "SPY", "RSP", "diff"),
    ("IWM−SPY", "IWM", "SPY", "diff"),
    ("XLY−XLP", "XLY", "XLP", "diff"),
    ("HYG−LQD", "HYG", "LQD", "diff"),
    ("XLF−XLU", "XLF", "XLU", "diff"),
    ("EEM−SPY", "EEM", "SPY", "diff"),
    ("XLI−XLV", "XLI", "XLV", "diff"),
]

# FRED 시리즈: 표시 이름 → 시리즈 ID
RATE_IDS = {"2년": "DGS2", "10년": "DGS10", "30년": "DGS30", "10년 실질": "DFII10"}
CURVE_THRESHOLD_BP = 3  # 곡선 기울기 변화가 이 값 미만이면 '평행'으로 분류

# FRED 신용 스프레드(ICE BofA OAS, 단위 %): 표시 이름 → 시리즈 ID
OAS_IDS = {"HY OAS": "BAMLH0A0HYM2", "IG OAS": "BAMLC0A0CM"}
CREDIT_THRESHOLD_BP = {"어제": 5, "1주": 10}  # HY 변화 임계값(bp), 그 외 기간은 25
CREDIT_DEFAULT_THRESHOLD_BP = 25
IG_THRESHOLD_RATIO = 0.4  # IG는 변동폭이 작아 HY 임계값의 40%를 사용


# ---------- 데이터 로딩 ----------
def load_prices():
    import time
    import yfinance as yf
    tickers = sorted({t for _, a, b, _ in PAIRS for t in (a, b)})
    raw = yf.download(tickers, period="2y", auto_adjust=USE_TOTAL_RETURN, progress=False)["Close"]
    # 야후가 일부 티커를 빠뜨리거나 최신일을 늦게 주는 경우가 있어 개별 재시도
    for _ in range(3):
        last = raw.index.max()
        missing = [t for t in tickers if t not in raw or raw[t].dropna().empty or raw[t].last_valid_index() < last or t == "SPY"]
        if not [t for t in missing if t != "SPY"] and _ > 0:
            break
        time.sleep(5)
        for t in missing:
            try:
                s = yf.download(t, period="2y", auto_adjust=USE_TOTAL_RETURN, progress=False)["Close"]
                if isinstance(s, pd.DataFrame):
                    s = s.iloc[:, 0]
                raw[t] = s.reindex(raw.index.union(s.index)).sort_index()
                raw = raw.sort_index()
            except Exception:
                pass
    # 미국 증시가 열린 날(SPY 종가가 있는 날)만 사용 (일요일 선물 행 제거)
    return raw.loc[raw["SPY"].notna()].ffill()


def load_dollar(index):
    import yfinance as yf
    s = yf.download("DX-Y.NYB", period="2y", auto_adjust=False, progress=False)["Close"]
    if isinstance(s, pd.DataFrame):
        s = s.iloc[:, 0]
    return s.reindex(index, method="ffill")


def load_treasury_latest():
    """미 재무부 일별 금리(당일 발표분). FRED보다 하루 빠르다."""
    import urllib.request
    import xml.etree.ElementTree as ET
    
    def fetch(url, fields):
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        root = ET.fromstring(urllib.request.urlopen(req, timeout=30).read())
        rows = {}
        for entry in root.iter():
            if not entry.tag.endswith("entry"):
                continue
            vals = {}
            for el in entry.iter():
                tag = el.tag.rsplit("}", 1)[-1]
                if tag in fields and el.text:
                    vals[tag] = el.text.strip()
            if "NEW_DATE" in vals:
                rows[pd.Timestamp(vals.pop("NEW_DATE"))] = vals
        return rows
    
    nominal = fetch(
        "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml?data=daily_treasury_yield_curve&field_tdr_date_value_month=" + pd.Timestamp.today().strftime("%Y%m"),
        {"NEW_DATE", "BC_2YEAR", "BC_10YEAR", "BC_30YEAR"},
    )
    real = fetch(
        "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml?data=daily_treasury_real_yield_curve&field_tdr_date_value_month=" + pd.Timestamp.today().strftime("%Y%m"),
        {"NEW_DATE", "TC_10YEAR"},
    )
    data = {}
    for date, v in nominal.items():
        if date in real and "TC_10YEAR" in real[date]:
            data[date] = {
                "2년": float(v["BC_2YEAR"]),
                "10년": float(v["BC_10YEAR"]),
                "30년": float(v["BC_30YEAR"]),
                "10년 실질": float(real[date]["TC_10YEAR"]),
            }
    return pd.DataFrame.from_dict(data, orient="index").sort_index()
    
    
def load_rates():
    ids = list(RATE_IDS.values())
    url = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=" + ",".join(ids) + "&cosd=2024-12-01"
    df = pd.read_csv(url, index_col=0, parse_dates=True)
    df = df.apply(pd.to_numeric, errors="coerce")
    df = df.rename(columns={v: k for k, v in RATE_IDS.items()})
    df = df.ffill().dropna()
    try:
        latest = load_treasury_latest()
        df = pd.concat([df, latest]).sort_index()
        df = df[~df.index.duplicated(keep="last")]
    except Exception:
        pass
    return df


# ---------- 기준일 ----------
def month_end_cutoff(last_date, months):
    """(최신일 − N개월)에 가장 가까운 달력상 월말 날짜"""
    t = last_date - pd.DateOffset(months=months)
    prev_me = t.replace(day=1) - pd.Timedelta(days=1)
    this_me = t + pd.offsets.MonthEnd(0)
    return prev_me if (t - prev_me) <= (this_me - t) else this_me


def period_cutoffs(px):
    last = px.index[-1]
    return [
        ("연초 대비", pd.Timestamp(year=last.year - 1, month=12, day=31)),
        ("6개월", month_end_cutoff(last, 6)),
        ("3개월", month_end_cutoff(last, 3)),
        ("1주", last - pd.Timedelta(days=7)),
        ("어제", px.index[-2]),  # 최신 거래일 vs 직전 거래일
    ]


def row_at(df, cutoff):
    return df.loc[:cutoff].iloc[-1]


# ---------- 레짐 쌍 계산 ----------
def measure(a, b, mode, last, base):
    if mode == "ratio":
        return ((last[a] / last[b]) / (base[a] / base[b]) - 1) * 100
    return ((last[a] / base[a] - 1) - (last[b] / base[b] - 1)) * 100


def compute_rows(px, cutoffs):
    last = px.iloc[-1]
    bases = [row_at(px, c) for _, c in cutoffs]
    return [
        (name, [round(measure(a, b, mode, last, base), 1) + 0.0 for base in bases])
        for name, a, b, mode in PAIRS
    ]


# ---------- 금리 ----------
def classify(d_short, d_long):
    """단기·장기 금리 변화(bp)로 곡선 이동 분류"""
    if abs(d_short) < 2 and abs(d_long) < 2:
        return "보합"
    spread = d_long - d_short
    if d_short * d_long < 0:  # 방향이 서로 다름
        return "스티프닝(단기↓·장기↑)" if d_long > d_short else "플래트닝(단기↑·장기↓)"
    avg = (d_short + d_long) / 2
    if abs(spread) < CURVE_THRESHOLD_BP:
        return "평행 상승" if avg > 0 else "평행 하락"
    shape = "스티프닝" if spread > 0 else "플래트닝"
    return ("베어 " if avg > 0 else "불 ") + shape


def rate_levels(row):
    return {
        "2년": row["2년"],
        "10년": row["10년"],
        "30년": row["30년"],
        "10년 실질": row["10년 실질"],
        "10년 BE": row["10년"] - row["10년 실질"],
        "2s10s(bp)": (row["10년"] - row["2년"]) * 100,
        "10s30s(bp)": (row["30년"] - row["10년"]) * 100,
    }


def compute_rates(rates, last_date, cutoffs):
    r = rates.loc[:last_date]
    last_row, rates_date = r.iloc[-1], r.index[-1]
    now = rate_levels(last_row)
    keys = list(now.keys())
    changes = {k: [] for k in keys}
    cls = {"2s10s": [], "10s30s": []}
    for label, c in cutoffs:
        if label == "어제":
            c = r.index[-2]
        b_row = row_at(r, c)
        before = rate_levels(b_row)
        for k in keys:
            diff = now[k] - before[k]
            changes[k].append(int(round(diff if "bp" in k else diff * 100)))
        d2, d10, d30 = ((last_row[k] - b_row[k]) * 100 for k in ("2년", "10년", "30년"))
        cls["2s10s"].append(classify(d2, d10))
        cls["10s30s"].append(classify(d10, d30))
    return rates_date, now, changes, cls


# ---------- 신용 스프레드 (OAS) ----------
def load_oas():
    ids = list(OAS_IDS.values())
    url = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=" + ",".join(ids) + "&cosd=2024-12-01"
    df = pd.read_csv(url, index_col=0, parse_dates=True)
    df = df.apply(pd.to_numeric, errors="coerce")
    df = df.rename(columns={v: k for k, v in OAS_IDS.items()})
    df = df[df.index.dayofweek < 5]
    return df.ffill().dropna()


def classify_credit(d_hy, d_ig, thr):
    ig_thr = max(1, round(thr * IG_THRESHOLD_RATIO))
    hy_up, hy_dn = d_hy >= thr, d_hy <= -thr
    ig_up, ig_dn = d_ig >= ig_thr, d_ig <= -ig_thr
    if hy_up:
        return "전반적 확대" if ig_up else "HY 특이 확대"
    if hy_dn:
        return "동반 축소" if ig_dn else "HY 특이 축소"
    if ig_up:
        return "IG 주도 확대"
    if ig_dn:
        return "IG 축소"
    return "보합"


def credit_levels(row):
    return {
        "HY OAS": row["HY OAS"],
        "IG OAS": row["IG OAS"],
        "HY−IG(bp)": (row["HY OAS"] - row["IG OAS"]) * 100,
    }


def compute_credit(oas, last_date, cutoffs):
    r = oas.loc[:last_date]
    last_row, credit_date = r.iloc[-1], r.index[-1]
    now = credit_levels(last_row)
    changes = {k: [] for k in now}
    cls = []
    for label, c in cutoffs:
        if label == "어제":
            c = r.index[-2]
        b_row = row_at(r, c)
        before = credit_levels(b_row)
        for k in now:
            diff = now[k] - before[k]
            changes[k].append(int(round(diff if "bp" in k else diff * 100)))
        d_hy = (last_row["HY OAS"] - b_row["HY OAS"]) * 100
        d_ig = (last_row["IG OAS"] - b_row["IG OAS"]) * 100
        thr = CREDIT_THRESHOLD_BP.get(label, CREDIT_DEFAULT_THRESHOLD_BP)
        cls.append(classify_credit(d_hy, d_ig, thr))
    return credit_date, now, changes, cls


# ---------- 출력 ----------
def js(x):
    return json.dumps(x, ensure_ascii=False)


def num(v):
       return "null" if v != v else str(v)
   

def previous_consts(names):
    """조회 실패 시 기존 index.html에 있던 패널 상수를 그대로 재사용한다."""
    try:
        html = open("index.html", encoding="utf-8").read()
    except OSError:
        return []
    out = []
    for name in names:
        m = re.search(rf"^const {name} = .*?;\s*$", html, re.MULTILINE | re.DOTALL)
        m2 = re.search(rf"^const {name} = \[.*?^\];", html, re.MULTILINE | re.DOTALL)
        cand = [x for x in (m, m2) if x]
        if cand:
            out.append(min(cand, key=lambda x: x.start()).group(0).strip())
    return out


def build_js_block(px, cutoffs, periods, base_dates, rows):
    last_date = px.index[-1]
    lines = [
        f'const ASOF = "{last_date:%Y-%m-%d}";',
        f"const PERIODS = {js(periods)};",
        f"const BASES = {js(base_dates)};",
        "const ROWS = [",
    ]
    for i, (n, vals) in enumerate(rows):
        lines.append(f'  ["{n}", ' + ", ".join(num(v) for v in vals) + "]" + ("," if i < len(rows) - 1 else ""))
    lines.append("];")

    try:
        rates = load_rates()
        rates_date, now, changes, cls = compute_rates(rates, rates.index[-1], cutoffs)
        lines.append(f'\nconst RATES_ASOF = "{rates_date:%Y-%m-%d}";')
        lines.append("const RATE_LEVELS = [")
        for i, (k, v) in enumerate(now.items()):
            val = round(v) if "bp" in k else round(v, 2)
            lines.append(f'  [{js(k)}, {val}]' + ("," if i < len(now) - 1 else ""))
        lines.append("];")
        lines.append("const RATE_ROWS = [  // 기간별 변화(bp), 어제 열은 금리 자체의 직전 거래일 대비")
        for i, (k, vals) in enumerate(changes.items()):
            lines.append(f'  [{js(k)}, ' + ", ".join(num(v) for v in vals) + "]" + ("," if i < len(changes) - 1 else ""))
        lines.append("];")
        lines.append(f"const CURVE_CLASS = {js(cls)};")
    except Exception as e:
        prev = previous_consts(["RATES_ASOF", "RATE_LEVELS", "RATE_ROWS", "CURVE_CLASS"])
        lines.extend(prev)
        lines.append(f"// 금리 조회 실패, 이전 패널 유지: {e}")

    try:
        oas = load_oas()
        credit_date, now_c, changes_c, cls_c = compute_credit(oas, last_date, cutoffs)
        lines.append(f'\nconst CREDIT_ASOF = "{credit_date:%Y-%m-%d}";')
        lines.append("const CREDIT_LEVELS = [")
        for i, (k, v) in enumerate(now_c.items()):
            val = round(v) if "bp" in k else round(v, 2)
            lines.append(f'  [{js(k)}, {val}]' + ("," if i < len(now_c) - 1 else ""))
        lines.append("];")
        lines.append("const CREDIT_ROWS = [  // 기간별 변화(bp), 스프레드 확대(+) = 위험회피")
        for i, (k, vals) in enumerate(changes_c.items()):
            lines.append(f'  [{js(k)}, ' + ", ".join(num(v) for v in vals) + "]" + ("," if i < len(changes_c) - 1 else ""))
        lines.append("];")
        lines.append(f"const CREDIT_CLASS = {js(cls_c)};")
    except Exception as e:
        prev = previous_consts(["CREDIT_ASOF", "CREDIT_LEVELS", "CREDIT_ROWS", "CREDIT_CLASS"])
        lines.extend(prev)
        lines.append(f"// 신용 조회 실패, 이전 패널 유지: {e}")

    try:
        dxy = load_dollar(px.index)
        dollar = [round((dxy.iloc[-1] / dxy.loc[:c].iloc[-1] - 1) * 100, 1) for _, c in cutoffs]
        lines.append(f"const DOLLAR = {js(dollar)};  // 달러지수(DXY) 기간별 변화(%)")
    except Exception as e:
        lines.extend(previous_consts(["DOLLAR"]))
        lines.append(f"// 달러지수 조회 실패, 이전 값 유지: {e}")

    return "\n".join(lines)


def update_index_html(js_block):
    if not os.path.exists("index.html"):
        return
    with open("index.html", "r", encoding="utf-8") as f:
        html = f.read()
    pattern = re.compile(
        r"/\* ===== 매주 이 블록만 수정하세요 ===== \*/.*?/\* ==================================== \*/",
        re.DOTALL,
    )
    replacement = (
        "/* ===== 매주 이 블록만 수정하세요 ===== */\n"
        + js_block
        + "\n/* ==================================== */"
    )
    new_html, count = pattern.subn(replacement, html, count=1)
    if count > 0:
        with open("index.html", "w", encoding="utf-8") as f:
            f.write(new_html)


def main():
    px = load_prices()
    last_date = px.index[-1]
    cutoffs = period_cutoffs(px)
    periods = [p for p, _ in cutoffs]
    base_dates = [row_at(px, c).name.strftime("%Y-%m-%d") for _, c in cutoffs]
    rows = compute_rows(px, cutoffs)

    js_block = build_js_block(px, cutoffs, periods, base_dates, rows)
    update_index_html(js_block)

    print(js_block)
    print("\n--- 근거 (기준 날짜) ---")
    print(f"최신 거래일: {last_date:%Y-%m-%d}")
    for p, d in zip(periods, base_dates):
        print(f"{p} 기준일: {d}")
    print("3·6개월 기준: (최신일 − N개월)에 가장 가까운 월말 종가")
    print("출처: Yahoo Finance(yfinance), 배당 " + ("포함" if USE_TOTAL_RETURN else "제외") + " 종가 / 금리·신용: FRED")
    print("신용 분류 임계값(HY, bp): 어제 5 / 1주 10 / 그 외 25, IG는 HY의 40%, 확대(+) = 위험회피")


if __name__ == "__main__":
    os.makedirs("output", exist_ok=True)
    buf = io.StringIO()
    with redirect_stdout(buf):
        main()
    text = buf.getvalue()
    with open("output/latest_regime.txt", "w", encoding="utf-8") as f:
        f.write(text)
    print(text)
