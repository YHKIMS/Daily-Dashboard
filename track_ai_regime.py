import io
import json
import os
import urllib.request
from datetime import datetime, timezone
import matplotlib.pyplot as plt
import pandas as pd

MANUAL_FILE = "manual_signals.json"
OUT_JSON = "ai_regime_latest.json"
CHART_FILE = "ai_regime_chart.png"

FRED_URLS = {
    "RPONTSYD": "https://fred.stlouisfed.org/graph/fredgraph.csv?id=RPONTSYD",
    "SRFTSYD": "https://fred.stlouisfed.org/graph/fredgraph.csv?id=SRFTSYD",
    "T10Y2Y": "https://fred.stlouisfed.org/graph/fredgraph.csv?id=T10Y2Y",
}

def load_previous_macro() -> dict:
    if not os.path.exists(OUT_JSON):
        return {}
    try:
        with open(OUT_JSON, "r", encoding="utf-8") as f:
            prev = json.load(f)
        return prev.get("macro", {})
    except Exception:
        return {}

def fetch_fred_df(url: str) -> pd.DataFrame:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0.0.0 Safari/537.36",
            "Accept": "text/csv,*/*;q=0.8",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        raw_csv = resp.read().decode("utf-8", errors="replace")

    df = pd.read_csv(io.StringIO(raw_csv))
    df = df.iloc[:, :2].copy()
    df.columns = ["date", "value"]
    df = df[df["value"].astype(str).str.strip() != "."].dropna()
    df["date"] = pd.to_datetime(df["date"])
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    df = df.dropna(subset=["value"])
    return df.sort_values("date").reset_index(drop=True)

def summarize_fred(df: pd.DataFrame, series_id: str) -> dict:
    latest = df.iloc[-1]
    prev_5d = df.iloc[-6] if len(df) >= 6 else df.iloc[0]
    return {
        "series": series_id,
        "date": latest["date"].strftime("%Y-%m-%d"),
        "value": round(float(latest["value"]), 4),
        "chg_5d": round(float(latest["value"] - prev_5d["value"]), 4),
        "source": "fred_live",
    }

def evaluate_signal(manual: dict, repo_val) -> str:
    micro_score = 0
    if float(manual.get("ramp_token_spend_mom_pct", 0)) >= 10.0:
        micro_score += 1
    if bool(manual.get("ramp_volume_and_spend_up", False)):
        micro_score += 1
    if bool(manual.get("b200_fwd_ytd_gt_spot", False)):
        micro_score += 1

    macro_ok = True if repo_val is None else float(repo_val) < 50.0
    if micro_score == 3 and macro_ok:
        return "ATTACK"
    elif micro_score >= 2 and macro_ok:
        return "HOLD / SELECTIVE"
    return "DEFENSE"

def build_chart(manual: dict, repo_df: pd.DataFrame | None, regime: str) -> None:
    plt.style.use("seaborn-v0_8-darkgrid")
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.5))

    metrics = ["Ramp MoM (%)", "Target 10%", "B200 Spot ($/hr)"]
    values = [
        float(manual.get("ramp_token_spend_mom_pct", 0.0)),
        10.0,
        float(manual.get("b200_spot_usd", 0.0)),
    ]
    colors = ["#2563eb", "#94a3b8", "#0d9488"]
    bars = axes[0].bar(metrics, values, color=colors, width=0.55)
    axes[0].set_title(f"AI Micro Signals ({manual.get('date', 'N/A')})")
    top = max(values) if max(values) > 0 else 1.0
    for bar, v in zip(bars, values):
        axes[0].text(bar.get_x() + bar.get_width() / 2, v + top * 0.03, f"{v:.1f}", ha="center", va="bottom", fontsize=9)

    if repo_df is not None and not repo_df.empty:
        recent_repo = repo_df.tail(90)
        axes[1].plot(recent_repo["date"], recent_repo["value"], color="#dc2626", linewidth=1.8)
        axes[1].set_title("FRED RPONTSYD (Last 90 Obs)")
        axes[1].tick_params(axis="x", rotation=25)
    else:
        axes[1].text(0.5, 0.5, "FRED Fallback / Unavailable", ha="center", va="center", fontsize=11)
        axes[1].set_title("FRED RPONTSYD")

    fig.suptitle(f"AI Regime Tracker: {regime}", fontsize=13, fontweight="bold")
    fig.tight_layout()
    fig.savefig(CHART_FILE, dpi=150)
    plt.close(fig)

def main():
    with open(MANUAL_FILE, "r", encoding="utf-8") as f:
        manual = json.load(f)

    prev_macro = load_previous_macro()
    macro = {}
    repo_df = None

    for k, url in FRED_URLS.items():
        try:
            df = fetch_fred_df(url)
            macro[k] = summarize_fred(df, k)
            if k == "RPONTSYD":
                repo_df = df
        except Exception as e:
            print(f"[WARN] FRED {k} failed: {e}")
            if k in prev_macro:
                macro[k] = {**prev_macro[k], "source": "fallback_prev"}
            else:
                macro[k] = {"series": k, "date": None, "value": None, "chg_5d": None, "source": "missing"}

    repo_val = macro.get("RPONTSYD", {}).get("value")
    regime = evaluate_signal(manual, repo_val)
    build_chart(manual, repo_df, regime)

    report = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "regime": regime,
        "chart_file": CHART_FILE,
        "manual": manual,
        "macro": macro,
    }
    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    print(f"[AI Regime] {regime} | wrote {OUT_JSON} & {CHART_FILE}")

if __name__ == "__main__":
    main()
