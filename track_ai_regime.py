import json
import os
from datetime import datetime
import matplotlib.pyplot as plt
import pandas as pd

MANUAL_FILE = "manual_signals.json"
CHART_FILE = "ai_regime_chart.png"

FRED_URLS = {
    "RPONTSYD": "https://fred.stlouisfed.org/graph/fredgraph.csv?id=RPONTSYD",
    "SRFTSYD": "https://fred.stlouisfed.org/graph/fredgraph.csv?id=SRFTSYD",
    "T10Y2Y": "https://fred.stlouisfed.org/graph/fredgraph.csv?id=T10Y2Y",
}

def fetch_fred_df(url: str) -> pd.DataFrame:
    df = pd.read_csv(url)
    df.columns = ["date", "value"]
    df = df[df["value"] != "."].dropna()
    df["date"] = pd.to_datetime(df["date"])
    df["value"] = df["value"].astype(float)
    return df.sort_values("date").reset_index(drop=True)

def summarize_fred(df: pd.DataFrame, series_id: str) -> dict:
    latest = df.iloc[-1]
    prev_5d = df.iloc[-6] if len(df) >= 6 else df.iloc[0]
    return {
        "series": series_id,
        "date": latest["date"].strftime("%Y-%m-%d"),
        "value": round(float(latest["value"]), 4),
        "chg_5d": round(float(latest["value"] - prev_5d["value"]), 4),
    }

def evaluate_signal(manual: dict, repo_val: float) -> str:
    micro_score = 0
    if manual["ramp_token_spend_mom_pct"] >= 10.0:
        micro_score += 1
    if manual["ramp_volume_and_spend_up"]:
        micro_score += 1
    if manual["b200_fwd_ytd_gt_spot"]:
        micro_score += 1

    macro_ok = repo_val < 50.0
    if micro_score == 3 and macro_ok:
        return "ATTACK"
    elif micro_score >= 2 and macro_ok:
        return "HOLD / SELECTIVE"
    return "DEFENSE"

def build_chart(manual: dict, repo_df: pd.DataFrame, regime: str) -> None:
    plt.style.use("seaborn-v0_8-darkgrid")
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.5))

    # 좌측: 핵심 수기 시그널 (Ramp MoM vs 기준선 10%, B200 현물)
    metrics = ["Ramp MoM (%)", "Target 10%", "B200 Spot ($/hr)"]
    values = [
        float(manual["ramp_token_spend_mom_pct"]),
        10.0,
        float(manual["b200_spot_usd"]),
    ]
    colors = ["#2563eb", "#94a3b8", "#0d9488"]
    bars = axes[0].bar(metrics, values, color=colors, width=0.55)
    axes[0].set_title(f"AI Micro Signals ({manual['date']})")
    for bar, v in zip(bars, values):
        axes[0].text(
            bar.get_x() + bar.get_width() / 2,
            v + max(values) * 0.03,
            f"{v:.1f}",
            ha="center",
            va="bottom",
            fontsize=9,
        )

    # 우측: 최근 90일 Standing Repo (RPONTSYD)
    recent_repo = repo_df.tail(90)
    axes[1].plot(recent_repo["date"], recent_repo["value"], color="#dc2626", linewidth=1.8)
    axes[1].set_title("FRED RPONTSYD (Last 90 Obs)")
    axes[1].tick_params(axis="x", rotation=25)

    fig.suptitle(f"AI Regime Tracker: {regime}", fontsize=13, fontweight="bold")
    fig.tight_layout()
    fig.savefig(CHART_FILE, dpi=150)
    plt.close(fig)

def main():
    with open(MANUAL_FILE, "r", encoding="utf-8") as f:
        manual = json.load(f)

    fred_dfs = {k: fetch_fred_df(v) for k, v in FRED_URLS.items()}
    macro = {k: summarize_fred(df, k) for k, df in fred_dfs.items()}
    regime = evaluate_signal(manual, macro["RPONTSYD"]["value"])

    build_chart(manual, fred_dfs["RPONTSYD"], regime)

    report = {
        "updated_at": datetime.utcnow().isoformat() + "Z",
        "regime": regime,
        "chart_file": CHART_FILE,
        "manual": manual,
        "macro": macro,
    }
    with open("ai_regime_latest.json", "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    print(f"[AI Regime] {regime} | chart={os.path.abspath(CHART_FILE)}")

if __name__ == "__main__":
    main()
