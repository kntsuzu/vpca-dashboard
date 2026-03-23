"""
stage_engine.py - VPCA ステージ判定エンジン

移動平均線3本の並び順と価格（出来高）位置の組み合わせにより、
価格6ステージ × 出来高6ステージ の分類を行う。

【価格ステージ】
  ステージ1: 上昇序盤  - MA並び順: 短期>中期>長期, 価格が短期MA上
  ステージ2: 上昇中盤  - MA並び順: 短期>中期>長期, 価格が中期〜短期MA間
  ステージ3: 上昇終盤  - MA並び順の崩れ始め（短期が中期を下抜け等）
  ステージ4: 下降序盤  - MA並び順: 長期>中期>短期, 価格が長期MA下方
  ステージ5: 下降中盤  - MA並び順: 長期>中期>短期, 価格が更に下降
  ステージ6: 下降終盤  - MA並び順の崩れ始め（短期が中期を上抜け等）

【出来高ステージ】
  同様のロジックを出来高と出来高移動平均線で適用。
"""

import logging
from typing import Literal

import pandas as pd
import numpy as np

logger = logging.getLogger(__name__)

# デフォルト移動平均線期間
DEFAULT_SHORT_PERIOD = 5
DEFAULT_MID_PERIOD = 25
DEFAULT_LONG_PERIOD = 75

# ステージ定義
PRICE_STAGES = {
    1: {"name": "上昇序盤", "label": "P1-上昇序盤", "color": "#00C851", "bg": "#E8F5E9"},
    2: {"name": "上昇中盤", "label": "P2-上昇中盤", "color": "#8BC34A", "bg": "#F1F8E9"},
    3: {"name": "上昇終盤", "label": "P3-上昇終盤", "color": "#FFC107", "bg": "#FFF8E1"},
    4: {"name": "下降序盤", "label": "P4-下降序盤", "color": "#FF9800", "bg": "#FFF3E0"},
    5: {"name": "下降中盤", "label": "P5-下降中盤", "color": "#F44336", "bg": "#FFEBEE"},
    6: {"name": "下降終盤", "label": "P6-下降終盤", "color": "#9C27B0", "bg": "#F3E5F5"},
}

VOLUME_STAGES = {
    1: {"name": "増加序盤", "label": "V1-増加序盤", "color": "#00C851", "bg": "#E8F5E9"},
    2: {"name": "増加中盤", "label": "V2-増加中盤", "color": "#8BC34A", "bg": "#F1F8E9"},
    3: {"name": "増加終盤", "label": "V3-増加終盤", "color": "#FFC107", "bg": "#FFF8E1"},
    4: {"name": "減少序盤", "label": "V4-減少序盤", "color": "#FF9800", "bg": "#FFF3E0"},
    5: {"name": "減少中盤", "label": "V5-減少中盤", "color": "#F44336", "bg": "#FFEBEE"},
    6: {"name": "減少終盤", "label": "V6-減少終盤", "color": "#9C27B0", "bg": "#F3E5F5"},
}


def compute_moving_averages(
    series: pd.Series,
    short: int = DEFAULT_SHORT_PERIOD,
    mid: int = DEFAULT_MID_PERIOD,
    long: int = DEFAULT_LONG_PERIOD,
) -> tuple[pd.Series, pd.Series, pd.Series]:
    """
    単純移動平均線3本を計算する。
    
    Returns:
        (短期MA, 中期MA, 長期MA)
    """
    ma_short = series.rolling(window=short, min_periods=short).mean()
    ma_mid = series.rolling(window=mid, min_periods=mid).mean()
    ma_long = series.rolling(window=long, min_periods=long).mean()
    return ma_short, ma_mid, ma_long


def get_ma_order(ma_s: float, ma_m: float, ma_l: float) -> tuple[int, int, int]:
    """
    MA3本の並び順を返す。
    1=短期, 2=中期, 3=長期 として、大きい順に並べた時のタプルを返す。
    例: 短期 > 中期 > 長期 → (1, 2, 3)
    """
    vals = [(ma_s, 1), (ma_m, 2), (ma_l, 3)]
    vals.sort(key=lambda x: x[0], reverse=True)
    return tuple(v[1] for v in vals)


