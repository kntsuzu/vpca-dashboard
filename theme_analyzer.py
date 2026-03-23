"""
theme_analyzer.py - AIテーマ分析モジュール

株探（kabutan）からテーマ情報を収集し、
ステージデータと組み合わせて「なぜ今そのテーマに資金が集まっているか」を
AIで分析するエンジン。
"""

import re
import json
import logging
import time
from datetime import datetime
from pathlib import Path
from collections import defaultdict

import requests
from bs4 import BeautifulSoup
import pandas as pd

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).parent
THEME_CACHE_DIR = BASE_DIR / "data" / "themes"

# 株探テーマ関連URL
KABUTAN_BASE = "https://kabutan.jp"
KABUTAN_THEMES_URL = f"{KABUTAN_BASE}/themes/"
KABUTAN_NEWS_URL = f"{KABUTAN_BASE}/news/"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                  "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept-Language": "ja,en-US;q=0.9,en;q=0.8",
}


def ensure_dirs():
    THEME_CACHE_DIR.mkdir(parents=True, exist_ok=True)


def fetch_popular_themes(limit: int = 30) -> list[dict]:
    """
    株探から人気テーマランキングを取得する。
    
    Returns:
        [{"rank": 1, "theme": "AI", "url": "...", "hot_score": 95}, ...]
    """
    ensure_dirs()
    
    cache_file = THEME_CACHE_DIR / f"popular_themes_{datetime.now().strftime('%Y%m%d')}.json"
    if cache_file.exists():
        with open(cache_file, "r", encoding="utf-8") as f:
            return json.load(f)
    
    themes = []
    try:
        resp = requests.get(KABUTAN_THEMES_URL, headers=HEADERS, timeout=15)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "lxml")
        
        # テーマランキングテーブルを解析
        tables = soup.find_all("table")
        for table in tables:
            rows = table.find_all("tr")
            for i, row in enumerate(rows):
                cols = row.find_all(["td", "th"])
                if len(cols) >= 2:
                    # テーマ名を取得
                    link = cols[0].find("a") or cols[1].find("a")
                    if link:
                        theme_name = link.get_text(strip=True)
                        theme_url = link.get("href", "")
                        if theme_url and not theme_url.startswith("http"):
                            theme_url = KABUTAN_BASE + theme_url
                        
                        if theme_name and len(theme_name) > 1:
                            themes.append({
                                "rank": len(themes) + 1,
                                "theme": theme_name,
                                "url": theme_url,
                            })
                
                if len(themes) >= limit:
                    break
            if len(themes) >= limit:
                break
        
        # キャッシュ保存
        if themes:
            with open(cache_file, "w", encoding="utf-8") as f:
                json.dump(themes, f, ensure_ascii=False, indent=2)
        
        logger.info(f"テーマ取得完了: {len(themes)} テーマ")
        
    except Exception as e:
        logger.error(f"テーマ取得エラー: {e}")
        # フォールバック: 主要テーマを手動定義
        themes = _get_fallback_themes()
    
    return themes


def _get_fallback_themes() -> list[dict]:
    """フォールバック用の主要投資テーマリスト"""
    major_themes = [
        "人工知能(AI)", "半導体", "量子コンピュータ", "データセンター",
        "EV(電気自動車)", "再生可能エネルギー", "防衛", "宇宙開発",
        "DX(デジタルトランスフォーメーション)", "サイバーセキュリティ",
        "メタバース", "ロボティクス", "バイオテクノロジー", "ペロブスカイト太陽電池",
        "インバウンド", "建設・インフラ", "金融・フィンテック", "医薬品",
        "食品・農業テック", "不動産・REIT",
    ]
    return [{"rank": i + 1, "theme": t, "url": ""} for i, t in enumerate(major_themes)]


def fetch_theme_stocks(theme_url: str) -> list[dict]:
    """
    特定テーマに属する銘柄リストを取得する。
    
    Returns:
        [{"ticker": "7203", "name": "トヨタ自動車", ...}, ...]
    """
    if not theme_url:
        return []
    
    stocks = []
    try:
        resp = requests.get(theme_url, headers=HEADERS, timeout=15)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "lxml")
        
        # テーマページの銘柄テーブルを解析
        tables = soup.find_all("table")
        for table in tables:
            rows = table.find_all("tr")
            for row in rows:
                cols = row.find_all("td")
                if len(cols) >= 2:
                    # 証券コードと銘柄名を抽出
                    code_text = cols[0].get_text(strip=True)
                    name_text = cols[1].get_text(strip=True) if len(cols) > 1 else ""
                    
                    # 4桁数字の証券コードを抽出
                    code_match = re.search(r'\d{4}', code_text)
                    if code_match:
                        stocks.append({
                            "ticker": code_match.group(),
                            "name": name_text,
                        })
        
        logger.info(f"テーマ銘柄取得: {len(stocks)} 銘柄")
    except Exception as e:
        logger.error(f"テーマ銘柄取得エラー: {e}")
    
    return stocks


