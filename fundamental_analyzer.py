"""
fundamental_analyzer.py - ファンダメンタル分析モジュール

yfinanceと株探スクレイピングを使用して、
PER, PBR, 配当利回り, 時価総額, 信用倍率 を取得し、
バリュエーション判定を行う。
"""

import json
import logging
import time
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import requests
from bs4 import BeautifulSoup
import yfinance as yf

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).parent
CACHE_DIR = BASE_DIR / "data" / "cache"
FUNDAMENTAL_CACHE = CACHE_DIR / "fundamentals.json"


def _load_cache() -> dict:
    """ファンダメンタルキャッシュを読み込み（24時間有効）"""
    if FUNDAMENTAL_CACHE.exists():
        mtime = datetime.fromtimestamp(FUNDAMENTAL_CACHE.stat().st_mtime)
        if datetime.now() - mtime < timedelta(hours=24):
            try:
                with open(FUNDAMENTAL_CACHE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                logger.info(f"ファンダメンタルキャッシュロード: {len(data)} 銘柄")
                return data
            except Exception:
                pass
    return {}


def _save_cache(data: dict):
    """ファンダメンタルキャッシュを保存"""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    try:
        with open(FUNDAMENTAL_CACHE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        logger.info(f"ファンダメンタルキャッシュ保存: {len(data)} 銘柄")
    except Exception as e:
        logger.warning(f"キャッシュ保存エラー: {e}")


def fetch_yf_fundamentals(ticker: str) -> dict:
    """
    yfinanceから1銘柄のファンダメンタルデータを取得。

    Returns:
        dict: per, pbr, dividend_yield, market_cap, etc.
    """
    yf_ticker = f"{ticker}.T" if not ticker.endswith(".T") else ticker
    code = ticker.replace(".T", "")

    try:
        stock = yf.Ticker(yf_ticker)
        info = stock.info

        per = info.get("trailingPE") or info.get("forwardPE")
        pbr = info.get("priceToBook")
        div_yield = info.get("dividendYield")
        market_cap = info.get("marketCap")
        eps = info.get("trailingEps")
        bps = info.get("bookValue")

        return {
            "ticker": code,
            "per": _safe_float(per),
            "pbr": _safe_float(pbr),
            "dividend_yield": _safe_float(div_yield, pct=True),
            "market_cap": market_cap,
            "market_cap_b": round(market_cap / 1e9, 1) if market_cap else None,
            "eps": _safe_float(eps),
            "bps": _safe_float(bps),
        }
    except Exception as e:
        logger.debug(f"{code} yfinance取得エラー: {e}")
        return {"ticker": code}


def _safe_float(val, pct: bool = False) -> float | None:
    """安全にfloat変換。pct=Trueなら100倍して%表示用に。"""
    if val is None:
        return None
    try:
        v = float(val)
        if np.isnan(v) or np.isinf(v):
            return None
        if pct:
            v = round(v * 100, 2)
        else:
            v = round(v, 2)
        return v
    except (ValueError, TypeError):
        return None


def fetch_margin_ratio(ticker: str) -> float | None:
    """
    株探から信用倍率を取得する。

    信用倍率 = 信用買い残 / 信用売り残
    < 1.0 は売り残が多い = 買い圧力の蓄積
    """
    code = ticker.replace(".T", "")
    url = f"https://kabutan.jp/stock/kabuka?code={code}&ashi=day"

    try:
        headers = {
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                          "AppleWebKit/537.36 (KHTML, like Gecko) "
                          "Chrome/120.0.0.0 Safari/537.36",
        }
        resp = requests.get(url, headers=headers, timeout=10)
        resp.raise_for_status()
        resp.encoding = "utf-8"

        soup = BeautifulSoup(resp.text, "html.parser")

        # 信用残テーブルを探す
        tables = soup.find_all("table")
        for table in tables:
            text = table.get_text()
            if "信用倍率" in text or "信用買残" in text:
                rows = table.find_all("tr")
                for row in rows:
                    cells = row.find_all(["td", "th"])
                    for i, cell in enumerate(cells):
                        if "信用倍率" in cell.get_text():
                            if i + 1 < len(cells):
                                ratio_text = cells[i + 1].get_text().strip()
                                ratio_text = ratio_text.replace(",", "").replace("倍", "")
                                try:
                                    return float(ratio_text)
                                except ValueError:
                                    pass
        return None
    except Exception as e:
        logger.debug(f"{code} 信用倍率取得エラー: {e}")
        return None


def batch_fetch_fundamentals(
    tickers: list[str],
    include_margin: bool = True,
    sleep_sec: float = 0.5,
    max_margin_fetch: int = 50,
) -> dict[str, dict]:
    """
    全銘柄のファンダメンタルデータを一括取得する。
    24時間キャッシュあり。

    Args:
        tickers: 銘柄コードリスト
        include_margin: 信用倍率も取得するか
        sleep_sec: API間の待機秒数
        max_margin_fetch: 信用倍率取得の最大銘柄数

    Returns:
        {ticker: {per, pbr, dividend_yield, ...}} の辞書
    """
    cached = _load_cache()
    if cached and len(cached) >= len(tickers) * 0.8:
        return cached

    results = {}
    total = len(tickers)

    for i, ticker in enumerate(tickers):
        code = ticker.replace(".T", "")

        # yfinance取得
        data = fetch_yf_fundamentals(code)

        # 信用倍率（上位銘柄のみ、速度のため制限）
        if include_margin and i < max_margin_fetch:
            margin = fetch_margin_ratio(code)
            data["margin_ratio"] = margin
        else:
            data["margin_ratio"] = None

        results[code] = data

        if (i + 1) % 20 == 0:
            logger.info(f"ファンダメンタル取得: {i + 1}/{total}")

        time.sleep(sleep_sec)

    # キャッシュ保存
    _save_cache(results)

    logger.info(f"ファンダメンタル取得完了: {len(results)} 銘柄")
    return results


def compute_fundamental_score(data: dict) -> tuple[int, list[str]]:
    """
    ファンダメンタル指標からスコアと理由リストを計算する。
    """
    score = 0
    reasons = []

    per = data.get("per")
    if per is not None:
        if 0 < per < 10:
            score += 4
            reasons.append(f"💰 PER {per:.1f} (超割安)")
        elif 0 < per < 15:
            score += 3
            reasons.append(f"💰 PER {per:.1f} (割安)")
        elif per > 40:
            score -= 2
            reasons.append(f"💸 PER {per:.1f} (割高)")

    pbr = data.get("pbr")
    if pbr is not None:
        if 0 < pbr < 0.7:
            score += 4
            reasons.append(f"💎 PBR {pbr:.2f} (超割安)")
        elif 0 < pbr < 1.0:
            score += 3
            reasons.append(f"💎 PBR {pbr:.2f} (割安)")
        elif pbr > 5.0:
            score -= 1
            reasons.append(f"💸 PBR {pbr:.2f} (割高)")

    div_yield = data.get("dividend_yield")
    if div_yield is not None and div_yield > 0:
        if div_yield >= 4.0:
            score += 3
            reasons.append(f"🎯 配当利回り {div_yield:.1f}% (高配当)")
        elif div_yield >= 3.0:
            score += 2
            reasons.append(f"🎯 配当利回り {div_yield:.1f}%")

    margin = data.get("margin_ratio")
    if margin is not None:
        if 0 < margin < 1.0:
            score += 2
            reasons.append(f"📊 信用倍率 {margin:.2f} (売り残多い=買い圧蓄積)")
        elif margin > 5.0:
            score -= 1
            reasons.append(f"📉 信用倍率 {margin:.2f} (買い残過多)")

    return score, reasons


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    print("=== ファンダメンタル取得テスト ===")

    test_tickers = ["7203", "8306", "6758", "9984", "4502"]
    for t in test_tickers:
        data = fetch_yf_fundamentals(t)
        margin = fetch_margin_ratio(t)
        data["margin_ratio"] = margin

        print(f"\n{t}:")
        for k, v in data.items():
            print(f"  {k}: {v}")

        score, reasons = compute_fundamental_score(data)
        print(f"  ファンダスコア: {score}")
        for r in reasons:
            print(f"    {r}")
