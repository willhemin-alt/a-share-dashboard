from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
import pandas as pd
import akshare as ak
import baostock as bs

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/stock_master.csv"

def read(result):
    if result.error_code != "0":
        raise RuntimeError(result.error_msg)
    rows = []
    while result.next():
        rows.append(result.get_row_data())
    return pd.DataFrame(rows, columns=result.fields)

def main():
    login = bs.login()
    if login.error_code != "0":
        raise RuntimeError(login.error_msg)
    try:
        industry = read(bs.query_stock_industry())
        basic = read(bs.query_stock_basic())
    finally:
        bs.logout()
    industry = industry.rename(columns={"code": "代码", "industry": "所属行业"})
    basic = basic.rename(columns={"code": "代码", "ipoDate": "上市日期"})
    m = industry[["代码", "所属行业"]].merge(basic[["代码", "上市日期"]], on="代码")
    m["代码"] = m["代码"].str.split(".").str[-1]
    m = m.dropna().drop_duplicates("代码")
    m = m[(m["所属行业"].str.strip() != "") & m["代码"].str.match(r"^(60|00|30|68)")]
    if len(m) < 4000:
        raise RuntimeError(f"Insufficient stock master coverage: {len(m)}")
    m["updated_at"] = datetime.now(ZoneInfo("Asia/Shanghai")).isoformat()
    tmp = OUT.with_suffix(".tmp")
    m.to_csv(tmp, index=False)
    tmp.replace(OUT)
    print(f"Saved {len(m)} stock master rows")

if __name__ == "__main__":
    main()
