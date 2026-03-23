"""
jquants_client.py - J-Quants API 直接統合モジュール

J-Quants API V2のAPIキー認証を使用して、
上場銘柄一覧・株価データを取得する。

API Reference: https://jpx-jquants.com/
"""

import os
import json
import logging
from datetime import datetime, timedelta
from pathlib import Path

import requests
import pandas as pd

logger = logging.getLogger(__name__)

BASE_URL = "https://api.jquants.com/v2"
BASE_DIR = Path(__file__).parent
CACHE_DIR = BASE_DIR / "data" / "cache"

# 日経225構成銘柄（2026年3月時点）
# J-Quants APIでも取得可能だが、フォールバック用にハードコード
NIKKEI225_TICKERS = [
    "1925", "1928", "1963", "2002", "2269", "2282", "2413", "2432",
    "2501", "2502", "2503", "2768", "2801", "2802", "2871", "2914",
    "3086", "3099", "3105", "3231", "3382", "3401", "3402", "3405",
    "3407", "3436", "3659", "3861", "3863", "4004", "4005", "4021",
    "4042", "4043", "4061", "4063", "4151", "4183", "4188", "4208",
    "4307", "4324", "4385", "4452", "4502", "4503", "4506", "4507",
    "4519", "4523", "4543", "4568", "4578", "4661", "4689", "4704",
    "4751", "4755", "4901", "4902", "4911", "5019", "5020", "5101",
    "5108", "5201", "5214", "5301", "5332", "5333", "5401", "5406",
    "5411", "5413", "5631", "5706", "5707", "5711", "5713", "5714",
    "5801", "5802", "5803", "6098", "6103", "6113", "6178", "6273",
    "6301", "6302", "6305", "6326", "6361", "6367", "6471", "6472",
    "6479", "6501", "6503", "6504", "6506", "6526", "6594", "6645",
    "6674", "6701", "6702", "6723", "6724", "6752", "6753", "6758",
    "6762", "6770", "6841", "6845", "6857", "6861", "6902", "6920",
    "6952", "6954", "6971", "6976", "6981", "6988", "7003", "7004",
    "7011", "7012", "7013", "7186", "7201", "7202", "7203", "7205",
    "7211", "7261", "7267", "7269", "7270", "7272", "7309", "7733",
    "7735", "7741", "7747", "7751", "7752", "7832", "7911", "7912",
    "7951", "7974", "8001", "8002", "8015", "8031", "8035", "8053",
    "8058", "8233", "8252", "8253", "8267", "8303", "8306", "8308",
    "8309", "8316", "8331", "8354", "8355", "8411", "8601", "8604",
    "8630", "8725", "8750", "8766", "8795", "8801", "8802", "8804",
    "8830", "9001", "9005", "9007", "9008", "9009", "9020", "9021",
    "9022", "9064", "9101", "9104", "9107", "9201", "9202", "9301",
    "9432", "9433", "9434", "9501", "9502", "9503", "9531", "9532",
    "9602", "9613", "9735", "9766", "9843", "9983", "9984",
]


def _get_api_key() -> str:
    """J-Quants APIキーを取得"""
    key = os.environ.get("JQUANTS_API_KEY", "")
    if not key:
        # .envファイルからも読み込み
        env_file = BASE_DIR / ".env"
        if env_file.exists():
            with open(env_file) as f:
                for line in f:
                    if line.strip().startswith("JQUANTS_API_KEY="):
                        key = line.strip().split("=", 1)[1].strip().strip('"').strip("'")
                        break
    return key


def _api_request(endpoint: str, params: dict = None) -> dict | None:
    """
    J-Quants API にリクエストを送信する。
    
    V2では APIキーを X-API-KEY ヘッダーに設定して認証する。
    """
    api_key = _get_api_key()
    if not api_key:
        logger.warning("J-Quants APIキーが設定されていません")
        return None
    
    headers = {
        "X-API-KEY": api_key,
        "Content-Type": "application/json",
    }
    
    url = f"{BASE_URL}{endpoint}"
    
    try:
        resp = requests.get(url, headers=headers, params=params, timeout=30)
        resp.raise_for_status()
        return resp.json()
    except requests.exceptions.HTTPError as e:
        logger.error(f"J-Quants API HTTPエラー: {e} (URL: {url})")
        return None
    except Exception as e:
        logger.error(f"J-Quants API エラー: {e}")
        return None


