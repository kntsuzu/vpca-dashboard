"""
app.py - VPCA Webダッシュボード (Flask)

出来高・価格サイクル分析の結果をリッチなWebダッシュボードで表示する。
"""

import os
import json
import logging
from datetime import datetime

from flask import Flask, render_template, jsonify, request, Response

from data_fetcher import bulk_fetch, get_ticker_list, fetch_bulk_info, get_stock_name, get_stock_info_from_master, STOCK_MASTER
from stage_engine import (
    batch_classify, detect_stage_transitions, get_stage_summary,
    PRICE_STAGES, VOLUME_STAGES,
)
from theme_analyzer import (
    fetch_popular_themes, fetch_market_news, analyze_theme_momentum,
    generate_theme_report, ai_deep_analysis,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

app = Flask(__name__)

# グローバルキャッシュ
_cache = {
    "stage_data": None,
    "transitions": None,
    "stock_info": {},
    "themes": None,
    "theme_analysis": None,
    "last_update": None,
}


def run_analysis(quick: bool = False):
    """全銘柄の分析を実行してキャッシュに保存"""
    logger.info("=== VPCA 分析開始 ===")
    start = datetime.now()
    
    # 1. データ取得
    tickers = get_ticker_list()
    if quick:
        tickers = tickers[:30]  # Quick mode: 30銘柄だけ
    
    logger.info(f"対象銘柄数: {len(tickers)}")
    stock_data = bulk_fetch(tickers, period="6mo", use_cache=quick)
    logger.info(f"データ取得完了: {len(stock_data)} 銘柄")
    
    # 2. ステージ判定
    stage_df = batch_classify(stock_data)
    logger.info(f"ステージ判定完了: {len(stage_df)} 銘柄")
    
    # 3. 銘柄名・セクター情報を追加
    stage_df["name"] = stage_df["ticker"].map(get_stock_name)
    stage_df["sector"] = stage_df["ticker"].map(
        lambda t: get_stock_info_from_master(t).get("sector", "N/A")
    )
    stage_df["industry"] = stage_df["ticker"].map(
        lambda t: get_stock_info_from_master(t).get("industry", "N/A")
    )
    
    # 4. ステージ遷移検出
    transitions = detect_stage_transitions(stock_data)
    if not transitions.empty:
        transitions["name"] = transitions["ticker"].map(get_stock_name)
    logger.info(f"遷移検出完了: {len(transitions)} 件")
    
    # 5. テーマ分析
    themes = fetch_popular_themes(limit=20)
    
    # キャッシュ更新
    _cache["stage_data"] = stage_df
    _cache["transitions"] = transitions
    _cache["themes"] = themes
    _cache["last_update"] = datetime.now().strftime("%Y/%m/%d %H:%M:%S")
    
    elapsed = (datetime.now() - start).total_seconds()
    logger.info(f"=== VPCA 分析完了 ({elapsed:.1f}秒) ===")


@app.route("/")
def index():
    """メインダッシュボードページ"""
    return render_template("index.html")


@app.route("/api/stages")
def api_stages():
    """全銘柄のステージ情報を返す"""
    if _cache["stage_data"] is None:
        return jsonify({"error": "データ未取得。/api/refresh を実行してください"}), 503
    
    df = _cache["stage_data"].copy()
    
    # フィルタリング
    price_stage = request.args.get("price_stage", type=int)
    volume_stage = request.args.get("volume_stage", type=int)
    
    if price_stage:
        df = df[df["price_stage"] == price_stage]
    if volume_stage:
        df = df[df["volume_stage"] == volume_stage]
    
    # ソート
    sort_by = request.args.get("sort", "ticker")
    sort_order = request.args.get("order", "asc")
    if sort_by in df.columns:
        df = df.sort_values(sort_by, ascending=(sort_order == "asc"))
    
    records = df.to_dict("records")
    
    # ステージ色情報を追加
    for r in records:
        ps = r.get("price_stage")
        vs = r.get("volume_stage")
        r["price_color"] = PRICE_STAGES.get(ps, {}).get("color", "#999")
        r["price_bg"] = PRICE_STAGES.get(ps, {}).get("bg", "#FFF")
        r["price_label"] = PRICE_STAGES.get(ps, {}).get("label", "")
        r["volume_color"] = VOLUME_STAGES.get(vs, {}).get("color", "#999")
        r["volume_bg"] = VOLUME_STAGES.get(vs, {}).get("bg", "#FFF")
        r["volume_label"] = VOLUME_STAGES.get(vs, {}).get("label", "")
    
    summary = get_stage_summary(_cache["stage_data"])
    
    return jsonify({
        "data": records,
        "summary": summary,
        "total": len(records),
        "last_update": _cache["last_update"],
    })


@app.route("/api/transitions")
def api_transitions():
    """ステージ遷移（初動）情報を返す"""
    if _cache["transitions"] is None:
        return jsonify({"error": "データ未取得"}), 503
    
    df = _cache["transitions"]
    return jsonify({
        "data": df.to_dict("records") if not df.empty else [],
        "total": len(df),
        "last_update": _cache["last_update"],
    })


@app.route("/api/themes")
def api_themes():
    """テーマ情報を返す"""
    themes = _cache.get("themes") or fetch_popular_themes(limit=20)
    return jsonify({
        "data": themes,
        "total": len(themes),
    })


@app.route("/api/theme-analysis")
def api_theme_analysis():
    """AIテーマ深層分析"""
    if _cache["stage_data"] is None:
        return jsonify({"error": "ステージデータ未取得"}), 503
    
    themes = _cache.get("themes") or fetch_popular_themes()
    news = fetch_market_news(limit=15)
    
    # テーマモメンタム計算（テーマ銘柄マッピングが必要）
    report = generate_theme_report([], news, top_n=10)
    
    # AI深層分析
    api_key = os.environ.get("OPENAI_API_KEY")
    analysis = ai_deep_analysis(report, api_key=api_key)
    
    return jsonify({
        "report": report,
        "ai_analysis": analysis,
        "news": news,
        "last_update": _cache["last_update"],
    })


@app.route("/api/summary")
def api_summary():
    """ダッシュボードサマリー"""
    if _cache["stage_data"] is None:
        return jsonify({"error": "データ未取得"}), 503
    
    summary = get_stage_summary(_cache["stage_data"])
    transitions = _cache["transitions"]
    
    # 注目アラート
    alerts = []
    if transitions is not None and not transitions.empty:
        hot = transitions[transitions["transition_type"].str.contains("🔥|🟢", na=False)]
        for _, row in hot.iterrows():
            alerts.append({
                "ticker": row["ticker"],
                "name": row.get("name", row["ticker"]),
                "type": row["transition_type"],
                "price_stage": f"{int(row['prev_price_stage'])} → {int(row['curr_price_stage'])}",
                "volume_stage": f"{int(row['prev_volume_stage'])} → {int(row['curr_volume_stage'])}",
            })
    
    return jsonify({
        "summary": summary,
        "alerts": alerts,
        "last_update": _cache["last_update"],
    })


@app.route("/api/report")
def api_report():
    """
    買い推奨レポートを生成する。
    
    スコアリングロジック:
    - 価格ステージ1（上昇序盤）: +10点
    - 価格ステージ2（上昇中盤）: +6点
    - 価格ステージ6（下降終盤＝底打ち候補）: +4点
    - 出来高ステージ1（増加序盤）: +8点（資金流入開始）
    - 出来高ステージ2（増加中盤）: +4点
    - ステージ遷移ボーナス: +5点（直近で上昇方向に遷移）
    """
    if _cache["stage_data"] is None:
        return jsonify({"error": "データ未取得"}), 503
    
    df = _cache["stage_data"].copy()
    transitions = _cache["transitions"]
    
    # 遷移銘柄セット（上昇方向の遷移）
    transition_tickers = set()
    if transitions is not None and not transitions.empty:
        bullish_transitions = transitions[
            transitions["transition_type"].str.contains("🔥|🟢|上昇|底打ち|資金流入", na=False)
        ]
        transition_tickers = set(bullish_transitions["ticker"].tolist())
    
    # スコアリング
    scores = []
    for _, row in df.iterrows():
        score = 0
        reasons = []
        ps = int(row["price_stage"])
        vs = int(row["volume_stage"])
        ticker = row["ticker"]
        
        # 価格ステージスコア
        if ps == 1:
            score += 10
            reasons.append("🟢 価格ステージ1（上昇序盤）")
        elif ps == 2:
            score += 6
            reasons.append("🟡 価格ステージ2（上昇中盤）")
        elif ps == 6:
            score += 4
            reasons.append("🟣 価格ステージ6（底打ち候補）")
        elif ps == 3:
            score += 1
            reasons.append("⚠️ 価格ステージ3（上昇終盤）")
        elif ps == 4:
            score -= 3
            reasons.append("🔴 価格ステージ4（下降序盤）")
        elif ps == 5:
            score -= 5
            reasons.append("🔴 価格ステージ5（下降中盤）")
        
        # 出来高ステージスコア
        if vs == 1:
            score += 8
            reasons.append("📊 出来高ステージ1（資金流入開始）")
        elif vs == 2:
            score += 4
            reasons.append("📊 出来高ステージ2（資金流入中）")
        elif vs == 6:
            score += 2
            reasons.append("📊 出来高ステージ6（底打ちの兆候）")
        elif vs == 4:
            score -= 2
            reasons.append("📉 出来高ステージ4（資金流出開始）")
        elif vs == 5:
            score -= 3
            reasons.append("📉 出来高ステージ5（資金流出中）")
        
        # 遷移ボーナス
        if ticker in transition_tickers:
            score += 5
            reasons.append("🔥 直近ステージ遷移あり（初動検知）")
        
        # 最適な組み合わせボーナス
        if ps == 1 and vs == 1:
            score += 5
            reasons.append("⭐ パーフェクトコンボ（P1+V1）")
        
        # スコア0以下はスキップ
        if score <= 0:
            continue
        
        scores.append({
            "ticker": ticker,
            "name": row.get("name", ticker),
            "sector": row.get("sector", "N/A"),
            "industry": row.get("industry", "N/A"),
            "close": row["close"],
            "volume": int(row["volume"]),
            "price_stage": ps,
            "price_stage_name": row["price_stage_name"],
            "volume_stage": vs,
            "volume_stage_name": row["volume_stage_name"],
            "score": score,
            "reasons": reasons,
            "rating": _get_rating(score),
        })
    
    # スコア降順ソート
    scores.sort(key=lambda x: x["score"], reverse=True)
    
    # カテゴリ別に分類
    strong_buy = [s for s in scores if s["score"] >= 15]
    buy = [s for s in scores if 8 <= s["score"] < 15]
    watch = [s for s in scores if 1 <= s["score"] < 8]
    
    return jsonify({
        "report_date": datetime.now().strftime("%Y/%m/%d %H:%M"),
        "total_analyzed": len(df),
        "strong_buy": strong_buy,
        "buy": buy,
        "watch": watch,
        "summary": {
            "strong_buy_count": len(strong_buy),
            "buy_count": len(buy),
            "watch_count": len(watch),
        },
        "last_update": _cache["last_update"],
    })


def _get_rating(score: int) -> str:
    """スコアから評価ラベルを返す"""
    if score >= 20:
        return "⭐⭐⭐ 最強買い"
    elif score >= 15:
        return "⭐⭐ 強力買い"
    elif score >= 10:
        return "⭐ 買い推奨"
    elif score >= 5:
        return "🟡 注目"
    else:
        return "👀 ウォッチ"


@app.route("/api/refresh", methods=["POST"])
def api_refresh():
    """データ更新"""
    quick = request.args.get("quick", "false").lower() == "true"
    try:
        run_analysis(quick=quick)
        return jsonify({
            "status": "success",
            "total_stocks": len(_cache["stage_data"]) if _cache["stage_data"] is not None else 0,
            "transitions": len(_cache["transitions"]) if _cache["transitions"] is not None else 0,
            "last_update": _cache["last_update"],
        })
    except Exception as e:
        logger.error(f"更新エラー: {e}")
        return jsonify({"status": "error", "message": str(e)}), 500


@app.before_request
def ensure_data():
    """初回リクエスト時にデータを自動取得"""
    if _cache["stage_data"] is None:
        logger.info("初回リクエスト: Quick分析を実行...")
        try:
            run_analysis(quick=True)
        except Exception as e:
            logger.error(f"初回分析エラー: {e}")


if __name__ == "__main__":
    # ローカル起動時にQuick分析を実行
    logger.info("VPCA ダッシュボード起動中...")
    run_analysis(quick=True)
    app.run(host="0.0.0.0", port=5001, debug=True)