def fetch_market_news(limit: int = 20) -> list[dict]:
    """
    株探からマーケットニュースを取得する。
    
    Returns:
        [{"title": "...", "url": "...", "date": "...", "category": "..."}, ...]
    """
    news_list = []
    try:
        resp = requests.get(KABUTAN_NEWS_URL, headers=HEADERS, timeout=15)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "lxml")
        
        articles = soup.find_all("a", href=True)
        for a in articles:
            href = a.get("href", "")
            title = a.get_text(strip=True)
            
            if "/news/" in href and title and len(title) > 10:
                full_url = href if href.startswith("http") else KABUTAN_BASE + href
                news_list.append({
                    "title": title,
                    "url": full_url,
                })
                
                if len(news_list) >= limit:
                    break
        
        logger.info(f"ニュース取得: {len(news_list)} 件")
    except Exception as e:
        logger.error(f"ニュース取得エラー: {e}")
    
    return news_list


def analyze_theme_momentum(
    themes: list[dict],
    stage_data: pd.DataFrame,
    theme_stocks_map: dict[str, list[str]] | None = None,
) -> list[dict]:
    """
    テーマ×ステージデータを統合し、テーマの勢いを数値化する。
    
    テーマモメンタムスコア算出ロジック:
    - 上昇序盤(P1)の銘柄数 × 3
    - 上昇中盤(P2)の銘柄数 × 2
    - 上昇終盤(P3)の銘柄数 × 1
    - 下降序盤(P4)の銘柄数 × -1
    - 下降中盤(P5)の銘柄数 × -2
    - 下降終盤(P6)の銘柄数 × -1 (反転兆候もあるため)
    
    出来高ブーストファクター:
    - 増加序盤(V1) × 1.5倍
    - 増加中盤(V2) × 1.3倍
    
    Returns:
        テーマモメンタムのリスト（スコア降順）
    """
    price_weights = {1: 3, 2: 2, 3: 1, 4: -1, 5: -2, 6: -1}
    volume_boost = {1: 1.5, 2: 1.3, 3: 1.0, 4: 0.8, 5: 0.7, 6: 0.9}
    
    results = []
    
    for theme in themes:
        theme_tickers = []
        if theme_stocks_map and theme["theme"] in theme_stocks_map:
            theme_tickers = theme_stocks_map[theme["theme"]]
        
        if not theme_tickers:
            continue
        
        # テーマ銘柄のステージデータをフィルタ
        matched = stage_data[stage_data["ticker"].isin(theme_tickers)]
        
        if matched.empty:
            continue
        
        # モメンタムスコア計算
        score = 0
        bullish_count = 0
        bearish_count = 0
        vol_surge_count = 0
        
        for _, row in matched.iterrows():
            ps = int(row["price_stage"])
            vs = int(row["volume_stage"])
            
            base_score = price_weights.get(ps, 0)
            boost = volume_boost.get(vs, 1.0)
            score += base_score * boost
            
            if ps <= 2:
                bullish_count += 1
            elif ps >= 4:
                bearish_count += 1
            
            if vs <= 2:
                vol_surge_count += 1
        
        total = len(matched)
        bullish_ratio = bullish_count / total if total > 0 else 0
        
        results.append({
            "theme": theme["theme"],
            "url": theme.get("url", ""),
            "momentum_score": round(score, 1),
            "total_stocks": total,
            "bullish_count": bullish_count,
            "bearish_count": bearish_count,
            "vol_surge_count": vol_surge_count,
            "bullish_ratio": round(bullish_ratio * 100, 1),
            "signal": _get_theme_signal(score, bullish_ratio, vol_surge_count, total),
        })
    
    # スコア降順でソート
    results.sort(key=lambda x: x["momentum_score"], reverse=True)
    return results


