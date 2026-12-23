"""SqueezeMetrics GEX·DIX 차트. GEX=딜러 감마 익스포저($), DIX=다크풀 매수 비율."""
import csv, io, json, statistics, urllib.request
from datetime import datetime, timezone
import matplotlib; matplotlib.use("Agg")
import matplotlib.dates as mdates, matplotlib.pyplot as plt, matplotlib.font_manager as fm
for _fp in ["/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc","/usr/share/fonts/truetype/nanum/NanumGothic.ttf"]:
    try:
        fm.fontManager.addfont(_fp); plt.rcParams["font.family"]=fm.FontProperties(fname=_fp).get_name(); break
    except Exception: pass
plt.rcParams["axes.unicode_minus"]=False

URL = "https://squeezemetrics.com/monitor/static/DIX.csv"
req = urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0"})
rows = list(csv.reader(io.StringIO(urllib.request.urlopen(req, timeout=30).read().decode())))
data = []
for r in rows[1:]:
    try: data.append((r[0], float(r[1]), float(r[2])*100, float(r[3])/1e9))
    except Exception: pass
data = [d for d in data if d[0] >= "2020-01-01"]
dates = [datetime.strptime(d[0], "%Y-%m-%d") for d in data]
dix = [d[2] for d in data]; gex = [d[3] for d in data]
med_g, med_d = statistics.median(gex), statistics.median(dix)
pct_g = 100*sum(1 for v in gex if v <= gex[-1])/len(gex)
pct_d = 100*sum(1 for v in dix if v <= dix[-1])/len(dix)

fig, axes = plt.subplots(2, 1, figsize=(12, 7), dpi=150, sharex=True)
fig.suptitle(f"GEX / DIX (SqueezeMetrics)  as of {data[-1][0]}", fontsize=14, fontweight="bold")
ax = axes[0]
colors = ["#16a34a" if v >= 0 else "#dc2626" for v in gex]
ax.bar(dates, gex, width=2.5, color=colors, alpha=0.75)
ax.axhline(0, color="#334155", lw=0.9); ax.axhline(med_g, color="#7c3aed", ls="-.", lw=1.1)
ax.set_ylabel("GEX ($B)"); ax.grid(alpha=0.25)
ax.set_title(f"GEX {gex[-1]:+.2f}B (pct {pct_g:.0f}%, median {med_g:+.2f}B) + stabilizing / - amplifying", loc="left", fontsize=11)
ax = axes[1]
ax.plot(dates, dix, color="#1d4ed8", lw=1.2)
ax.axhline(med_d, color="#7c3aed", ls="-.", lw=1.1)
ax.scatter([dates[-1]], [dix[-1]], color="#1d4ed8", s=30, zorder=5)
ax.annotate(f"{dix[-1]:.1f}%", xy=(dates[-1], dix[-1]), xytext=(8, 0), textcoords="offset points", fontweight="bold", color="#1d4ed8")
ax.set_ylabel("DIX (%)"); ax.grid(alpha=0.25)
ax.set_title(f"DIX {dix[-1]:.1f}% (pct {pct_d:.0f}%, median {med_d:.1f}%) higher = dark-pool buying", loc="left", fontsize=11)
ax.xaxis.set_major_locator(mdates.MonthLocator(interval=6)); ax.xaxis.set_major_formatter(mdates.DateFormatter("%y.%m"))
fig.tight_layout(); fig.savefig("gex_dix_chart.png")
if gex[-1] >= 0:
    regime = "내리면 하단이 막히는 장 (롱 감마·안정화)" if dix[-1] >= med_d else "오르면 상단이 막히는 장 (롱 감마·매수 약함)"
else:
    regime = "오르면 더 오르는 장 (숏 감마·증폭)" if dix[-1] >= med_d else "내리면 더 내리는 장 (숏 감마·증폭)"
out = {"regime_one_line": regime,"updated_at": datetime.now(timezone.utc).isoformat(), "range": {"start": data[0][0], "end": data[-1][0]},
 "gex_b": round(gex[-1], 2), "gex_median_b": round(med_g, 2), "gex_percentile": round(pct_g, 1),
 "dix_pct": round(dix[-1], 1), "dix_median_pct": round(med_d, 1), "dix_percentile": round(pct_d, 1),
 "spx": data[-1][1]}
open("gex_dix_latest.json", "w").write(json.dumps(out, ensure_ascii=False, indent=2))
print(json.dumps(out, ensure_ascii=False))
