"""
app.py - VPCA Webダッシュボード (Flask)

出来高・価格サイクル分析 + テクニカル指標 + ファンダメンタル分析
の結果をリッチなWebダッシュボードで表示する。
毎日15:35に自動スクリーニングを実行。
"""

import os
import json
import logging
from datetime import datetime

from flask import Flask, render_template, jsonify, request

from data_fetcher import (
    bulk_fetch, get_ticker_list, get_stock_name,
    get_stock_info_from_master, STOCK_MASTER,
)
from stage_engine import (
    batch_classify, detect_stage_transitions, get_stage_summary,
    PRICE_STAGES, VOLUME_STAGES,
)
from technical_indicators import batch_technical_analysis, compute_tech_score
from fundamental_analyzer import batch_fetch_fundamentals, compute_fundamental_score
from theme_analyzer import (
    fetch_popular_themes, fetch_market_news,
    generate_theme_report, ai_deep_analysis,
)
from scheduler import init_scheduler, get_next_run_time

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
    "tech_data": {},        # テクニカル指標
    "fundamental_data": {}, # ファンダメンタル指標
    "stock_data_raw": {},   # yfinance生データ（テクニカル計算用）
    "themes": None,
    "last_update": None,
}

_scheduler = None


def run_analysis(quick: bool = False):
    """全銘柄の分析を実行してキャッシュに保存"""
    logger.info("=== VPCA 分析開始 ===")
    start = datetime.now()

    # 1. データ取得
    tickers = get_ticker_list()
    if quick:
        tickers = tickers[:30]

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

    # 4. テクニカル指標計算
    tech_data = batch_technical_analysis(stock_data)
    logger.info(f"テクニカル分析完了: {len(tech_data)} 銘柄")

    # 5. テクニカル指標をステージDFにマージ
    for col in ["rsi", "macd", "macd_signal", "macd_histogram",
                "macd_gc_recent", "macd_dc_recent", "gc_recent", "dc_recent",
                "bb_position", "tech_signal"]:
        stage_df[col] = stage_df["ticker"].map(
            lambda t, c=col: tech_data.get(t, {}).get(c)
        )

    # 6. ステージ遷移検出
    transitions = detect_stage_transitions(stock_data)
    if not transitions.empty:
        transitions["name"] = transitions["ticker"].map(get_stock_name)
    logger.info(f"遷移検出完了: {len(transitions)} 件")

    # 7. テーマ分析
    themes = fetch_popular_themes(limit=20)

    # 8. ファンダメンタル取得（フル分析のみ、非同期的に）
    if not quick:
        try:
            fund_data = batch_fetch_fundamentals(
                list(stock_data.keys()),
                include_margin=True,
                sleep_sec=0.3,
                max_margin_fetch=30,
            )
            _cache["fundamental_data"] = fund_data
            logger.info(f"ファンダメンタル取得完了: {len(fund_data)} 銘柄")

            # ファンダメンタルをステージDFにマージ
            for col in ["per", "pbr", "dividend_yield", "margin_ratio"]:
                stage_df[col] = stage_df["ticker"].map(
                    lambda t, c=col: _cache["fundamental_data"].get(t, {}).get(c)
                )
        except Exception as e:
            logger.warning(f"ファンダメンタル取得スキップ: {e}")
    else:
        # Quick時は既存キャッシュがあればマージ
        fund = _cache.get("fundamental_data", {})
        if fund:
            for col in ["per", "pbr", "dividend_yield", "margin_ratio"]:
                stage_df[col] = stage_df["ticker"].map(
                    lambda t, c=col: fund.get(t, {}).get(c)
                )

    # キャッシュ更新
    _cache["stage_data"] = stage_df
    _cache["transitions"] = transitions
    _cache["tech_data"] = tech_data
    _cache["stock_data_raw"] = stock_data
    _cache["themes"] = themes
    _cache["last_update"] = datetime.now().strftime("%Y/%m/%d %H:%M:%S")

    elapsed = (datetime.now() - start).total_seconds()
    logger.info(f"=== VPCA 分析完了 ({elapsed:.1f}秒) ===")


