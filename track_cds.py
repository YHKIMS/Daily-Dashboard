"""AI CDS (macrofinance.ai, DTCC/SEC) + HY OAS (FRED) chart."""
import json, os, re, urllib.request
from datetime import datetime, timezone
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

NAMES = ["CoreWeave", "SoftBank Group", "Oracle", "Broadcom", "Nvidia", "Meta", "Alphabet"]
req = urllib.request.Request("https://macrofinance.ai/credit-default-swaps/ai/", headers={"User-Agent": "Mozilla/5.0"})
html = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "ignore")
vals = {m.group(1): float(m.group(2)) for m in re.finditer(
    r'"name":"([^"]+) five-year CDS spread","measuredProperty":"Credit default swap spread","value":([0-9.]+)', html)}
m = re.search(r"as of (\d{1,2} \w+ \d{4})", html)
asof = datetime.strptime(m.group(1), "%d %B %Y").date().isoformat() if m else datetime.now(timezone.utc).date().isoformat()

hist = {}
if os.path.exists("cds_history.json"):
    hist = json.load(open("cds_history.json"))
hist[asof] = {n: vals[n] for n in NAMES if n in vals}
json.dump(hist, open("cds_history.json", "w"), indent=1)

hy = []
try:
    req = urllib.request.Request("https://fred.stlouisfed.org/graph/fredgraph.csv?id=BAMLH0A0HYM2&cosd=2025-01-01",
                                 headers={"User-Agent": "Mozilla/5.0"})
    for line in urllib.request.urlopen(req, timeout=30).read().decode().splitlines()[1:]:
        d, v = line.split(",")
        if v not in (".", ""): hy.append((d, float(v) * 100))
except Exception as e:
    print("FRED HY failed", e)

dates = sorted(hist)
fig, axes = plt.subplots(2, 1, figsize=(12, 8), sharex=False)
for n in NAMES:
    xs = [d for d in dates if n in hist[d]]; ys = [hist[d][n] for d in xs]
    if ys: axes[0].plot(xs, ys, marker="o", ms=3, label=f"{n} {ys[-1]:.0f}bp")
axes[0].set_title(f"AI 5Y CDS (bp, DTCC/SEC via macrofinance.ai) as of {asof}")
axes[0].legend(ncol=4, fontsize=9); axes[0].grid(alpha=.3)
if hy:
    axes[1].plot([d for d, _ in hy], [v for _, v in hy], color="darkred")
    axes[1].axhline(350, ls="--", color="gray", label="350bp alarm")
    axes[1].set_title(f"US HY OAS (bp, FRED) latest {hy[-1][0]} {hy[-1][1]:.0f}bp")
    axes[1].legend(); axes[1].grid(alpha=.3)
for ax in axes:
    ax.tick_params(axis="x", rotation=30, labelsize=8)
    for lbl in ax.get_xticklabels()[::max(1, len(ax.get_xticklabels()) // 12)]: lbl.set_visible(True)
plt.tight_layout(); plt.savefig("cds_hy_chart.png", dpi=110)
out = {"asof": asof, "cds_bp": hist[asof], "hy_oas_bp": hy[-1][1] if hy else None,
       "hy_asof": hy[-1][0] if hy else None, "source": "macrofinance.ai (DTCC/SEC), FRED BAMLH0A0HYM2"}
json.dump(out, open("cds_latest.json", "w"), indent=2)
print(json.dumps(out))