def fetch_listed_info(date: str = None) -> pd.DataFrame | None:
    """
    上場銘柄一覧を取得する。
    
    Args:
        date: 日付（YYYY-MM-DD形式）。Noneなら最新。
    
    Returns:
        銘柄情報のDataFrame
    """
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_file = CACHE_DIR / "jquants_listed_info.json"
    
    # キャッシュ確認（1日有効）
    if cache_file.exists():
        mtime = datetime.fromtimestamp(cache_file.stat().st_mtime)
        if datetime.now() - mtime < timedelta(hours=24):
            try:
                with open(cache_file, "r") as f:
                    data = json.load(f)
                df = pd.DataFrame(data)
                logger.info(f"J-Quants 銘柄情報キャッシュロード: {len(df)} 銘柄")
                return df
            except Exception:
                pass
    
    params = {}
    if date:
        params["date"] = date
    
    result = _api_request("/listed/info", params)
    if result and "info" in result:
        info_list = result["info"]
        # ページネーション対応
        while "pagination_key" in result:
            params["pagination_key"] = result["pagination_key"]
            result = _api_request("/listed/info", params)
            if result and "info" in result:
                info_list.extend(result["info"])
            else:
                break
        
        # キャッシュ保存
        with open(cache_file, "w", encoding="utf-8") as f:
            json.dump(info_list, f, ensure_ascii=False, indent=2)
        
        df = pd.DataFrame(info_list)
        logger.info(f"J-Quants 上場銘柄一覧取得: {len(df)} 銘柄")
        return df
    
    logger.warning("J-Quants 上場銘柄一覧の取得に失敗しました")
    return None


def get_nikkei225_tickers() -> list[str]:
    """
    日経225構成銘柄のティッカーリストを取得する。
    
    まずJ-Quants APIから取得を試み、失敗したらハードコードリストを使用。
    """
    # J-Quants APIから上場銘柄一覧を取得して日経225をフィルタ
    try:
        listed = fetch_listed_info()
        if listed is not None and not listed.empty:
            # 日経225セクター区分でフィルタリング
            # J-Quants APIの listed/info には "MarketCodeName" 等のフィールドがある
            # 日経225構成かどうかは直接は分からないので、ハードコードリストと照合
            valid_codes = set(listed["Code"].str[:4].tolist()) if "Code" in listed.columns else set()
            if valid_codes:
                # ハードコードリストのうち、実際に上場しているものだけ返す
                result = [t for t in NIKKEI225_TICKERS if t in valid_codes]
                if len(result) >= 200:
                    logger.info(f"日経225銘柄: {len(result)} 銘柄 (J-Quants検証済み)")
                    return result
    except Exception as e:
        logger.warning(f"J-Quants APIでの銘柄検証に失敗: {e}")
    
    logger.info(f"日経225銘柄: {len(NIKKEI225_TICKERS)} 銘柄 (ハードコードリスト使用)")
    return NIKKEI225_TICKERS


def get_nikkei225_info() -> dict[str, dict]:
    """
    日経225銘柄の名前・セクター情報を取得する。
    
    Returns:
        {code: {name, sector, industry}} の辞書
    """
    result = {}
    
    # J-Quants APIから取得を試みる
    listed = fetch_listed_info()
    if listed is not None and not listed.empty:
        n225_set = set(NIKKEI225_TICKERS)
        for _, row in listed.iterrows():
            code = str(row.get("Code", ""))[:4]
            if code in n225_set:
                result[code] = {
                    "name": row.get("CompanyName", code),
                    "sector": row.get("Sector33CodeName", "N/A"),
                    "industry": row.get("Sector17CodeName", "N/A"),
                }
    
    if result:
        logger.info(f"J-Quants銘柄情報取得: {len(result)} 銘柄")
    
    return result


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    
    print("=== J-Quants API テスト ===")
    print(f"APIキー: {'設定済み' if _get_api_key() else '未設定'}")
    
    tickers = get_nikkei225_tickers()
    print(f"\n日経225銘柄数: {len(tickers)}")
    print(f"先頭10銘柄: {tickers[:10]}")
    
    info = get_nikkei225_info()
    print(f"\n銘柄情報取得: {len(info)} 銘柄")
    for code in list(info.keys())[:5]:
        print(f"  {code}: {info[code]}")