def classify_price_stage(
    df: pd.DataFrame,
    close_col: str = "close",
    short: int = DEFAULT_SHORT_PERIOD,
    mid: int = DEFAULT_MID_PERIOD,
    long: int = DEFAULT_LONG_PERIOD,
) -> pd.DataFrame:
    """
    価格ステージを判定する。
    
    DataFrameに以下のカラムを追加:
      - price_ma_short, price_ma_mid, price_ma_long
      - price_stage (1-6)
      - price_stage_name (日本語名)
    
    Args:
        df: OHLCVデータ（close列必須）
        close_col: 終値カラム名
        short, mid, long: MA期間
    
    Returns:
        ステージ情報が追加されたDataFrame
    """
    df = df.copy()
    
    ma_s, ma_m, ma_l = compute_moving_averages(df[close_col], short, mid, long)
    df["price_ma_short"] = ma_s
    df["price_ma_mid"] = ma_m
    df["price_ma_long"] = ma_l
    
    stages = []
    for i in range(len(df)):
        price = df[close_col].iloc[i]
        s = ma_s.iloc[i]
        m = ma_m.iloc[i]
        l = ma_l.iloc[i]
        
        if pd.isna(s) or pd.isna(m) or pd.isna(l):
            stages.append(None)
            continue
        
        order = get_ma_order(s, m, l)
        stage = _determine_price_stage(price, s, m, l, order)
        stages.append(stage)
    
    df["price_stage"] = stages
    df["price_stage_name"] = df["price_stage"].map(
        lambda x: PRICE_STAGES[x]["name"] if x and x in PRICE_STAGES else None
    )
    
    return df


def _determine_price_stage(
    price: float, ma_s: float, ma_m: float, ma_l: float,
    order: tuple[int, int, int],
) -> int:
    """
    価格ステージを決定するコアロジック。
    
    移動平均線の並び順と価格位置の組み合わせにより判定:
    
    ■ パーフェクトオーダー（上昇）: 短期 > 中期 > 長期 = (1,2,3)
      - 価格 >= 短期MA → ステージ1（上昇序盤）
      - 中期MA <= 価格 < 短期MA → ステージ2（上昇中盤）  
      - 価格 < 中期MA → ステージ2（上昇中盤、まだ崩れていない）
    
    ■ 上昇崩れ: 中期 > 短期 > 長期 = (2,1,3) 等
      → ステージ3（上昇終盤）
    
    ■ パーフェクトオーダー（下降）: 長期 > 中期 > 短期 = (3,2,1)
      - 価格 <= 短期MA → ステージ5（下降中盤）
      - 中期MA >= 価格 > 短期MA → ステージ4（下降序盤）
      - 価格 > 中期MA → ステージ4（下降序盤）
    
    ■ 下降崩れ: 中期 > 長期 > 短期 = (2,3,1) 等
      → ステージ6（下降終盤）
    """
    
    # ===== パーフェクトオーダー（上昇）: 短期 > 中期 > 長期 =====
    if order == (1, 2, 3):
        if price >= ma_s:
            return 1  # 上昇序盤: 価格が短期MAの上
        elif price >= ma_m:
            return 2  # 上昇中盤: 価格が中期MA〜短期MA間
        else:
            return 2  # 上昇中盤: MAはまだパーフェクトオーダー
    
    # ===== 上昇崩れ始め =====
    # 中期 > 短期 > 長期：短期が中期を下抜け
    if order == (2, 1, 3):
        return 3  # 上昇終盤
    
    # 短期 > 長期 > 中期：中期が長期を下抜け
    if order == (1, 3, 2):
        return 3  # 上昇終盤
    
    # ===== パーフェクトオーダー（下降）: 長期 > 中期 > 短期 =====
    if order == (3, 2, 1):
        if price <= ma_s:
            return 5  # 下降中盤: 価格が短期MAの下
        elif price <= ma_m:
            return 4  # 下降序盤: 価格が短期MA〜中期MA間
        else:
            return 4  # 下降序盤
    
    # ===== 下降崩れ始め =====
    # 中期 > 長期 > 短期：短期が上向き始め
    if order == (2, 3, 1):
        return 6  # 下降終盤
    
    # 長期 > 短期 > 中期：短期が中期を上抜け
    if order == (3, 1, 2):
        return 6  # 下降終盤
    
    # フォールバック（あり得ないが安全策）
    if price >= ma_m:
        return 3
    else:
        return 6


