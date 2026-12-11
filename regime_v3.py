"""레짐 축별 상대변화 계산 v3

v2 대비 변경점
1) 3개월·6개월 기준일을 '가장 가까운 월말 종가'로 고정 (주간 비교 안정화)
2) 금리 보조 패널 추가: 2년·10년·30년, 10년 실질금리, 10년 BE, 2s10s, 10s30s,
   곡선 변화 자동 분류(베어/불 스티프닝/플래트닝), 달러지수 변화
3) 신용 스프레드 패널 추가: HY OAS, IG OAS, HY−IG (기간별 bp 변화, 확대(+) = 위험회피)

사용법(Colab): 이 파일 내용을 셀에 붙여넣고 실행 → 출력 전체를 채팅에 붙여주세요.
"""
import json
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
    import yfinance as yf
    tickers = sorted({t for _, a, b, _ in PAIRS for t in (a, b)})
    raw = yf.download(tickers, period="2y", auto_adjust=USE_TOTAL_RETURN, progress=False)["Close"]
    # 미국 증시가 열린 날(SPY 종가가 있는 날)만 사용 (일요일 선물 행 제거)
    return raw.loc[raw["SPY"].notna()].ffill().dropna()


def load_dollar(index):
    import yfinance as yf
    s = yf.download("DX-Y.NYB", period="2y", auto_adjust=False, progress=False)["Close"]
    if isinstance(s, pd.DataFrame):
        s = s.iloc[:, 0]
    return s.reindex(index, method="ffill")


def load_rates():
    ids = list(RATE_IDS.values())
    url = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=" + ",".join(ids) + "&cosd=2024-12-01"
    df = pd.read_csv(url, index_col=0, parse_dates=True)
    df = df.apply(pd.to_numeric, errors="coerce")
    df = df.rename(columns={v: k for k, v in RATE_IDS.items()})
    return df.ffill().dropna()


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
            c = r.index[-2]  # 금리 자체의 직전 거래일 (FRED가 하루 늦어도 1일 변화가 0으로 나오지 않게)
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
    df = df[df.index.dayofweek < 5]  # 월말 주말 관측 제외
    return df.ffill().dropna()


def classify_credit(d_hy, d_ig, thr):
    """HY·IG 스프레드 변화(bp)로 확대의 성격을 분류 (확대 = 위험회피)"""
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
            c = r.index[-2]  # OAS 자체의 직전 관측일 (FRED가 하루 늦어도 정확)
        b
