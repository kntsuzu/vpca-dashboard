"""
data_fetcher.py - JPX上場銘柄のOHLCVデータ一括取得モジュール

yfinanceを使用して東証銘柄データをバルクダウンロードし、
ローカルキャッシュに保存する。
"""

import os
import time
import json
import logging
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
import numpy as np
import yfinance as yf

logger = logging.getLogger(__name__)

# プロジェクトルート
BASE_DIR = Path(__file__).parent
CACHE_DIR = BASE_DIR / "data" / "cache"
TICKER_LIST_PATH = BASE_DIR / "data" / "tickers.json"

# ===== 日経225構成銘柄マスター辞書 =====
STOCK_MASTER = {
    # === 水産・農林業 ===
    "1332": {"name": "ニッスイ", "sector": "水産・農林業", "industry": "食品"},
    # === 鉱業 ===
    "1605": {"name": "INPEX", "sector": "鉱業", "industry": "石油・ガス"},
    # === 建設業 ===
    "1721": {"name": "コムシスHD", "sector": "建設業", "industry": "建設"},
    "1801": {"name": "大成建設", "sector": "建設業", "industry": "建設"},
    "1802": {"name": "大林組", "sector": "建設業", "industry": "建設"},
    "1803": {"name": "清水建設", "sector": "建設業", "industry": "建設"},
    "1808": {"name": "長谷工コーポレーション", "sector": "建設業", "industry": "建設"},
    "1812": {"name": "鹿島建設", "sector": "建設業", "industry": "建設"},
    "1925": {"name": "大和ハウス工業", "sector": "建設業", "industry": "建設"},
    "1928": {"name": "積水ハウス", "sector": "建設業", "industry": "建設"},
    "1963": {"name": "日揮HD", "sector": "建設業", "industry": "プラントエンジ"},
    # === 食料品 ===
    "2002": {"name": "日清製粉G本社", "sector": "食料品", "industry": "食品"},
    "2269": {"name": "明治HD", "sector": "食料品", "industry": "食品"},
    "2282": {"name": "日本ハム", "sector": "食料品", "industry": "食品"},
    "2501": {"name": "サッポロHD", "sector": "食料品", "industry": "飲料"},
    "2502": {"name": "アサヒGHD", "sector": "食料品", "industry": "飲料"},
    "2503": {"name": "キリンHD", "sector": "食料品", "industry": "飲料"},
    "2801": {"name": "キッコーマン", "sector": "食料品", "industry": "食品"},
    "2802": {"name": "味の素", "sector": "食料品", "industry": "食品"},
    "2871": {"name": "ニチレイ", "sector": "食料品", "industry": "食品"},
    "2914": {"name": "JT", "sector": "食料品", "industry": "たばこ"},
    # === 繊維製品 ===
    "3101": {"name": "東洋紡", "sector": "繊維製品", "industry": "繊維"},
    "3103": {"name": "ユニチカ", "sector": "繊維製品", "industry": "繊維"},
    "3401": {"name": "帝人", "sector": "繊維製品", "industry": "繊維"},
    "3402": {"name": "東レ", "sector": "繊維製品", "industry": "繊維"},
    # === パルプ・紙 ===
    "3861": {"name": "王子HD", "sector": "パルプ・紙", "industry": "製紙"},
    "3863": {"name": "日本製紙", "sector": "パルプ・紙", "industry": "製紙"},
    # === 化学 ===
    "3405": {"name": "クラレ", "sector": "化学", "industry": "化学"},
    "3407": {"name": "旭化成", "sector": "化学", "industry": "化学"},
    "4004": {"name": "レゾナックHD", "sector": "化学", "industry": "化学"},
    "4005": {"name": "住友化学", "sector": "化学", "industry": "化学"},
    "4021": {"name": "日産化学", "sector": "化学", "industry": "化学"},
    "4042": {"name": "東ソー", "sector": "化学", "industry": "化学"},
    "4043": {"name": "トクヤマ", "sector": "化学", "industry": "化学"},
    "4061": {"name": "デンカ", "sector": "化学", "industry": "化学"},
    "4063": {"name": "信越化学工業", "sector": "化学", "industry": "化学"},
    "4151": {"name": "協和キリン", "sector": "医薬品", "industry": "医薬品"},
    "4183": {"name": "三井化学", "sector": "化学", "industry": "化学"},
    "4188": {"name": "三菱ケミカルG", "sector": "化学", "industry": "化学"},
    "4208": {"name": "UBE", "sector": "化学", "industry": "化学"},
    "4452": {"name": "花王", "sector": "化学", "industry": "日用品"},
    "4901": {"name": "富士フイルムHD", "sector": "化学", "industry": "化学"},
    "4911": {"name": "資生堂", "sector": "化学", "industry": "化粧品"},
    # === 医薬品 ===
    "4502": {"name": "武田薬品工業", "sector": "医薬品", "industry": "医薬品"},
    "4503": {"name": "アステラス製薬", "sector": "医薬品", "industry": "医薬品"},
    "4506": {"name": "住友ファーマ", "sector": "医薬品", "industry": "医薬品"},
    "4507": {"name": "塩野義製薬", "sector": "医薬品", "industry": "医薬品"},
    "4519": {"name": "中外製薬", "sector": "医薬品", "industry": "医薬品"},
    "4523": {"name": "エーザイ", "sector": "医薬品", "industry": "医薬品"},
    "4568": {"name": "第一三共", "sector": "医薬品", "industry": "医薬品"},
    "4578": {"name": "大塚HD", "sector": "医薬品", "industry": "医薬品"},
    # === ゴム製品 ===
    "5101": {"name": "横浜ゴム", "sector": "ゴム製品", "industry": "タイヤ"},
    "5108": {"name": "ブリヂストン", "sector": "ゴム製品", "industry": "タイヤ"},
    # === ガラス・土石 ===
    "5201": {"name": "AGC", "sector": "ガラス・土石", "industry": "ガラス"},
    "5214": {"name": "日本電気硝子", "sector": "ガラス・土石", "industry": "ガラス"},
    "5232": {"name": "住友大阪セメント", "sector": "ガラス・土石", "industry": "セメント"},
    "5233": {"name": "太平洋セメント", "sector": "ガラス・土石", "industry": "セメント"},
    "5301": {"name": "東海カーボン", "sector": "ガラス・土石", "industry": "カーボン"},
    "5332": {"name": "TOTO", "sector": "ガラス・土石", "industry": "衛生陶器"},
    "5333": {"name": "日本碍子", "sector": "ガラス・土石", "industry": "セラミック"},
    # === 鉄鋼 ===
    "5401": {"name": "日本製鉄", "sector": "鉄鋼", "industry": "鉄鋼"},
    "5406": {"name": "神戸製鋼所", "sector": "鉄鋼", "industry": "鉄鋼"},
    "5411": {"name": "JFE HD", "sector": "鉄鋼", "industry": "鉄鋼"},
    # === 非鉄金属 ===
    "5706": {"name": "三井金属鉱業", "sector": "非鉄金属", "industry": "非鉄金属"},
    "5707": {"name": "東邦亜鉛", "sector": "非鉄金属", "industry": "非鉄金属"},
    "5711": {"name": "三菱マテリアル", "sector": "非鉄金属", "industry": "非鉄金属"},
    "5713": {"name": "住友金属鉱山", "sector": "非鉄金属", "industry": "非鉄金属"},
    "5714": {"name": "DOWAホールディングス", "sector": "非鉄金属", "industry": "非鉄金属"},
    "5801": {"name": "古河電気工業", "sector": "非鉄金属", "industry": "電線"},
    "5802": {"name": "住友電気工業", "sector": "非鉄金属", "industry": "電線"},
    "5803": {"name": "フジクラ", "sector": "非鉄金属", "industry": "電線"},
    # === 金属製品 ===
    # === 機械 ===
    "6103": {"name": "オークマ", "sector": "機械", "industry": "工作機械"},
    "6113": {"name": "アマダ", "sector": "機械", "industry": "工作機械"},
    "6273": {"name": "SMC", "sector": "機械", "industry": "空圧機器"},
    "6301": {"name": "コマツ", "sector": "機械", "industry": "建機"},
    "6302": {"name": "住友重機械工業", "sector": "機械", "industry": "重機械"},
    "6305": {"name": "日立建機", "sector": "機械", "industry": "建機"},
    "6326": {"name": "クボタ", "sector": "機械", "industry": "農機"},
    "6361": {"name": "荏原製作所", "sector": "機械", "industry": "ポンプ"},
    "6367": {"name": "ダイキン工業", "sector": "機械", "industry": "空調"},
    "6471": {"name": "日本精工", "sector": "機械", "industry": "ベアリング"},
    "6472": {"name": "NTN", "sector": "機械", "industry": "ベアリング"},
    "6479": {"name": "ミネベアミツミ", "sector": "機械", "industry": "精密機器"},
    # === 電気機器 ===
    "6501": {"name": "日立製作所", "sector": "電気機器", "industry": "電子機器"},
    "6503": {"name": "三菱電機", "sector": "電気機器", "industry": "電子機器"},
    "6504": {"name": "富士電機", "sector": "電気機器", "industry": "電子機器"},
    "6506": {"name": "安川電機", "sector": "電気機器", "industry": "モーター"},
    "6526": {"name": "ソシオネクスト", "sector": "電気機器", "industry": "半導体"},
    "6594": {"name": "日本電産", "sector": "電気機器", "industry": "モーター"},
    "6645": {"name": "オムロン", "sector": "電気機器", "industry": "制御機器"},
    "6674": {"name": "GS ユアサ", "sector": "電気機器", "industry": "バッテリー"},
    "6701": {"name": "NEC", "sector": "電気機器", "industry": "IT"},
    "6702": {"name": "富士通", "sector": "電気機器", "industry": "IT"},
    "6723": {"name": "ルネサスエレクトロニクス", "sector": "電気機器", "industry": "半導体"},
    "6724": {"name": "セイコーエプソン", "sector": "電気機器", "industry": "精密機器"},
    "6752": {"name": "パナソニックHD", "sector": "電気機器", "industry": "電子機器"},
    "6753": {"name": "シャープ", "sector": "電気機器", "industry": "電子機器"},
    "6758": {"name": "ソニーG", "sector": "電気機器", "industry": "電子機器"},
    "6762": {"name": "TDK", "sector": "電気機器", "industry": "電子部品"},
    "6770": {"name": "アルプスアルパイン", "sector": "電気機器", "industry": "電子部品"},
    "6841": {"name": "横河電機", "sector": "電気機器", "industry": "計測機器"},
    "6845": {"name": "アズビル", "sector": "電気機器", "industry": "自動化"},
    "6857": {"name": "アドバンテスト", "sector": "電気機器", "industry": "半導体"},
    "6861": {"name": "キーエンス", "sector": "電気機器", "industry": "電子機器"},
    "6902": {"name": "デンソー", "sector": "電気機器", "industry": "自動車部品"},
    "6920": {"name": "レーザーテック", "sector": "電気機器", "industry": "半導体"},
    "6952": {"name": "カシオ計算機", "sector": "電気機器", "industry": "電子機器"},
    "6954": {"name": "ファナック", "sector": "電気機器", "industry": "FA機器"},
    "6971": {"name": "京セラ", "sector": "電気機器", "industry": "電子部品"},
    "6976": {"name": "太陽誘電", "sector": "電気機器", "industry": "電子部品"},
    "6981": {"name": "村田製作所", "sector": "電気機器", "industry": "電子部品"},
    "6988": {"name": "日東電工", "sector": "電気機器", "industry": "電子部品"},
    "8035": {"name": "東京エレクトロン", "sector": "電気機器", "industry": "半導体"},
    # === 輸送用機器 ===
    "7003": {"name": "三井E&S", "sector": "輸送用機器", "industry": "重工業"},
    "7004": {"name": "日立造船", "sector": "輸送用機器", "industry": "重工業"},
    "7011": {"name": "三菱重工業", "sector": "機械", "industry": "重工業"},
    "7012": {"name": "川崎重工業", "sector": "輸送用機器", "industry": "重工業"},
    "7013": {"name": "IHI", "sector": "輸送用機器", "industry": "重工業"},
    "7186": {"name": "コンコルディアFG", "sector": "銀行業", "industry": "銀行"},
    "7201": {"name": "日産自動車", "sector": "輸送用機器", "industry": "自動車"},
    "7202": {"name": "いすゞ自動車", "sector": "輸送用機器", "industry": "自動車"},
    "7203": {"name": "トヨタ自動車", "sector": "輸送用機器", "industry": "自動車"},
    "7205": {"name": "日野自動車", "sector": "輸送用機器", "industry": "自動車"},
    "7211": {"name": "三菱自動車", "sector": "輸送用機器", "industry": "自動車"},
    "7261": {"name": "マツダ", "sector": "輸送用機器", "industry": "自動車"},
    "7267": {"name": "ホンダ", "sector": "輸送用機器", "industry": "自動車"},
    "7269": {"name": "スズキ", "sector": "輸送用機器", "industry": "自動車"},
    "7270": {"name": "SUBARU", "sector": "輸送用機器", "industry": "自動車"},
    "7272": {"name": "ヤマハ発動機", "sector": "輸送用機器", "industry": "二輪"},
    # === 精密機器 ===
    "7733": {"name": "オリンパス", "sector": "精密機器", "industry": "精密機器"},
    "7735": {"name": "SCREENホールディングス", "sector": "精密機器", "industry": "半導体製造装置"},
    "7741": {"name": "HOYA", "sector": "精密機器", "industry": "精密機器"},
    "7747": {"name": "朝日インテック", "sector": "精密機器", "industry": "医療機器"},
    "7751": {"name": "キヤノン", "sector": "精密機器", "industry": "精密機器"},
    "7752": {"name": "リコー", "sector": "精密機器", "industry": "精密機器"},
    # === その他製品 ===
    "4543": {"name": "テルモ", "sector": "精密機器", "industry": "医療機器"},
    "7309": {"name": "シマノ", "sector": "その他製品", "industry": "自転車部品"},
    "7832": {"name": "バンダイナムコHD", "sector": "その他製品", "industry": "エンタメ"},
    "7911": {"name": "凸版印刷", "sector": "その他製品", "industry": "印刷"},
    "7912": {"name": "大日本印刷", "sector": "その他製品", "industry": "印刷"},
    "7951": {"name": "ヤマハ", "sector": "その他製品", "industry": "楽器"},
    "7974": {"name": "任天堂", "sector": "その他製品", "industry": "ゲーム"},
    # === 卸売業 ===
    "2768": {"name": "双日", "sector": "卸売業", "industry": "総合商社"},
    "8001": {"name": "伊藤忠商事", "sector": "卸売業", "industry": "総合商社"},
    "8002": {"name": "丸紅", "sector": "卸売業", "industry": "総合商社"},
    "8015": {"name": "豊田通商", "sector": "卸売業", "industry": "総合商社"},
    "8031": {"name": "三井物産", "sector": "卸売業", "industry": "総合商社"},
    "8053": {"name": "住友商事", "sector": "卸売業", "industry": "総合商社"},
    "8058": {"name": "三菱商事", "sector": "卸売業", "industry": "総合商社"},
    # === 小売業 ===
    "3086": {"name": "J.フロント", "sector": "小売業", "industry": "百貨店"},
    "3099": {"name": "三越伊勢丹HD", "sector": "小売業", "industry": "百貨店"},
    "3382": {"name": "セブン&iHD", "sector": "小売業", "industry": "コンビニ"},
    "8233": {"name": "高島屋", "sector": "小売業", "industry": "百貨店"},
    "8252": {"name": "丸井G", "sector": "小売業", "industry": "百貨店"},
    "8267": {"name": "イオン", "sector": "小売業", "industry": "総合スーパー"},
    "9843": {"name": "ニトリHD", "sector": "小売業", "industry": "家具"},
    "9983": {"name": "ファーストリテイリング", "sector": "小売業", "industry": "アパレル"},
    # === 銀行業 ===
    "8303": {"name": "新生銀行", "sector": "銀行業", "industry": "銀行"},
    "8306": {"name": "三菱UFJ FG", "sector": "銀行業", "industry": "銀行"},
    "8308": {"name": "りそなHD", "sector": "銀行業", "industry": "銀行"},
    "8309": {"name": "三井住友トラストHD", "sector": "銀行業", "industry": "銀行"},
    "8316": {"name": "三井住友FG", "sector": "銀行業", "industry": "銀行"},
    "8331": {"name": "千葉銀行", "sector": "銀行業", "industry": "銀行"},
    "8354": {"name": "ふくおかFG", "sector": "銀行業", "industry": "銀行"},
    "8355": {"name": "静岡銀行", "sector": "銀行業", "industry": "銀行"},
    "8411": {"name": "みずほFG", "sector": "銀行業", "industry": "銀行"},
    # === 証券・商品先物 ===
    "8601": {"name": "大和証券G", "sector": "証券業", "industry": "証券"},
    "8604": {"name": "野村HD", "sector": "証券業", "industry": "証券"},
    # === 保険業 ===
    "8630": {"name": "SOMPO HD", "sector": "保険業", "industry": "保険"},
    "8725": {"name": "MS&AD", "sector": "保険業", "industry": "保険"},
    "8750": {"name": "第一生命HD", "sector": "保険業", "industry": "保険"},
    "8766": {"name": "東京海上HD", "sector": "保険業", "industry": "保険"},
    "8795": {"name": "T&D HD", "sector": "保険業", "industry": "保険"},
    # === 不動産業 ===
    "3231": {"name": "野村不動産HD", "sector": "不動産業", "industry": "不動産"},
    "8801": {"name": "三井不動産", "sector": "不動産業", "industry": "不動産"},
    "8802": {"name": "三菱地所", "sector": "不動産業", "industry": "不動産"},
    "8804": {"name": "東京建物", "sector": "不動産業", "industry": "不動産"},
    "8830": {"name": "住友不動産", "sector": "不動産業", "industry": "不動産"},
    # === 陸運業 ===
    "9001": {"name": "東武鉄道", "sector": "陸運業", "industry": "鉄道"},
    "9005": {"name": "東急", "sector": "陸運業", "industry": "鉄道"},
    "9007": {"name": "小田急電鉄", "sector": "陸運業", "industry": "鉄道"},
    "9008": {"name": "京王電鉄", "sector": "陸運業", "industry": "鉄道"},
    "9009": {"name": "京成電鉄", "sector": "陸運業", "industry": "鉄道"},
    "9020": {"name": "JR東日本", "sector": "陸運業", "industry": "鉄道"},
    "9021": {"name": "JR西日本", "sector": "陸運業", "industry": "鉄道"},
    "9022": {"name": "JR東海", "sector": "陸運業", "industry": "鉄道"},
    "9064": {"name": "ヤマトHD", "sector": "陸運業", "industry": "物流"},
    # === 海運業 ===
    "9101": {"name": "日本郵船", "sector": "海運業", "industry": "海運"},
    "9104": {"name": "商船三井", "sector": "海運業", "industry": "海運"},
    "9107": {"name": "川崎汽船", "sector": "海運業", "industry": "海運"},
    # === 空運業 ===
    "9201": {"name": "JAL", "sector": "空運業", "industry": "航空"},
    "9202": {"name": "ANA HD", "sector": "空運業", "industry": "航空"},
    # === 倉庫・運輸 ===
    "9301": {"name": "三菱倉庫", "sector": "倉庫・運輸", "industry": "倉庫"},
    # === 情報・通信業 ===
    "2432": {"name": "ディー・エヌ・エー", "sector": "情報・通信業", "industry": "IT"},
    "3659": {"name": "ネクソン", "sector": "情報・通信業", "industry": "ゲーム"},
    "4307": {"name": "NRI", "sector": "情報・通信業", "industry": "IT"},
    "4324": {"name": "電通グループ", "sector": "情報・通信業", "industry": "広告"},
    "4385": {"name": "メルカリ", "sector": "情報・通信業", "industry": "EC"},
    "4689": {"name": "Zホールディングス", "sector": "情報・通信業", "industry": "IT"},
    "4704": {"name": "トレンドマイクロ", "sector": "情報・通信業", "industry": "セキュリティ"},
    "4751": {"name": "サイバーエージェント", "sector": "情報・通信業", "industry": "IT"},
    "4755": {"name": "楽天グループ", "sector": "情報・通信業", "industry": "EC・通信"},
    "9432": {"name": "NTT", "sector": "情報・通信業", "industry": "通信"},
    "9433": {"name": "KDDI", "sector": "情報・通信業", "industry": "通信"},
    "9434": {"name": "ソフトバンク", "sector": "情報・通信業", "industry": "通信"},
    "9613": {"name": "NTTデータG", "sector": "情報・通信業", "industry": "IT"},
    "9984": {"name": "ソフトバンクG", "sector": "情報・通信業", "industry": "投資"},
    # === 電気・ガス業 ===
    "9501": {"name": "東京電力HD", "sector": "電気・ガス業", "industry": "電力"},
    "9502": {"name": "中部電力", "sector": "電気・ガス業", "industry": "電力"},
    "9503": {"name": "関西電力", "sector": "電気・ガス業", "industry": "電力"},
    "9531": {"name": "東京ガス", "sector": "電気・ガス業", "industry": "ガス"},
    "9532": {"name": "大阪ガス", "sector": "電気・ガス業", "industry": "ガス"},
    # === サービス業 ===
    "2413": {"name": "エムスリー", "sector": "サービス業", "industry": "医療IT"},
    "4661": {"name": "OLC", "sector": "サービス業", "industry": "レジャー"},
    "4902": {"name": "コニカミノルタ", "sector": "電気機器", "industry": "精密機器"},
    "5019": {"name": "出光興産", "sector": "石油・石炭", "industry": "石油"},
    "5020": {"name": "ENEOSホールディングス", "sector": "石油・石炭", "industry": "石油"},
    "5413": {"name": "日新製鋼", "sector": "鉄鋼", "industry": "鉄鋼"},
    "5631": {"name": "日本製鋼所", "sector": "機械", "industry": "重機械"},
    "6098": {"name": "リクルートHD", "sector": "サービス業", "industry": "人材"},
    "6178": {"name": "日本郵政", "sector": "サービス業", "industry": "郵政"},
    "8253": {"name": "クレディセゾン", "sector": "その他金融", "industry": "カード"},
    "9602": {"name": "東宝", "sector": "情報・通信業", "industry": "映画"},
    "9735": {"name": "セコム", "sector": "サービス業", "industry": "警備"},
    "9766": {"name": "コナミG", "sector": "情報・通信業", "industry": "ゲーム"},
    # === 追加カバー ===
    "3105": {"name": "日清紡HD", "sector": "電気機器", "industry": "繊維・電子"},
    "3436": {"name": "SUMCO", "sector": "金属製品", "industry": "シリコンウエハー"},
}