def classify_volume_stage(
    df: pd.DataFrame,
    volume_col: str = "volume",
    short: int = DEFAULT_SHORT_PERIOD,
    mid: int = DEFAULT_MID_PERIOD,
    long: int = DEFAULT_LONG_PERIOD,
) -> pd.DataFrame:
    """
    出来高ステージを判定する。
    
    DataFrameに以下のカラムを追加:
      - vol_ma_short, vol_ma_mid, vol_ma_long
      - volume_stage (1-6)
      - volume_stage_name (日本語名)
    """
    df = df.copy()
    
    ma_s, ma_m, ma_l = compute_moving_averages(df[volume_col], short, mid, long)
    df["vol_ma_short"] = ma_s
    df["vol_ma_mid"] = ma_m
    df["vol_ma_long"] = ma_l
    
    stages = []
    for i in range(len(df)):
        vol = df[volume_col].iloc[i]
        s = ma_s.iloc[i]
        m = ma_m.iloc[i]
        l_val = ma_l.iloc[i]
        
        if pd.isna(s) or pd.isna(m) or pd.isna(l_val):
            stages.append(None)
            continue
        
        order = get_ma_order(s, m, l_val)
        stage = _determine_volume_stage(vol, s, m, l_val, order)
        stages.append(stage)
    
    df["volume_stage"] = stages
    df["volume_stage_name"] = df["volume_stage"].map(
        lambda x: VOLUME_STAGES[x]["name"] if x and x in VOLUME_STAGES else None
    )
    
    return df


def _determine_volume_stage(
    volume: float, ma_s: float, ma_m: float, ma_l: float,
    order: tuple[int, int, int],
) -> int:
    """
    出来高ステージを決定するコアロジック。
    価格ステージと同じ構造を出来高に適用。
    
    増加 = 上昇, 減少 = 下降 に対応
    """
    # パーフェクトオーダー（増加）: 短期 > 中期 > 長期
    if order == (1, 2, 3):
        if volume >= ma_s:
            return 1  # 増加序盤
        elif volume >= ma_m:
            return 2  # 増加中盤
        else:
            return 2  # 増加中盤
    
    # 増加崩れ
    if order == (2, 1, 3):
        return 3  # 増加終盤
    if order == (1, 3, 2):
        return 3  # 増加終盤
    
    # パーフェクトオーダー（減少）: 長期 > 中期 > 短期
    if order == (3, 2, 1):
        if volume <= ma_s:
            return 5  # 減少中盤
        elif volume <= ma_m:
            return 4  # 減少序盤
        else:
            return 4  # 減少序盤
    
    # 減少崩れ
    if order == (2, 3, 1):
        return 6  # 減少終盤
    if order == (3, 1, 2):
        return 6  # 減少終盤
    
    # フォールバック
    if volume >= ma_m:
        return 3
    else:
        return 6


def classify_all_stages(
    df: pd.DataFrame,
    close_col: str = "close",
    volume_col: str = "volume",
    short: int = DEFAULT_SHORT_PERIOD,
    mid: int = DEFAULT_MID_PERIOD,
    long: int = DEFAULT_LONG_PERIOD,
) -> pd.DataFrame:
    """
    価格ステージと出来高ステージを同時に判定する。
    """
    df = classify_price_stage(df, close_col, short, mid, long)
    df = classify_volume_stage(df, volume_col, short, mid, long)
    return df


