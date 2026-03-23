"""
technical_indicators.py - テクニカル分析モジュール

MACD, GoldenCross/DeathCross, RSI, ボリンジャーバンド を計算し、
各銘柄の売買シグナルを一括判定する。
"""

import logging
import pandas as pd
import numpy as np

logger = logging.getLogger(__name__)


# ============================
# 個別指標の計算関数
# ============================

def compute_macd(
    series: pd.Series,
    fast: int = 12,
    slow: int = 26,
    signal: int = 9,
) -> dict:
    """
    MACD (Moving Average Convergence Divergence) を計算する。

    Returns:
        dict: macd, signal, histogram, macd_gc (GC発生), macd_dc (DC発生)
    """
    ema_fast = series.ewm(span=fast, adjust=False).mean()
    ema_slow = series.ewm(span=slow, adjust=False).mean()
    macd_line = ema_fast - ema_slow
    signal_line = macd_line.ewm(span=signal, adjust=False).mean()
    histogram = macd_line - signal_line

    # MACD GC/DC: MACDラインがシグナルラインをクロス
    prev_macd = macd_line.shift(1)
    prev_signal = signal_line.shift(1)

    macd_gc = (prev_macd <= prev_signal) & (macd_line > signal_line)
    macd_dc = (prev_macd >= prev_signal) & (macd_line < signal_line)

    return {
        "macd": macd_line,
        "macd_signal": signal_line,
        "macd_histogram": histogram,
        "macd_gc": macd_gc,
        "macd_dc": macd_dc,
    }


def compute_golden_death_cross(
    series: pd.Series,
    short_period: int = 5,
    long_period: int = 25,
) -> dict:
    """
    ゴールデンクロス / デスクロスを検出する。

    GC: 短期MAが長期MAを下から上へ抜ける
    DC: 短期MAが長期MAを上から下へ抜ける

    Returns:
        dict: ma_short, ma_long, golden_cross, death_cross
    """
    ma_short = series.rolling(window=short_period).mean()
    ma_long = series.rolling(window=long_period).mean()

    prev_short = ma_short.shift(1)
    prev_long = ma_long.shift(1)

    gc = (prev_short <= prev_long) & (ma_short > ma_long)
    dc = (prev_short >= prev_long) & (ma_short < ma_long)

    return {
        "gc_ma_short": ma_short,
        "gc_ma_long": ma_long,
        "golden_cross": gc,
        "death_cross": dc,
    }


def compute_rsi(series: pd.Series, period: int = 14) -> pd.Series:
    """
    RSI (Relative Strength Index) を計算する。

    Returns:
        RSI (0-100)
    """
    delta = series.diff()
    gain = delta.where(delta > 0, 0.0)
    loss = (-delta).where(delta < 0, 0.0)

    avg_gain = gain.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()

    rs = avg_gain / avg_loss.replace(0, np.nan)
    rsi = 100 - (100 / (1 + rs))
    return rsi


def compute_bollinger_bands(
    series: pd.Series,
    period: int = 20,
    num_std: float = 2.0,
) -> dict:
    """
    ボリンジャーバンドを計算する。

    Returns:
        dict: bb_middle, bb_upper, bb_lower, bb_width, bb_position
    """
    middle = series.rolling(window=period).mean()
    std = series.rolling(window=period).std()
    upper = middle + num_std * std
    lower = middle - num_std * std

    # バンド幅（ボラティリティ）
    width = (upper - lower) / middle * 100

    # 価格のバンド内位置 (0-100, 100=上限, 0=下限)
    position = (series - lower) / (upper - lower) * 100

    return {
        "bb_middle": middle,
        "bb_upper": upper,
        "bb_lower": lower,
        "bb_width": width,
        "bb_position": position,
    }


# ============================
# 統合分析関数
# ============================

def analyze_single_stock(df: pd.DataFrame, close_col: str = "close") -> dict:
    """
    1銘柄のOHLCVデータに対して全テクニカル指標を計算し、
    最新日のシグナルをまとめて返す。

    Args:
        df: OHLCVデータ（close列必須、時系列順）
        close_col: 終値カラム名

    Returns:
        dict: 全テクニカル指標の最新値
    """
    if len(df) < 30:
        return {}

    close = df[close_col]

    # MACD
    macd_data = compute_macd(close)
    # GC/DC (5日/25日)
    gc_dc_data = compute_golden_death_cross(close, 5, 25)
    # RSI
    rsi = compute_rsi(close)
    # ボリンジャーバンド
    bb_data = compute_bollinger_bands(close)

    latest_idx = -1
    result = {}

    try:
        # MACD値
        result["macd"] = _safe_round(macd_data["macd"].iloc[latest_idx], 2)
        result["macd_signal"] = _safe_round(macd_data["macd_signal"].iloc[latest_idx], 2)
        result["macd_histogram"] = _safe_round(macd_data["macd_histogram"].iloc[latest_idx], 2)
        result["macd_gc"] = bool(macd_data["macd_gc"].iloc[latest_idx])
        result["macd_dc"] = bool(macd_data["macd_dc"].iloc[latest_idx])

        # 直近5日以内のMACD GC/DC
        result["macd_gc_recent"] = bool(macd_data["macd_gc"].iloc[-5:].any())
        result["macd_dc_recent"] = bool(macd_data["macd_dc"].iloc[-5:].any())

        # GC/DC (MA5/MA25)
        result["golden_cross"] = bool(gc_dc_data["golden_cross"].iloc[latest_idx])
        result["death_cross"] = bool(gc_dc_data["death_cross"].iloc[latest_idx])
        result["gc_recent"] = bool(gc_dc_data["golden_cross"].iloc[-5:].any())
        result["dc_recent"] = bool(gc_dc_data["death_cross"].iloc[-5:].any())

        # RSI
        result["rsi"] = _safe_round(rsi.iloc[latest_idx], 1)
        result["rsi_oversold"] = result["rsi"] is not None and result["rsi"] < 30
        result["rsi_overbought"] = result["rsi"] is not None and result["rsi"] > 70

        # ボリンジャーバンド
        result["bb_upper"] = _safe_round(bb_data["bb_upper"].iloc[latest_idx], 1)
        result["bb_lower"] = _safe_round(bb_data["bb_lower"].iloc[latest_idx], 1)
        result["bb_width"] = _safe_round(bb_data["bb_width"].iloc[latest_idx], 2)
        result["bb_position"] = _safe_round(bb_data["bb_position"].iloc[latest_idx], 1)

        # テクニカルシグナル判定
        result["tech_signal"] = _determine_tech_signal(result)

    except Exception as e:
        logger.debug(f"テクニカル指標計算エラー: {e}")

    return result