# 日経225構成銘柄リスト
NIKKEI225_TICKERS = sorted(STOCK_MASTER.keys())

# デフォルトは日経225
DEFAULT_TICKERS = NIKKEI225_TICKERS


def ensure_dirs():
    """必要なディレクトリを作成"""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    (BASE_DIR / "data").mkdir(parents=True, exist_ok=True)


def get_ticker_list() -> list[str]:
    """日経225銘柄リストを返す"""
    if TICKER_LIST_PATH.exists():
        with open(TICKER_LIST_PATH, "r") as f:
            data = json.load(f)
            return data.get("tickers", DEFAULT_TICKERS)
    return DEFAULT_TICKERS


def get_stock_name(code: str) -> str:
    """証券コードから銘柄名を取得"""
    code = str(code).replace(".T", "").strip()
    master = STOCK_MASTER.get(code)
    if master:
        return master["name"]
    return code


def get_stock_info_from_master(code: str) -> dict:
    """マスター辞書から銘柄情報を取得"""
    code = str(code).replace(".T", "").strip()
    master = STOCK_MASTER.get(code, {})
    return {
        "name": master.get("name", code),
        "sector": master.get("sector", "N/A"),
        "industry": master.get("industry", "N/A"),
    }


def to_yf_ticker(code: str) -> str:
    """証券コードをyfinance形式に変換（例: '7203' -> '7203.T'）"""
    code = str(code).strip()
    if not code.endswith(".T"):
        return f"{code}.T"
    return code