def batch_classify(
    stock_data: dict[str, pd.DataFrame],
    short: int = DEFAULT_SHORT_PERIOD,
    mid: int = DEFAULT_MID_PERIOD,
    long: int = DEFAULT_LONG_PERIOD,
) -> pd.DataFrame:
    """
    全銘柄のステージを一括判定し、最新日のステージサマリーを返す。
    
    Args:
        stock_data: {ticker: DataFrame} の辞書
    
    Returns:
        全銘柄の最新ステージ情報DataFrame
        columns: [ticker, close, volume, price_stage, price_stage_name,
                  volume_stage, volume_stage_name, ...]
    """
    results = []
    
    for ticker, df in stock_data.items():
        try:
            # カラム名の正規化
            df.columns = [c.lower().replace(" ", "_") for c in df.columns]
            
            # close, volume カラム確認
            close_col = "close"
            volume_col = "volume"
            
            if close_col not in df.columns or volume_col not in df.columns:
                logger.warning(f"{ticker}: close/volume カラムなし、スキップ")
                continue
            
            if len(df) < long:
                logger.debug(f"{ticker}: データ不足 ({len(df)} < {long})、スキップ")
                continue
            
            classified = classify_all_stages(df, close_col, volume_col, short, mid, long)
            
            # 最新行を取得
            latest = classified.iloc[-1]
            
            if pd.isna(latest.get("price_stage")) or pd.isna(latest.get("volume_stage")):
                continue
            
            results.append({
                "ticker": ticker,
                "close": latest[close_col],
                "volume": int(latest[volume_col]),
                "price_stage": int(latest["price_stage"]),
                "price_stage_name": latest["price_stage_name"],
                "volume_stage": int(latest["volume_stage"]),
                "volume_stage_name": latest["volume_stage_name"],
                "price_ma_short": round(latest["price_ma_short"], 1),
                "price_ma_mid": round(latest["price_ma_mid"], 1),
                "price_ma_long": round(latest["price_ma_long"], 1),
                "vol_ma_short": int(latest["vol_ma_short"]),
                "vol_ma_mid": int(latest["vol_ma_mid"]),
                "vol_ma_long": int(latest["vol_ma_long"]),
            })
        except Exception as e:
            logger.error(f"{ticker} の処理エラー: {e}")
            continue
    
    result_df = pd.DataFrame(results)
    if not result_df.empty:
        result_df = result_df.sort_values("ticker").reset_index(drop=True)
    
    logger.info(f"ステージ判定完了: {len(result_df)} 銘柄")
    return result_df


def detect_stage_transitions(
    stock_data: dict[str, pd.DataFrame],
    lookback_days: int = 1,
    short: int = DEFAULT_SHORT_PERIOD,
    mid: int = DEFAULT_MID_PERIOD,
    long: int = DEFAULT_LONG_PERIOD,
) -> pd.DataFrame:
    """
    ステージ遷移を検出する（初動検知）。
    
    直近で価格ステージまたは出来高ステージが変化した銘柄を抽出。
    
    Returns:
        遷移情報DataFrame:
        columns: [ticker, prev_price_stage, curr_price_stage, 
                  prev_volume_stage, curr_volume_stage, transition_type]
    """
    transitions = []
    
    for ticker, df in stock_data.items():
        try:
            df.columns = [c.lower().replace(" ", "_") for c in df.columns]
            
            if "close" not in df.columns or "volume" not in df.columns:
                continue
            if len(df) < long + lookback_days:
                continue
            
            classified = classify_all_stages(df, "close", "volume", short, mid, long)
            
            if len(classified) < lookback_days + 1:
                continue
            
            curr = classified.iloc[-1]
            prev = classified.iloc[-(lookback_days + 1)]
            
            if pd.isna(curr.get("price_stage")) or pd.isna(prev.get("price_stage")):
                continue
            
            p_changed = int(curr["price_stage"]) != int(prev["price_stage"])
            v_changed = int(curr["volume_stage"]) != int(prev["volume_stage"])
            
            if p_changed or v_changed:
                # 遷移タイプを判定
                transition_type = _classify_transition(
                    int(prev["price_stage"]), int(curr["price_stage"]),
                    int(prev["volume_stage"]), int(curr["volume_stage"]),
                )
                
                transitions.append({
                    "ticker": ticker,
                    "close": curr["close"],
                    "volume": int(curr["volume"]),
                    "prev_price_stage": int(prev["price_stage"]),
                    "curr_price_stage": int(curr["price_stage"]),
                    "prev_volume_stage": int(prev["volume_stage"]),
                    "curr_volume_stage": int(curr["volume_stage"]),
                    "price_changed": p_changed,
                    "volume_changed": v_changed,
                    "transition_type": transition_type,
                })
        except Exception as e:
            logger.debug(f"{ticker} の遷移検出エラー: {e}")
    
    result = pd.DataFrame(transitions)
    if not result.empty:
        result = result.sort_values("transition_type").reset_index(drop=True)
    
    return result


