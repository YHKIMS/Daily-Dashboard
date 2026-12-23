"""SPY 옵션 체인으로 감마 플립·콜월·풋월 추정 (S&P500 환산)."""
import collections, json, math
from datetime import datetime, timezone
import yfinance as yf

def norm_pdf(x): return math.exp(-x*x/2)/math.sqrt(2*math.pi)

t = yf.Ticker("SPY")
hist = t.history(period="5d")
spot = float(hist["Close"].iloc[-1])
spx = None
try:
    import urllib.request
    j = json.loads(urllib.request.urlopen("https://raw.githubusercontent.com/YHKIMS/Daily-Dashboard/main/jpm_spread_latest.json", timeout=15).read())
    spx = float(j["sp500_level"])
except Exception:
    pass
ratio = spx/spot if spx and 9.5 < spx/spot < 10.5 else 10.04
spx = spot*ratio
byk = collections.defaultdict(float)
now = datetime.now(timezone.utc)
for exp in t.options[:6]:
    ch = t.option_chain(exp)
    days = max((datetime.strptime(exp, "%Y-%m-%d").replace(tzinfo=timezone.utc)-now).days, 1)
    T = days/365
    for side, df in [("call", ch.calls), ("put", ch.puts)]:
        for _, r in df.iterrows():
            K, oi, iv = float(r.strike), r.openInterest, r.impliedVolatility
            if not oi or oi != oi or not iv or iv != iv or iv <= 0: continue
            if abs(K/spot-1) > 0.15: continue
            d1 = (math.log(spot/K)+(0.04+iv**2/2)*T)/(iv*math.sqrt(T))
            gamma = norm_pdf(d1)/(spot*iv*math.sqrt(T))
            byk[K] += gamma*oi*100*spot**2*0.01*(1 if side == "call" else -1)
ks = sorted(byk); cum = 0; flip = None
for k in ks:
    prev = cum; cum += byk[k]
    if prev < 0 <= cum and abs(k/spot-1) < 0.08: flip = k
call_wall = max((k for k in ks if k > spot), key=lambda k: byk[k], default=None)
put_wall = min((k for k in ks if k < spot), key=lambda k: byk[k], default=None)
out = {"updated_at": now.isoformat(), "spy": round(spot, 2), "spx": round(spx, 2),
 "gamma_flip_spx": round(flip*ratio) if flip else None,
 "call_wall_spx": round(call_wall*ratio) if call_wall else None,
 "put_wall_spx": round(put_wall*ratio) if put_wall else None,
 "total_gex_b": round(sum(byk.values())/1e9, 2),
 "note": "SPY options estimate, dealer long calls / short puts assumption"}
open("gamma_levels_latest.json", "w").write(json.dumps(out, ensure_ascii=False, indent=2))
print(json.dumps(out, ensure_ascii=False))