def fetch_stock_data(
    ticker: str,
    period: str = "6mo",
    interval: str = "1d",
) -> pd.DataFrame | None:
    """単一銘柄のOHLCVデータを取得"""
    yf_ticker = to_yf_ticker(ticker)
    try:
        stock = yf.Ticker(yf_ticker)
        df = stock.history(period=period, interval=interval)
        if df.empty:
            logger.warning(f"データなし: {yf_ticker}")
            return None
        df.columns = [c.lower().replace(" ", "_") for c in df.columns]
        df["ticker"] = ticker.replace(".T", "")
        return df
    except Exception as e:
        logger.error(f"データ取得エラー: {yf_ticker} - {e}")
        return None


def fetch_stock_info(ticker: str) -> dict | None:
    """銘柄の基本情報を取得"""
    yf_ticker = to_yf_ticker(ticker)
    try:
        stock = yf.Ticker(yf_ticker)
        info = stock.info
        return {
            "ticker": ticker.replace(".T", ""),
            "name": info.get("longName") or info.get("shortName", "N/A"),
            "sector": info.get("sector", "N/A"),
            "industry": info.get("industry", "N/A"),
            "market_cap": info.get("marketCap", 0),
        }
    except Exception as e:
        logger.error(f"銘柄情報取得エラー: {yf_ticker} - {e}")
        return None