def _classify_transition(
    prev_p: int, curr_p: int, prev_v: int, curr_v: int
) -> str:
    """
    遷移に意味のあるラベルを付ける。
    """
    # 🔥 最も注目すべき初動パターン
    # 下降終盤→上昇序盤 + 出来高増加 = 底打ち反転
    if prev_p >= 5 and curr_p <= 2 and curr_v <= 2:
        return "🔥 底打ち反転（超注目）"
    
    # 上昇序盤に移行 + 出来高増加序盤
    if curr_p == 1 and curr_v == 1:
        return "🟢 強力上昇開始"
    
    if curr_p == 1:
        return "🟢 上昇序盤入り"
    
    if prev_p > curr_p and curr_p <= 2:
        return "🟡 上昇トレンド入り"
    
    # 下降開始
    if curr_p == 4 and prev_p <= 3:
        return "🔴 下降開始"
    
    if curr_p == 5:
        return "🔴 下降本格化"
    
    # 出来高変化のみ
    if prev_v >= 4 and curr_v <= 2:
        return "📊 出来高急増（資金流入）"
    
    if prev_v <= 2 and curr_v >= 4:
        return "📉 出来高激減（資金流出）"
    
    return "↔️ ステージ変化"


def get_stage_summary(result_df: pd.DataFrame) -> dict:
    """
    ステージ別の銘柄数サマリーを返す。
    """
    if result_df.empty:
        return {"price": {}, "volume": {}}
    
    price_counts = result_df["price_stage"].value_counts().to_dict()
    volume_counts = result_df["volume_stage"].value_counts().to_dict()
    
    return {
        "price": {
            int(k): {
                "count": int(v),
                "name": PRICE_STAGES.get(int(k), {}).get("name", "不明"),
                "color": PRICE_STAGES.get(int(k), {}).get("color", "#999"),
            }
            for k, v in price_counts.items()
        },
        "volume": {
            int(k): {
                "count": int(v),
                "name": VOLUME_STAGES.get(int(k), {}).get("name", "不明"),
                "color": VOLUME_STAGES.get(int(k), {}).get("color", "#999"),
            }
            for k, v in volume_counts.items()
        },
        "total": len(result_df),
    }


if __name__ == "__main__":
    # テスト用: ダミーデータでステージ判定
    import yfinance as yf
    
    logging.basicConfig(level=logging.INFO)
    
    print("=== ステージ判定テスト: トヨタ (7203.T) ===")
    stock = yf.Ticker("7203.T")
    df = stock.history(period="6mo")
    df.columns = [c.lower().replace(" ", "_") for c in df.columns]
    
    result = classify_all_stages(df)
    print(result[["close", "volume", "price_stage", "price_stage_name",
                   "volume_stage", "volume_stage_name"]].tail(10))
