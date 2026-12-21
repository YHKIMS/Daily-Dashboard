import io
import json
import os
import urllib.request
from datetime import datetime
import matplotlib.pyplot as plt
import pandas as pd

def fetch_fred_df(url: str) -> pd.DataFrame:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            ),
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