# =========================
# API エンドポイント
# =========================

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/stages")
def api_stages():
    """全銘柄のステージ + テクニカル + ファンダ情報"""
    if _cache["stage_data"] is None:
        return jsonify({"error": "データ未取得。更新ボタンを押してください"}), 503

    df = _cache["stage_data"].copy()

    price_stage = request.args.get("price_stage", type=int)
    volume_stage = request.args.get("volume_stage", type=int)
    if price_stage:
        df = df[df["price_stage"] == price_stage]
    if volume_stage:
        df = df[df["volume_stage"] == volume_stage]

    sort_by = request.args.get("sort", "ticker")
    sort_order = request.args.get("order", "asc")
    if sort_by in df.columns:
        df = df.sort_values(sort_by, ascending=(sort_order == "asc"))

    import math
    records_raw = df.to_dict("records")
    records = []
    for r in records_raw:
        clean_r = {}
        for k, v in r.items():
            if isinstance(v, float) and math.isnan(v):
                clean_r[k] = None
            else:
                clean_r[k] = v
        records.append(clean_r)

    for r in records:
        ps = r.get("price_stage")
        vs = r.get("volume_stage")
        if ps is not None:
            ps = int(ps)
        if vs is not None:
            vs = int(vs)
        r["price_color"] = PRICE_STAGES.get(ps, {}).get("color", "#999")
        r["price_label"] = PRICE_STAGES.get(ps, {}).get("label", "")
        r["volume_color"] = VOLUME_STAGES.get(vs, {}).get("color", "#999")
        r["volume_label"] = VOLUME_STAGES.get(vs, {}).get("label", "")

    summary = get_stage_summary(_cache["stage_data"])

    return jsonify({
        "data": records,
        "summary": summary,
        "total": len(records),
        "last_update": _cache["last_update"],
        "next_screening": get_next_run_time(_scheduler),
    })


@app.route("/api/transitions")
def api_transitions():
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
    themes = _cache.get("themes") or fetch_popular_themes(limit=20)
    return jsonify({"data": themes, "total": len(themes)})


@app.route("/api/theme-analysis")
def api_theme_analysis():
    if _cache["stage_data"] is None:
        return jsonify({"error": "ステージデータ未取得"}), 503
    themes = _cache.get("themes") or fetch_popular_themes()
    news = fetch_market_news(limit=15)
    report = generate_theme_report([], news, top_n=10)
    api_key = os.environ.get("OPENAI_API_KEY")
    analysis = ai_deep_analysis(report, api_key=api_key)
    return jsonify({
        "report": report, "ai_analysis": analysis,
        "news": news, "last_update": _cache["last_update"],
    })


@app.route("/api/summary")
def api_summary():
    if _cache["stage_data"] is None:
        return jsonify({"error": "データ未取得"}), 503
    summary = get_stage_summary(_cache["stage_data"])
    transitions = _cache["transitions"]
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
        "summary": summary, "alerts": alerts,
        "last_update": _cache["last_update"],
        "next_screening": get_next_run_time(_scheduler),
    })