def _safe_round(val, digits: int):
    """NaN/None安全なround"""
    if val is None or (isinstance(val, float) and np.isnan(val)):
        return None
    return round(float(val), digits)


def _determine_tech_signal(indicators: dict) -> str:
    """テクニカル指標からシグナルを判定"""
    signals = []

    # 強力買いシグナル
    if indicators.get("macd_gc") or indicators.get("macd_gc_recent"):
        signals.append("MACD_GC")
    if indicators.get("golden_cross") or indicators.get("gc_recent"):
        signals.append("GC")
    if indicators.get("rsi_oversold"):
        signals.append("RSI_OVERSOLD")

    # 強力売りシグナル
    if indicators.get("macd_dc") or indicators.get("macd_dc_recent"):
        signals.append("MACD_DC")
    if indicators.get("death_cross") or indicators.get("dc_recent"):
        signals.append("DC")
    if indicators.get("rsi_overbought"):
        signals.append("RSI_OVERBOUGHT")

    buy_count = sum(1 for s in signals if s in ("MACD_GC", "GC", "RSI_OVERSOLD"))
    sell_count = sum(1 for s in signals if s in ("MACD_DC", "DC", "RSI_OVERBOUGHT"))

    if buy_count >= 2:
        return "🟢 強い買い"
    elif buy_count == 1 and sell_count == 0:
        return "🟡 買い"
    elif sell_count >= 2:
        return "🔴 強い売り"
    elif sell_count == 1 and buy_count == 0:
        return "🟠 売り"
    else:
        return "⚪ 中立"


def compute_tech_score(indicators: dict) -> tuple[int, list[str]]:
    """
    テクニカル指標からスコアと理由リストを計算する。
    （app.pyの統合スコアリングで使用）
    """
    score = 0
    reasons = []

    if indicators.get("macd_gc") or indicators.get("macd_gc_recent"):
        score += 6
        reasons.append("📈 MACD ゴールデンクロス")
    elif indicators.get("macd_dc") or indicators.get("macd_dc_recent"):
        score -= 4
        reasons.append("📉 MACD デッドクロス")

    if indicators.get("golden_cross") or indicators.get("gc_recent"):
        score += 5
        reasons.append("✨ ゴールデンクロス (MA5×MA25)")
    elif indicators.get("death_cross") or indicators.get("dc_recent"):
        score -= 5
        reasons.append("💀 デッドクロス (MA5×MA25)")

    rsi = indicators.get("rsi")
    if rsi is not None:
        if rsi < 30:
            score += 4
            reasons.append(f"📊 RSI {rsi:.0f} (売られすぎ)")
        elif rsi < 40:
            score += 2
            reasons.append(f"📊 RSI {rsi:.0f} (やや割安)")
        elif rsi > 70:
            score -= 3
            reasons.append(f"📊 RSI {rsi:.0f} (買われすぎ)")

    bb_pos = indicators.get("bb_position")
    if bb_pos is not None:
        if bb_pos < 10:
            score += 3
            reasons.append("📉 BB下限付近（反発期待）")
        elif bb_pos > 95:
            score -= 2
            reasons.append("📈 BB上限付近（過熱注意）")

    return score, reasons


# ============================
# バッチ処理
# ============================

def batch_technical_analysis(
    stock_data: dict[str, pd.DataFrame],
) -> dict[str, dict]:
    """
    全銘柄のテクニカル指標を一括計算する。

    Args:
        stock_data: {ticker: ohlcv_df} の辞書

    Returns:
        {ticker: {macd, rsi, golden_cross, ...}} の辞書
    """
    results = {}

    for ticker, df in stock_data.items():
        try:
            df.columns = [c.lower().replace(" ", "_") for c in df.columns]
            if "close" not in df.columns:
                continue

            indicators = analyze_single_stock(df, "close")
            if indicators:
                results[ticker] = indicators
        except Exception as e:
            logger.debug(f"{ticker} テクニカル分析エラー: {e}")

    logger.info(f"テクニカル分析完了: {len(results)} 銘柄")
    return results


if __name__ == "__main__":
    import yfinance as yf

    logging.basicConfig(level=logging.INFO)

    print("=== テクニカル指標テスト: トヨタ (7203.T) ===")
    stock = yf.Ticker("7203.T")
    df = stock.history(period="6mo")
    df.columns = [c.lower().replace(" ", "_") for c in df.columns]

    result = analyze_single_stock(df)
    for k, v in result.items():
        print(f"  {k}: {v}")

    score, reasons = compute_tech_score(result)
    print(f"\nテクニカルスコア: {score}")
    for r in reasons:
        print(f"  {r}")