def bulk_fetch(
    tickers: list[str] | None = None,
    period: str = "6mo",
    batch_size: int = 50,
    sleep_sec: float = 1.0,
    use_cache: bool = True,
) -> dict[str, pd.DataFrame]:
    """全銘柄のOHLCVデータをバルク取得"""
    ensure_dirs()
    
    if tickers is None:
        tickers = get_ticker_list()
    
    results = {}
    cache_file = CACHE_DIR / f"bulk_data_{datetime.now().strftime('%Y%m%d')}.parquet"
    
    # キャッシュが今日の日付で存在すればロード
    if use_cache and cache_file.exists():
        logger.info(f"キャッシュロード: {cache_file}")
        try:
            cached_df = pd.read_parquet(cache_file)
            for ticker in cached_df["ticker"].unique():
                results[ticker] = cached_df[cached_df["ticker"] == ticker].copy()
            logger.info(f"キャッシュから {len(results)} 銘柄ロード完了")
            return results
        except Exception as e:
            logger.warning(f"キャッシュ読み込みエラー: {e}")
    
    # バッチ処理でダウンロード
    yf_tickers = [to_yf_ticker(t) for t in tickers]
    total = len(yf_tickers)
    
    for i in range(0, total, batch_size):
        batch = yf_tickers[i:i + batch_size]
        batch_str = " ".join(batch)
        logger.info(f"バッチ {i // batch_size + 1}/{(total + batch_size - 1) // batch_size}: {len(batch)} 銘柄取得中...")
        
        try:
            data = yf.download(batch_str, period=period, interval="1d",
                             group_by="ticker", threads=True, progress=False)
            
            if isinstance(data.columns, pd.MultiIndex):
                for yf_t in batch:
                    try:
                        ticker_data = data[yf_t].dropna(how="all")
                        if not ticker_data.empty:
                            ticker_data.columns = [c.lower().replace(" ", "_") for c in ticker_data.columns]
                            code = yf_t.replace(".T", "")
                            ticker_data["ticker"] = code
                            results[code] = ticker_data
                    except (KeyError, Exception) as e:
                        logger.debug(f"銘柄 {yf_t} のデータ取得スキップ: {e}")
            else:
                if not data.empty:
                    data.columns = [c.lower().replace(" ", "_") for c in data.columns]
                    code = batch[0].replace(".T", "")
                    data["ticker"] = code
                    results[code] = data
                    
        except Exception as e:
            logger.error(f"バッチダウンロードエラー: {e}")
        
        if i + batch_size < total:
            time.sleep(sleep_sec)
    
    # キャッシュ保存
    if results:
        try:
            all_data = pd.concat(results.values(), ignore_index=False)
            all_data.to_parquet(cache_file)
            logger.info(f"キャッシュ保存: {cache_file} ({len(results)} 銘柄)")
        except Exception as e:
            logger.warning(f"キャッシュ保存エラー: {e}")
    
    logger.info(f"データ取得完了: {len(results)}/{total} 銘柄")
    return results