@app.route("/api/report")
def api_report():
    """
    統合スコアによる買い推奨レポート
    VPCA + テクニカル + ファンダメンタル の3軸で判定。
    """
    if _cache["stage_data"] is None:
        return jsonify({"error": "データ未取得"}), 503

    df = _cache["stage_data"].copy()
    transitions = _cache["transitions"]
    tech_data = _cache.get("tech_data", {})
    fund_data = _cache.get("fundamental_data", {})

    transition_tickers = set()
    if transitions is not None and not transitions.empty:
        bullish = transitions[
            transitions["transition_type"].str.contains("🔥|🟢|上昇|底打ち|資金流入", na=False)
        ]
        transition_tickers = set(bullish["ticker"].tolist())

    scores = []
    for _, row in df.iterrows():
        score = 0
        reasons = []
        ps = int(row["price_stage"])
        vs = int(row["volume_stage"])
        ticker = row["ticker"]

        # ===== VPCA スコア =====
        if ps == 1:
            score += 10; reasons.append("🟢 価格ステージ1（上昇序盤）")
        elif ps == 2:
            score += 6; reasons.append("🟡 価格ステージ2（上昇中盤）")
        elif ps == 6:
            score += 4; reasons.append("🟣 価格ステージ6（底打ち候補）")
        elif ps == 3:
            score += 1; reasons.append("⚠️ 価格ステージ3（上昇終盤）")
        elif ps == 4:
            score -= 3; reasons.append("🔴 価格ステージ4（下降序盤）")
        elif ps == 5:
            score -= 5; reasons.append("🔴 価格ステージ5（下降中盤）")

        if vs == 1:
            score += 8; reasons.append("📊 出来高V1（資金流入開始）")
        elif vs == 2:
            score += 4; reasons.append("📊 出来高V2（資金流入中）")
        elif vs == 6:
            score += 2; reasons.append("📊 出来高V6（底打ちの兆候）")
        elif vs == 4:
            score -= 2; reasons.append("📉 出来高V4（資金流出開始）")
        elif vs == 5:
            score -= 3; reasons.append("📉 出来高V5（資金流出中）")

        if ticker in transition_tickers:
            score += 5; reasons.append("🔥 直近ステージ遷移（初動検知）")

        if ps == 1 and vs == 1:
            score += 5; reasons.append("⭐ パーフェクトコンボ（P1+V1）")

        # ===== テクニカルスコア =====
        tech = tech_data.get(ticker, {})
        if tech:
            ts, tr = compute_tech_score(tech)
            score += ts
            reasons.extend(tr)

        # ===== ファンダメンタルスコア =====
        fund = fund_data.get(ticker, {})
        if fund:
            fs, fr = compute_fundamental_score(fund)
            score += fs
            reasons.extend(fr)

        if score <= 0:
            continue

        # テクニカル・ファンダの主要値を収集
        entry = {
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
            # テクニカル
            "rsi": tech.get("rsi"),
            "macd": tech.get("macd"),
            "tech_signal": tech.get("tech_signal", "⚪ N/A"),
            # ファンダ
            "per": fund.get("per"),
            "pbr": fund.get("pbr"),
            "dividend_yield": fund.get("dividend_yield"),
            "margin_ratio": fund.get("margin_ratio"),
        }
        scores.append(entry)

    scores.sort(key=lambda x: x["score"], reverse=True)

    strong_buy = [s for s in scores if s["score"] >= 20]
    buy = [s for s in scores if 10 <= s["score"] < 20]
    watch = [s for s in scores if 1 <= s["score"] < 10]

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
        "next_screening": get_next_run_time(_scheduler),
    })


def _get_rating(score: int) -> str:
    if score >= 25:
        return "⭐⭐⭐ 最強買い"
    elif score >= 20:
        return "⭐⭐ 強力買い"
    elif score >= 15:
        return "⭐ 買い推奨"
    elif score >= 10:
        return "🟡 注目"
    elif score >= 5:
        return "👀 ウォッチ"
    else:
        return "📊 参考"


@app.route("/api/refresh", methods=["POST"])
def api_refresh():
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
    if _cache["stage_data"] is None:
        logger.info("初回リクエスト: Quick分析を実行...")
        try:
            run_analysis(quick=True)
        except Exception as e:
            logger.error(f"初回分析エラー: {e}")


if __name__ == "__main__":
    logger.info("VPCA ダッシュボード起動中...")
    run_analysis(quick=True)

    # スケジューラ起動
    _scheduler = init_scheduler(app, run_analysis)

    app.run(host="0.0.0.0", port=5001, debug=True, use_reloader=False)