def _get_theme_signal(score: float, bullish_ratio: float, vol_surge: int, total: int) -> str:
    """テーマの売買シグナルを判定"""
    if score > 5 and bullish_ratio > 0.6 and vol_surge > total * 0.3:
        return "🔥 強力買い（資金集中）"
    elif score > 3 and bullish_ratio > 0.5:
        return "🟢 買い優勢"
    elif score > 0:
        return "🟡 やや強い"
    elif score > -3:
        return "🟠 中立〜やや弱い"
    elif score > -5:
        return "🔴 売り優勢"
    else:
        return "⬛ 弱い（底打ち注意）"


def generate_theme_report(
    theme_momentum: list[dict],
    news: list[dict],
    top_n: int = 10,
) -> str:
    """
    テーマ分析レポートをテキスト形式で生成する。
    フェーズ2のAI分析(OpenAI)に渡すためのコンテキスト構築。
    """
    report_lines = [
        f"# テーマ分析レポート ({datetime.now().strftime('%Y/%m/%d %H:%M')})\n",
        "## 注目テーマランキング（モメンタムスコア順）\n",
    ]
    
    for i, tm in enumerate(theme_momentum[:top_n]):
        report_lines.append(
            f"{i + 1}. **{tm['theme']}** "
            f"(スコア: {tm['momentum_score']}, "
            f"上昇: {tm['bullish_count']}/{tm['total_stocks']}, "
            f"出来高急増: {tm['vol_surge_count']}) "
            f"→ {tm['signal']}"
        )
    
    report_lines.append("\n## 最新マーケットニュース\n")
    for n in news[:10]:
        report_lines.append(f"- {n['title']}")
    
    return "\n".join(report_lines)


def ai_deep_analysis(
    theme_report: str,
    api_key: str | None = None,
    model: str = "gpt-4o-mini",
) -> str:
    """
    OpenAI APIを使用してテーマの深層分析を行う。
    「なぜ今、そのテーマに金が集まっているのか」を解析。
    
    Args:
        theme_report: テーマ分析レポート文字列
        api_key: OpenAI APIキー
        model: 使用モデル
    
    Returns:
        AI分析結果テキスト
    """
    if not api_key:
        import os
        api_key = os.environ.get("OPENAI_API_KEY")
    
    if not api_key:
        return _generate_rule_based_analysis(theme_report)
    
    try:
        import openai
        client = openai.OpenAI(api_key=api_key)
        
        system_prompt = """あなたは日本株市場の深層心理分析の専門家です。
テーマ別のモメンタムスコアとニュース情報から、以下を分析してください：

1. **なぜ今このテーマに資金が集まっているか**（マクロ要因、政策、地政学、技術革新等）
2. **深層心理の読み解き**（市場参加者が何を織り込もうとしているか）
3. **セクターローテーションの流れ**（資金がどこからどこに移動しているか）
4. **今後1〜2週間の注目ポイント**
5. **リスク要因**

分析は簡潔かつ洞察に富むものにしてください。
数値データに基づいた具体的な根拠を示してください。"""
        
        response = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": theme_report},
            ],
            temperature=0.7,
            max_tokens=2000,
        )
        
        return response.choices[0].message.content
        
    except Exception as e:
        logger.error(f"AI分析エラー: {e}")
        return _generate_rule_based_analysis(theme_report)


def _generate_rule_based_analysis(theme_report: str) -> str:
    """
    OpenAI APIが利用できない場合のルールベース分析。
    """
    return (
        "## AI深層分析（ルールベース）\n\n"
        "OpenAI APIキーが設定されていないため、ルールベースの分析を実行しました。\n\n"
        "**設定方法**: 環境変数 `OPENAI_API_KEY` にAPIキーをセットしてください。\n\n"
        "```bash\nexport OPENAI_API_KEY='your-api-key-here'\n```\n\n"
        "APIキーを設定すると、GPT-4oによる以下の深層分析が利用可能になります：\n"
        "- マクロ要因・政策・地政学リスクに基づくテーマ資金流入理由の分析\n"
        "- 市場参加者の深層心理の読み解き\n"
        "- セクターローテーションの可視化\n"
    )


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    
    print("=== テーマ取得テスト ===")
    themes = fetch_popular_themes(limit=10)
    for t in themes:
        print(f"  #{t['rank']} {t['theme']}")
    
    print("\n=== ニュース取得テスト ===")
    news = fetch_market_news(limit=5)
    for n in news:
        print(f"  - {n['title']}")
