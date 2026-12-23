"""AI CDS (macrofinance.ai, DTCC/SEC) + HY OAS (FRED) chart.

CDS history is backfilled from each name's page (Chart.js labels/data),
so the chart is a real time series from day one, not a single dot.
SoftBank has no history page on the site; it accumulates from cds_history.json.
HY OAS history is persisted in hy_history.json and merged each run, so a
FRED 403 day keeps the previous series instead of blanking the panel.
"""
import json, os, re, urllib.request
from datetime import datetime, timezone
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

NAMES = ["CoreWeave", "SoftBank Group", "Oracle", "Broadcom", "Nvidia", "Meta", "Alphabet"]
SLUGS = {
    "CoreWeave": "coreweave",
    "Oracle": "oracle-corporation",
    "Broadcom": "broadcom-inc",
    "Nvidia": "nvidia-corporation",
    "Meta": "meta-platforms",
    "Alphabet": "alphabet-inc",
}
UA = {"User-Agent": "Mozilla/5.0"}

def fetch(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30).read().decode("utf-8", "ignore")

html = fetch("https://macrofinance.ai/credit-default-swaps/ai/")
vals = {m.group(1): float(m.group(2)) for m in re.finditer(
    r'"name":"([^"]+) five-year CDS spread","measuredProperty":"Credit default swap spread","value":([0-9.]+)', html)}
m = re.search(r"as of (\d{1,2} \w+ \d{4})", html)
asof = datetime.strptime(m.group(1), "%d %B %Y").date().isoformat() if m else datetime.now(timezone.utc).date().isoformat()

hist = {}
if os.path.exists("cds_history.json"):
    hist = json.load(open("cds_history.json"))

# Backfill history from each name's page (labels + data arrays in Chart.js config)
for name, slug in SLUGS.items():
    try:
        page = fetch(f"https://macrofinance.ai/credit-default-swaps/{slug}/")
        lab = re.search(r'labels:\s*(\[[^\]]*\])', page)
        dat = re.search(r'data:\s*(\[[0-9.,\snull]*\])', page[lab.end():]) if lab else None
        if not (lab and dat):
            print("no history arrays for", name); continue
        labels = json.loads(lab.group(1)); data = json.loads(dat.group(1))
        for d, v in zip(labels, data):
            if v is not None:
                hist.setdefault(d, {})[name] = float(v)
    except Exception as e:
        print("history fetch failed", name, e)

hist.setdefault(asof, {}).update({n: vals[n] for n in NAMES if n in vals})
json.dump(hist, open("cds_history.json", "w"), indent=1, sort_keys=True)

# HY OAS: merge fresh FRED pull into persisted history
hy_hist = {}
if os.path.exists("hy_history.json"):
    hy_hist = json.load(open("hy_history.json"))
try:
    for line in fetch("https://fred.stlouisfed.org/graph/fredgraph.csv?id=BAMLH0A0HYM2&cosd=2025-01-01").splitlines()[1:]:
        d, v = line.split(",")
        if v not in (".", ""):
            hy_hist[d] = float(v) * 100
except Exception as e:
    print("FRED HY failed, keeping persisted history", e)
json.dump(hy_hist, open("hy_history.json", "w"), indent=1, sort_keys=True)
hy = sorted(hy_hist.items())

dates = sorted(hist)
fig, axes = plt.subplots(2, 1, figsize=(12, 8), sharex=False)
for n in NAMES:
    pts = [(datetime.fromisoformat(d), hist[d][n]) for d in dates if n in hist[d]]
    xs, ys = [], []
    for i, (x, y) in enumerate(pts):
        if i and (x - pts[i-1][0]).days > 14:  # break line over data gaps
            xs.append(x); ys.append(float("nan"))
        xs.append(x); ys.append(y)
    if pts:
        axes[0].plot(xs, ys, lw=1.6, marker="o", ms=2.5, label=f"{n} {pts[-1][1]:.0f}bp")
axes[0].set_title(f"AI 5Y CDS (bp, DTCC/SEC via macrofinance.ai) as of {asof}")
axes[0].legend(ncol=4, fontsize=9); axes[0].grid(alpha=.3)
if hy:
    axes[1].plot([datetime.fromisoformat(d) for d, _ in hy], [v for _, v in hy], color="darkred", lw=1.6)
    axes[1].axhline(350, ls="--", color="gray", label="350bp alarm")
    axes[1].set_title(f"US HY OAS (bp, FRED) latest {hy[-1][0]} {hy[-1][1]:.0f}bp")
    axes[1].legend(); axes[1].grid(alpha=.3)
else:
    axes[1].set_title("US HY OAS (bp, FRED) - awaiting first successful fetch")
for ax in axes:
    ax.tick_params(axis="x", rotation=30, labelsize=8)
    ticks = ax.get_xticklabels()
    step = max(1, len(ticks) // 12)
    for i, lbl in enumerate(ticks):
        lbl.set_visible(i % step == 0)
plt.tight_layout(); plt.savefig("cds_hy_chart.png", dpi=110)
out = {"asof": asof, "cds_bp": hist[asof], "hy_oas_bp": hy[-1][1] if hy else None,
       "hy_asof": hy[-1][0] if hy else None,
       "cds_history_from": dates[0] if dates else None,
       "source": "macrofinance.ai (DTCC/SEC), FRED BAMLH0A0HYM2"}
json.dump(out, open("cds_latest.json", "w"), indent=2)
print(json.dumps(out))
