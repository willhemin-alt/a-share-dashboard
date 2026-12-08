from __future__ import annotations

from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from zoneinfo import ZoneInfo
import pandas as pd
import akshare as ak

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "data/stock_master.csv"
TZ = ZoneInfo("Asia/Shanghai")

def codes(s):
    return s.astype(str).str.extract(r"(\d{6})", expand=False)

def master():
    if not CACHE.exists():
        raise ValueError("stock master not yet populated")
    df = pd.read_csv(CACHE, dtype={"代码": str})
    required = {"代码", "所属行业", "总股本", "流通股本", "上市日期", "updated_at"}
    if not required.issubset(df.columns):
        raise ValueError("stock master schema incomplete")
    dates = pd.to_datetime(df["updated_at"], errors="coerce", utc=True)
    age = pd.Timestamp.now(tz="UTC") - dates
    df = df[(age >= pd.Timedelta(0)) & (age <= pd.Timedelta(days=7))]
    return df.drop_duplicates("代码")

def enrich(spot):
    spot = spot.copy()
    spot["代码"] = codes(spot["代码"])
    m = master()
    for col in ["所属行业", "总股本", "流通股本", "上市日期"]:
        if col in spot:
            spot = spot.drop(columns=col)
    spot = spot.merge(m[["代码", "所属行业", "总股本", "流通股本", "上市日期"]], on="代码", how="left")
    for col in ["最新价", "昨收", "成交量", "总股本", "流通股本"]:
        spot[col] = pd.to_numeric(spot[col], errors="coerce")
    # Sina spot volume is shares; do not infer units for other providers.
    if str(spot["source"].iloc[0]) == "sina":
        spot["总市值"] = spot["最新价"] * spot["总股本"]
        spot["换手率"] = 100 * spot["成交量"] / spot["流通股本"].where(spot["流通股本"] > 0)
    return spot

def limit_pool(spot):
    # Conservative subset: mature ordinary Shanghai/Shenzhen shares only.
    today = pd.Timestamp(datetime.now(TZ).date())
    listed = pd.to_datetime(spot["上市日期"], errors="coerce")
    eligible = spot[
        (listed <= today - pd.Timedelta(days=30))
        & ~spot["名称"].astype(str).str.contains(r"ST|退|^N|^C", case=False, regex=True)
        & spot["代码"].str.match(r"^(60|00|30|68)", na=False)
        & (spot["昨收"] > 0) & (spot["最新价"] > 0)
        & (pd.to_numeric(spot["成交额"], errors="coerce") > 0)
    ].copy()
    def at_limit(row):
        rate = Decimal("1.20") if row["代码"].startswith(("30", "68")) else Decimal("1.10")
        target = (Decimal(str(row["昨收"])) * rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        return Decimal(str(row["最新价"])).quantize(Decimal("0.01")) == target
    if eligible.empty:
        return eligible
    return eligible[eligible.apply(at_limit, axis=1)]
