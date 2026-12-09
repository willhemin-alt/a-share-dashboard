from __future__ import annotations

import pandas as pd
import akshare as ak


def _eastmoney_bars(code: str, trade_date: str) -> pd.DataFrame:
    """Return unadjusted one-minute bars for one A-share trading day."""
    start = f"{trade_date} 09:30:00"
    end = f"{trade_date} 15:00:00"
    try:
        df = ak.stock_zh_a_hist_min_em(
            symbol=str(code).zfill(6),
            start_date=start,
            end_date=end,
            period="1",
            adjust="",
        )
    except Exception as exc:
        print(f"AKShare minute query failed for {code}: {type(exc).__name__}: {exc}")
        return pd.DataFrame()
    if df is None or df.empty or "时间" not in df.columns or "收盘" not in df.columns:
        return pd.DataFrame()
    df = df.copy()
    df["时间"] = pd.to_datetime(df["时间"], errors="coerce")
    df["收盘"] = pd.to_numeric(df["收盘"], errors="coerce")
    df = df.dropna(subset=["时间", "收盘"])
    df = df[df["时间"].dt.strftime("%Y-%m-%d") == trade_date]
    return df.sort_values("时间").reset_index(drop=True)


def nearest_price(
    code: str,
    trade_date: str,
    target_time: str,
    window_start: str,
    window_end: str,
    max_minutes: int = 5,
):
    """Return a real minute close only when it is inside the declared window."""
    df = minute_bars(code, trade_date)
    if df.empty:
        return None
    start = pd.Timestamp(f"{trade_date} {window_start}")
    end = pd.Timestamp(f"{trade_date} {window_end}")
    target = pd.Timestamp(f"{trade_date} {target_time}")
    eligible = df[(df["时间"] >= start) & (df["时间"] <= end)].copy()
    eligible = eligible[(eligible["收盘"] > 0) & (eligible["成交量"] > 0)]
    if eligible.empty:
        return None
    eligible["_delta"] = (eligible["时间"] - target).abs()
    row = eligible.loc[eligible["_delta"].idxmin()]
    if row["_delta"] > pd.Timedelta(minutes=max_minutes):
        return None
    return {
        "timestamp": row["时间"].strftime("%Y-%m-%d %H:%M:%S"),
        "price": float(row["收盘"]),
        "source": str(row.get("source", "unknown")),
        "volume": float(row.get("成交量", 0) or 0),
        "amount": float(row.get("成交额", 0) or 0),
    }


def _eastmoney_spot() -> pd.DataFrame:
    try:
        df = ak.stock_zh_a_spot_em()
    except Exception as exc:
        print(f"AKShare spot query failed: {type(exc).__name__}: {exc}")
        return pd.DataFrame()
    return df if df is not None else pd.DataFrame()


def _sina_bars(code: str, trade_date: str) -> pd.DataFrame:
    import requests
    symbol = ("sh" if code.startswith("6") else "bj" if code.startswith(("4", "8", "92")) else "sz") + code
    response = requests.get(
        "https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData",
        params={"symbol": symbol, "scale": 1, "ma": "no", "datalen": 1023},
        headers={"Referer": "https://finance.sina.com.cn/"},
        timeout=15,
    )
    response.raise_for_status()
    df = pd.DataFrame(response.json()).rename(columns={"day": "时间", "close": "收盘", "volume": "成交量"})
    return df


def minute_bars(code: str, trade_date: str) -> pd.DataFrame:
    from pathlib import Path
    code = str(code).zfill(6)
    for source, fetch in (("sina", _sina_bars), ("eastmoney", _eastmoney_bars)):
        try:
            df = fetch(code, trade_date)
            if df.empty or not {"时间", "收盘", "成交量"}.issubset(df.columns):
                continue
            df = df.copy()
            df["时间"] = pd.to_datetime(df["时间"], errors="coerce")
            df["收盘"] = pd.to_numeric(df["收盘"], errors="coerce")
            df["成交量"] = pd.to_numeric(df["成交量"], errors="coerce")
            df = df.dropna(subset=["时间", "收盘", "成交量"])
            df = df[(df["时间"].dt.strftime("%Y-%m-%d") == trade_date) & (df["收盘"] > 0) & (df["成交量"] > 0)]
            df = df.sort_values("时间").drop_duplicates("时间")
            if df.empty:
                continue
            df["source"] = source
            print(f"{code}: {source}, {len(df)} verified-date minute bars")
            return df.reset_index(drop=True)
        except Exception as exc:
            print(f"{source} minute query failed for {code}: {type(exc).__name__}: {exc}")
    return pd.DataFrame()


def _tencent_spot() -> pd.DataFrame:
    import requests
    from concurrent.futures import ThreadPoolExecutor
    from src.selection_data import master
    codes = master()["代码"].astype(str).str.zfill(6).tolist()
    symbols = [("sh" if c.startswith("6") else "sz") + c for c in codes]
    def batch(group):
        response = requests.get("https://qt.gtimg.cn/q=" + ",".join(group),
                                headers={"Referer": "https://finance.qq.com/"}, timeout=8)
        response.raise_for_status()
        rows = []
        for line in response.content.decode("gb18030", errors="replace").splitlines():
            if '"' not in line:
                continue
            f = line.split('"')[1].split("~")
            if len(f) < 46:
                continue
            try:
                rows.append({"代码": f[2], "名称": f[1], "最新价": float(f[3]),
                             "昨收": float(f[4]), "成交量": float(f[6])*100,
                             "时间戳": pd.to_datetime(f[30], format="%Y%m%d%H%M%S"),
                             "涨跌幅": float(f[32]), "成交额": float(f[37])*10000,
                             "换手率": float(f[38]), "总市值": float(f[45])*100000000})
            except (ValueError, TypeError):
                continue
        return rows
    groups = [symbols[i:i+80] for i in range(0, len(symbols), 80)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        rows = [row for result in pool.map(batch, groups) for row in result]
    return pd.DataFrame(rows)


def latest_spot() -> pd.DataFrame:
    for source, fetch in (("tencent", _tencent_spot), ("eastmoney", _eastmoney_spot)):
        try:
            df = fetch()
            if df is not None and len(df) >= 4000 and {"代码", "最新价", "涨跌幅", "换手率", "总市值"}.issubset(df.columns):
                df = df.copy()
                df["source"] = source
                print(f"Spot source: {source}, {len(df)} rows")
                return df
        except Exception as exc:
            print(f"{source} spot query failed: {type(exc).__name__}: {exc}")
    return pd.DataFrame()
