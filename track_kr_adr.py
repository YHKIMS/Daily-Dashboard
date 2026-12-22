"""KOSPI/KOSDAQ index + 20-day ADR (advance-decline ratio).

Index history: Naver Finance mobile API.
Breadth: Naver marketValue list (stocks only, ETF/ETN excluded),
accumulated daily into kr_adr_history.json. ADR needs 20 trading days;
until then adr_pct is null and the chart shows index only for ADR panel.
"""
import collections, concurrent.futures, json, os, urllib.request
from datetime import datetime, timezone

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HIST = "kr_adr_history.json"
OUT_JSON = "kr_adr_latest.json"
OUT_PNG = "kr_adr_chart.png"
UA = {"User-Agent": "Mozilla/5.0"}

def get(url):
    req = urllib.request.Request(url, headers=UA)
    return json.load(urllib.request.urlopen(req, timeout=30))

def index_history(code, pages=9):
    rows = []
    for p in range(1, pages + 1):
        d = get(f"https://m.stock.naver.com/api/index/{code}/price?pageSize=60&page={p}")
        if not d:
            break
        rows += [(r["localTradedAt"], float(r["closePrice"].replace(",", ""))) for r in d]
    return sorted(dict(rows).items())

def breadth(market):
    stocks = []
    for p in range(1, 40):
        d = get(f"https://m.stock.naver.com/api/stocks/marketValue/{market}?page={p}&pageSize=100")
        s = d.get("stocks", [])
        if not s:
            break
        stocks += [x for x in s if x.get("stockEndType") == "stock" and x["itemCode"].endswith("0")]
    up = sum(1 for x in stocks if float(x["fluctuationsRatio"]) > 0)
    dn = sum(1 for x in stocks if float(x["fluctuationsRatio"]) < 0)
    date = stocks[0]["localTradedAt"][:10] if stocks else None
    return date, up, dn, len(stocks)

def backfill(hist):
    """Recompute past breadth from per-stock price history (60 trading days)."""
    for market in ["KOSPI", "KOSDAQ"]:
        codes = []
        for p in range(1, 40):
            d = get(f"https://m.stock.naver.com/api/stocks/marketValue/{market}?page={p}&pageSize=100")
            rows = d.get("stocks", [])
            if not rows:
                break
            codes += [x["itemCode"] for x in rows
                      if x.get("stockEndType") == "stock" and x["itemCode"].endswith("0")]
        def one(code):
            try:
                d = get(f"https://m.stock.naver.com/api/stock/{code}/price?pageSize=60&page=1")
                return [(r["localTradedAt"], float(r["fluctuationsRatio"])) for r in d]
            except Exception:
                return []
        counts = collections.defaultdict(lambda: [0, 0])
        with concurrent.futures.ThreadPoolExecutor(24) as ex:
            for rows in ex.map(one, codes):
                for date, r in rows:
                    if r > 0:
                        counts[date][0] += 1
                    elif r < 0:
                        counts[date][1] += 1
        for date, (u, dn) in counts.items():
            hist.setdefault(date, {})[market] = {"up": u, "down": dn}
    return hist

def main():
    hist = {}
    if os.path.exists(HIST):
        hist = json.load(open(HIST))
    if len(hist) < 20:
        hist = backfill(hist)
    latest = {}
    for market in ["KOSPI", "KOSDAQ"]:
        date, up, dn, n = breadth(market)
        if date:
            hist.setdefault(date, {})[market] = {"up": up, "down": dn, "n": n}
        dates = sorted(d for d in hist if market in hist[d])
        last20 = dates[-20:]
        adr = None
        if len(last20) == 20:
            u = sum(hist[d][market]["up"] for d in last20)
            dn20 = sum(hist[d][market]["down"] for d in last20)
            adr = round(u / dn20 * 100, 1) if dn20 else None
        latest[market] = {"date": date, "up": up, "down": dn, "stocks": n,
                          "adr_20d": adr, "breadth_days": len(dates)}
    json.dump(hist, open(HIST, "w"), ensure_ascii=False, indent=1, sort_keys=True)

    fig, axes = plt.subplots(4, 1, figsize=(11, 9), sharex=False)
    for i, market in enumerate(["KOSPI", "KOSDAQ"]):
        series = index_history(market)
        xs = [datetime.fromisoformat(d) for d, _ in series]
        ys = [v for _, v in series]
        ax = axes[i * 2]
        ax.plot(xs, ys, lw=1.2)
        ax.set_yscale("log")
        ax.set_title(f"{market} index (log)  latest {ys[-1]:,.2f} ({series[-1][0]})")
        ax.grid(alpha=0.25)
        latest[market]["index"] = ys[-1]
        latest[market]["index_date"] = series[-1][0]
        ax2 = axes[i * 2 + 1]
        dates = sorted(d for d in hist if market in hist[d])
        adr_x, adr_y = [], []
        for j in range(19, len(dates)):
            w = dates[j - 19:j + 1]
            u = sum(hist[d][market]["up"] for d in w)
            dn = sum(hist[d][market]["down"] for d in w)
            if dn:
                adr_x.append(datetime.fromisoformat(dates[j]))
                adr_y.append(u / dn * 100)
        if adr_y:
            ax2.plot(adr_x, adr_y, color="darkgoldenrod", lw=1.4)
        ax2.axhline(120, color="red", ls="--", lw=0.8)
        ax2.axhline(75, color="blue", ls="--", lw=0.8)
        ax2.axhline(100, color="gray", lw=0.6)
        label = latest[market]["adr_20d"]
        ax2.set_title(f"{market} ADR 20d: {label if label is not None else 'accumulating ' + str(len(dates)) + '/20 days'}")
        ax2.grid(alpha=0.25)
    fig.tight_layout()
    fig.savefig(OUT_PNG, dpi=130)
    out = {"updated_at": datetime.now(timezone.utc).isoformat(),
           "markets": latest, "chart_file": OUT_PNG}
    json.dump(out, open(OUT_JSON, "w"), ensure_ascii=False, indent=1)
    print(json.dumps(out, ensure_ascii=False))

if __name__ == "__main__":
    main()