def fetch_bulk_info(
    tickers: list[str] | None = None,
    sleep_sec: float = 0.3,
) -> dict[str, dict]:
    """全銘柄の基本情報をバルク取得"""
    ensure_dirs()
    
    if tickers is None:
        tickers = get_ticker_list()
    
    info_cache_file = CACHE_DIR / "stock_info.json"
    
    if info_cache_file.exists():
        mtime = datetime.fromtimestamp(info_cache_file.stat().st_mtime)
        if datetime.now() - mtime < timedelta(days=7):
            with open(info_cache_file, "r") as f:
                cached = json.load(f)
            logger.info(f"銘柄情報キャッシュロード: {len(cached)} 銘柄")
            return cached
    
    results = {}
    for i, ticker in enumerate(tickers):
        info = fetch_stock_info(ticker)
        if info:
            results[ticker.replace(".T", "")] = info
        
        if (i + 1) % 10 == 0:
            logger.info(f"銘柄情報取得: {i + 1}/{len(tickers)}")
        
        time.sleep(sleep_sec)
    
    if results:
        with open(info_cache_file, "w", encoding="utf-8") as f:
            json.dump(results, f, ensure_ascii=False, indent=2)
        logger.info(f"銘柄情報キャッシュ保存: {len(results)} 銘柄")
    
    return results


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    
    print("=== 日経225 データ取得テスト ===")
    tickers = get_ticker_list()
    print(f"対象銘柄数: {len(tickers)}")
    print(f"先頭10: {[(t, get_stock_name(t)) for t in tickers[:10]]}")
