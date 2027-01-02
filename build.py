#!/usr/bin/env python3
# togyu.net 新サイト 静的ビルドスクリプト
# データソース: ~/workspace/togyu-master/ の確定版CSV
# 出力: data/*.json と dist/ 以下の静的HTML一式
# 使い方: python3 build.py
#
# 生成ページ:
#   index.html            トップ
#   bulls/<投稿ID>.html   牛ごとの戦歴
#   search.html           戦歴検索（現在名＋元名）
#   programitiran/index.html 対戦表一覧（現行サイトと同じ形。tournaments.htmlは転送）
#   <YYYYMMDD>result/index.html   結果個別ページ（現行サイトと同じURL形式）
#   <YYYYMMDD>program/index.html  プログラム個別ページ（同上）
#   vote.html             予想・投票（data/upcoming.json の対戦に Supabase で投票）
#   login.html            ログイン／会員登録（Supabase Auth）
# 全ページ共通で supabase-js（CDN）＋ assets/supabase-config.js ＋ assets/auth-nav.js を読み込む
# 注意: 分割push時は最後のコミットのPagesデプロイが届いたか実サイトで確認する（2026-12-25、2分割目が未反映だった）
import csv
import datetime
import hashlib
import html
import json
import os
import re
import shutil
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = Path(os.environ.get("TOGYU_MASTER_DIR") or (Path.home() / "workspace" / "togyu-master"))
DATA_DIR = ROOT / "data"
DIST = ROOT / "dist"

JST = datetime.timezone(datetime.timedelta(hours=9))

# 大会当日（日付が変わった0時〜開始+2時間）の上部表示文言
# （ゆぴ指定 2026-12-29。開催中は対戦開始から）。
NEXT_FIGHT_LIVE_LABEL = "TODAY'S FIGHT"

# リアタイ速報モード（ゆぴ指定 2026-12-29 21:20）。
# 既定はOFF＝開催中は「開催中」表示で枠タップはプログラムへ。
# ゆぴが「速報できる」と言ったら True にして再ビルド・公開するだけで、
# 開催中→「速報中」表示＋枠タップで結果ページへ＋結果ページ上部に
# 「速報中」バッジ、に切り替わる。自動更新の再生成でもこの値が使われる。
# OFFでも結果ページの自動更新（速報データ直接読み取り）は残し、
# バッジ文言だけ「開催中」になる（ゆぴ指定 2027-01-01 一旦開催中に）。
LIVE_REPORT_MODE = True
# 2026-12-30 15:05 結果ページ速報表示（日付が変わるまで）のPages再デプロイ用

# 大会当日のNEXT FIGHT切り替えを止める例外（日付→切り替え時刻）。
# 2026-12-30は15:00に1/1大会へ切り替えず、横綱（結びの大一番）まで
# 全試合が入力されるまではTODAY'S FIGHT／速報中と注目の対戦・日程を
# 12/30分のままにする。全試合入力されたら1/1大会へ切り替える
# （ゆぴ指定 2026-12-30 14:55・15:11）。遅くとも日付が変わる時点で
# 切り替わる。1/1以降は通常通り開始+2時間で切り替わる。
NEXT_FIGHT_HOLD_UNTIL = {
    (2026, 12, 30): datetime.datetime(2027, 1, 1, 0, 0, tzinfo=JST),
}

# 対戦表一覧に出す開催予定（プログラム未公開分。ゆぴ提供 2026-12-31、
# 令和9年1月元旦時点の予定）。日付と大会名だけ出す（場所・主催等は
# 出さない。ゆぴ指定 2026-12-31）。プログラムが公開された日付は
# そちらを優先し、予定行は出さない（build_tournaments で日付照合）。
# 取り消し試合（ゆぴ連絡 2027-01-01：県対抗 大翔王 vs 大来真ジョリー、
# 相手牛の足負傷のため）。結果ページの対戦タイム欄に「不戦勝」と同じ
# 位置・形で「取り消し」と書き、勝ち○は付けない。戦歴・ELO・的中率
# には数えない。スプシ側でもタイム欄に「取り消し」と入れる想定で、
# 自動更新（tools/auto_update.py）も同じ扱いで受け取る。
CANCELLED_MATCHES = {
    "20270101-02": "相手牛の足負傷のため",
    # 2027-01-02 No.5 平成3.4年 心凰 vs かずゆきホワイトドラゴン
    # （心凰の足の負傷、ゆぴ連絡 2027-01-02）
    "20270102-05": "心凰の足の負傷のため",
}


def cancelled_reason(match_key=None, date_key=None, no=None):
    if match_key and match_key in CANCELLED_MATCHES:
        return CANCELLED_MATCHES[match_key]
    if date_key and no:
        return CANCELLED_MATCHES.get(slug(date_key) + f"-{no:02d}", "")
    return ""


SCHEDULED_TOURNAMENTS = [
    {"date_key": (2027, 3, 6), "title": "平成20.21年生卒業記念闘牛大会(仮)"},
    {"date_key": (2027, 3, 7), "title": "平成20.21年生卒業記念闘牛大会(仮)"},
    {"date_key": (2027, 4, 18), "title": "第12徳之島きびまつり闘牛大会"},
    {"date_key": (2027, 5, 1), "title": "厄払い闘牛大会(仮)"},
    {"date_key": (2027, 5, 2),
     "title": "第46回徳之島軽量級優勝旗争奪戦天城町大会"},
    {"date_key": (2027, 5, 3),
     "title": "第46回徳之島中量級優勝旗争奪戦伊仙町大会"},
    {"date_key": (2027, 5, 4),
     "title": "第46回徳之島全島一、ミニ軽量級優勝旗争奪戦伊仙町大会"},
]


def _now_jst():
    """現在時刻（JST）。検証時だけ環境変数 TOGYU_BUILD_NOW（ISO形式）で
    大会当日の夜などを再現できる。通常ビルドでは未設定で実時刻を使う。"""
    raw = os.environ.get("TOGYU_BUILD_NOW", "").strip()
    if raw:
        dt = datetime.datetime.fromisoformat(raw)
        return dt if dt.tzinfo else dt.replace(tzinfo=JST)
    return datetime.datetime.now(JST)


def _deadline_of(t):
    try:
        return datetime.datetime.fromisoformat(
            t.get("deadline") or f"{t['date']}T00:00:00+09:00")
    except (ValueError, KeyError, TypeError):
        return None


def _load_upcoming_tournaments(include_past=False):
    """data/upcoming.json の大会。既定では投票締切（対戦開始）を過ぎた大会を
    除く。大会当日の夜に結果を公開しても、終わった大会をAI予想等が
    再予想しないため（2026-12-23 リハーサル指摘）。"""
    path = DATA_DIR / "upcoming.json"
    if not path.exists():
        return []
    tournaments = sorted(
        json.loads(path.read_text(encoding="utf-8")).get("tournaments", []),
        key=lambda t: t["date"])
    if include_past:
        return tournaments
    now = _now_jst()
    return [t for t in tournaments
            if (_deadline_of(t) is None or now < _deadline_of(t))]


_ASSET_HASH_CACHE = {}


def _asset_url(prefix, name):
    """assets配下のJS等に内容ハッシュの版クエリを付ける（キャッシュ対策）。
    内容が変わった時だけURLが変わるので、公開のたびに手で版を上げる必要がない。"""
    if name not in _ASSET_HASH_CACHE:
        digest = ""
        for base in (DIST / "assets", ROOT / "assets"):
            f = base / name
            if f.exists():
                digest = hashlib.sha256(f.read_bytes()).hexdigest()[:10]
                break
        _ASSET_HASH_CACHE[name] = digest
    digest = _ASSET_HASH_CACHE[name]
    return f"{prefix}assets/{name}" + (f"?v={digest}" if digest else "")


# テスト投稿（戦歴ページではないため除外）
EXCLUDE_BULL_IDS = {"8510"}

ERA = {"令和": 2018, "平成": 1988, "昭和": 1925}


def parse_jp_date(s):
    # '令和8年9月19日' -> (2026, 9, 19)。'令和元年' は1年。日がない場合は day=0。
    if not s:
        return None
    m = re.match(r"(令和|平成|昭和)(元|\d+)年(\d+)月(?:(\d+)日)?", s.strip())
    if not m:
        return None
    era, y, mo, d = m.groups()
    y = 1 if y == "元" else int(y)
    return (ERA[era] + y, int(mo), int(d) if d else 0)


def esc(s):
    return html.escape(str(s or ""), quote=True)


def slug(date_key):
    return "%04d%02d%02d" % date_key


def program_href(date_key, depth=0):
    return "../" * depth + slug(date_key) + "program/"


def result_href(date_key, depth=0):
    return "../" * depth + slug(date_key) + "result/"


# 徳之島内の闘牛場。戦歴の日付リンクは出場した大会へのリンクなので、
# 沖縄・八重山など島外の試合には、同じ日に徳之島の大会があっても付けない
# （ゆぴ指定 2026-12-16）。場所不明の試合も付けない。
TOKUNOSHIMA_VENUES = {"なくさみ館", "わいど〜む あまぎ", "松原闘牛場", "花徳闘牛場"}


def era_date(date_key):
    if not date_key:
        return ""
    y, mo, d = date_key
    if y >= 2019:
        era, ey = "令和", y - 2018
    elif y >= 1989:
        era, ey = "平成", y - 1988
    else:
        era, ey = "昭和", y - 1925
    ey_s = "元" if ey == 1 else str(ey)
    return f"{era}{ey_s}年{mo}月{d}日" if d else f"{era}{ey_s}年{mo}月"


def jp_date(date_key):
    if not date_key:
        return ""
    y, mo, d = date_key
    return f"{y}年{mo}月{d}日" if d else f"{y}年{mo}月"


# ---------------------------------------------------------------- データ読み込み
def load_bulls():
    bulls = []
    with open(SRC / "togyu-bull-master.csv", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            bid = row["投稿ID"].strip()
            if bid in EXCLUDE_BULL_IDS:
                continue
            former = []
            raw = (row["元名リスト"] or "").strip()
            if raw:
                former = [p.strip() for p in re.split(r"\s*/\s*", raw) if p.strip()]
            bulls.append({
                "id": bid,
                "title": row["戦歴タイトル（フル）"].strip(),
                "name": row["現在名"].strip(),
                "former": former,
                # 検索だけに使う別表記（戦歴ページの元名チップには出さない）。
                # プログラム表記で検索する人向け。現在名／元名の確定はゆぴ判断待ちのものも含む。
                "aliases": SEARCH_ALIASES.get(bid, []),
                "old_url": row["戦歴ページURL"].strip(),
            })
    return bulls


# 検索専用の別表記（投稿ID -> プログラム等で使われた表記）
SEARCH_ALIASES = {
    "1034": ["二代目 友心花形"],   # 現在名は二代目 友人花形（改名の可能性、ゆぴ推定）
    "2986": ["進撃 赤荒嵐"],       # 現在名は赤荒嵐
    "918": ["らいとパンダ"],  # 成人記念ライト（元 らいとパンダ。ゆぴ確認 2027-01-01）
}

# 戦歴表記 -> 投稿ID の別名（ID未紐付け行の補完。ゆぴ確認済みのみ）
MATCH_NAME_ALIASES = {
    "虎面": "6094",  # 虎 tiger mask 面（戦闘轟天の戦歴では「虎面」表記）
}


def load_matches():
    matches = []
    path = SRC / "senreki-data" / "matches_unified.csv"
    with open(path, encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            a_name = row["牛A表記"].strip()
            b_name = row["牛B表記"].strip()
            matches.append({
                "date": row["日時"].strip(),
                "date_key": parse_jp_date(row["日時"]),
                "place": row["場所"].strip(),
                "a_id": row["牛A投稿ID"].strip() or MATCH_NAME_ALIASES.get(a_name, ""),
                "a_name": a_name,
                "b_id": row["牛B投稿ID"].strip() or MATCH_NAME_ALIASES.get(b_name, ""),
                "b_name": b_name,
                "winner": row["勝者"].strip(),
                "time": row["対戦タイム"].strip(),
                "note": row["備考"].strip(),
            })
    return matches


def load_tournaments():
    # posts_inventory からプログラム/結果の投稿を日時順に（本文データは未取得）
    items = []
    with open(SRC / "export" / "posts_inventory.csv", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            kind = row["カテゴリー"].split("/")[0].strip()
            if kind not in ("プログラム", "結果"):
                continue
            m = re.search(r"/(\d{4})(\d{2})(\d{2})(program|result)/", row["URL"])
            date_key = None
            if m:
                date_key = (int(m.group(1)), int(m.group(2)), int(m.group(3)))
            cats = [c.strip() for c in row["カテゴリー"].split("/")]
            items.append({
                "title": row["タイトル"].strip(),
                "url": row["URL"].strip(),
                "kind": kind,
                "date_key": date_key,
                "published": row["公開日"].strip(),
                "basho": cats[2] if len(cats) >= 3 else "",
            })
    items.sort(key=lambda x: x["date_key"] or (0, 0, 0), reverse=True)
    return items


# ---------------------------------------------------------------- HTML部品
# 上部ナビは削除（ゆぴ指定 2026-12-11：下に項目があるから要らない）。
# 導線はページ下部のフッターナビ（ログイン／ログアウト含む）に置く。
NAV = [
    ("index", "index.html", "ホーム"),
    ("tournaments", "programitiran/", "対戦表"),
    ("search", "search.html", "戦歴検索"),
    ("vote", "vote.html", "予想ページ"),
    ("rekidai", "rekidai.html", "歴代王者"),
]

# 有料コンテンツ項目（有料会員だけ通常タイルの下に2段目で表示）
PAID_TILES = [
    ("paid-ai", "ai-yosou.html", "AI予想"),
    ("paid-elo", "elo-ranking.html", "ELOランキング"),
    ("paid-moshi", "moshi-taisen.html", "もし対戦"),
    ("paid-hikaku", "taisen-hikaku.html", "詳細比較"),
    ("paid-choushi", "choushi-graph.html", "調子グラフ"),
    ("paid-sim", "taikai-simulation.html", "シミュレーション"),
    ("paid-aishou", "aishou-data.html", "相性データ"),
]


def paid_tiles_html(prefix="", active=""):
    """有料会員だけ表示する有料コンテンツの項目タイル行（初期 hidden、
    auth-nav.js が profiles.plan === "paid" のときだけ表示する）。"""
    tiles = "".join(
        f'<a href="{prefix}{href}"'
        f'{" class=\"active\" aria-current=\"page\"" if key == active else ""}>'
        f'{label}</a>'
        for key, href, label in PAID_TILES)
    return ('<nav class="menu-tiles paid-menu-tiles js-paid-menu" '
            f'aria-label="有料コンテンツ" hidden>{tiles}</nav>')



def page(title, body, depth=0, active="", breadcrumb=None, body_class="", menu=True,
         extra_head_scripts=None, extra_scripts=None, noindex=False):
    prefix = "../" * depth
    # 追加スクリプト（assets/ 配下のファイル名）。有料ページのゲートや
    # 会員ページの決済ボタンなど、特定ページだけに読み込ませるもの。
    head_scripts_html = "".join(
        f'<script src="{_asset_url(prefix, name)}"></script>\n'
        for name in (extra_head_scripts or []))
    extra_scripts_html = "".join(
        f'<script src="{_asset_url(prefix, name)}"></script>\n'
        for name in (extra_scripts or []))
    nav = "\n    ".join(
        f'<a href="{prefix}{href}"'
        f'{" class=\"active\"" if key == active else ""}>{label}</a>'
        for key, href, label in NAV)
    # ホーム以外のページにも項目（メニュータイル）をつける（ゆぴ指定 2026-12-11）
    # 今開いている項目には色をつける（ゆぴ指定 2026-12-11）
    menu_html = ""
    if menu:
        tiles = [("index", "index.html", "ホーム"),
                 ("tournaments", "programitiran/", "対戦表"),
                 ("search", "search.html", "戦歴検索"),
                 ("vote", "vote.html", "予想ページ"),
                 ("rekidai", "rekidai.html", "歴代王者")]
        # 有料会員だけ、通常タイルの下に有料コンテンツの項目タイル行を追加
        # （ゆぴ訂正 2026-12-12：単一タイルではなくAI予想等の項目を並べる）
        menu_html = ('<nav class="menu-tiles page-menu" aria-label="主なページ">'
                     + "".join(
                         f'<a href="{prefix}{href}"'
                         f'{" class=\"active\" aria-current=\"page\"" if key == active else ""}>'
                         f'{label}</a>'
                         for key, href, label in tiles)
                     + '</nav>'
                     + paid_tiles_html(prefix, active))
    # ログインと有料会員は項目タイルから外し、まとめて別の行に置く
    # （ゆぴ指定 2026-12-12：項目がちょっと多い）
    account_html = ""
    if menu:
        account_html = (
            '<nav class="account-links" aria-label="会員メニュー">'
            f'<a class="account-login js-login-link{" active" if active in ("login", "mypage") else ""}" '
            f'href="{prefix}login.html" data-login-href="{prefix}login.html" '
            f'data-mypage-href="{prefix}mypage.html">ログイン</a>'
            f'<a class="account-paid js-member-link{" active" if active in ("paid", "member") else ""}" '
            f'href="{prefix}member.html" data-member-href="{prefix}member.html" '
            f'data-mypage-href="{prefix}mypage.html">会員登録</a>'
            '</nav>')
    # ホーム以外のページにもヘッダー写真（ホームのヒーローと同じ写真）。
    # 項目タイルが上すぎて押しづらいため（ゆぴ指定 2026-12-12）。
    # ホームは menu=False で自前のヒーローがあるので二重にならない。
    header_photo_html = ""
    if menu:
        header_photo_html = ('<div class="site-header-photo" aria-hidden="true">'
                             '<div class="hero-shade"></div></div>')
    crumb_html = ""
    if breadcrumb:
        items = [f'<a href="{prefix}index.html">ホーム</a>'] + [esc(c) for c in breadcrumb]
        crumb_html = '<nav class="breadcrumb">' + " &gt; ".join(items) + "</nav>"
    return f"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta http-equiv="Cache-Control" content="no-cache">
{('<meta name="robots" content="noindex,nofollow">' + chr(10)) if noindex else ''}<meta name="description" content="徳之島闘牛大会の対戦表・結果と、各牛の戦歴。改名した牛も元の名前で検索できます。">
<title>{esc(title)} | 徳之島闘牛サイト</title>
<link rel="icon" type="image/png" sizes="512x512" href="{prefix}image.png">
<link rel="icon" type="image/svg+xml" href="{prefix}favicon.svg">
<link rel="apple-touch-icon" href="{prefix}image.png">
<link rel="manifest" href="{prefix}manifest.webmanifest">
<meta name="theme-color" content="#14100d">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<meta name="apple-mobile-web-app-title" content="徳之島闘牛">
<link rel="stylesheet" href="{prefix}style.css?v=20270101-css87">
<style>html,body{{overflow-x:visible!important;overflow-y:visible!important}}body,.vote-match,.vote-btn{{touch-action:auto!important}}body::before{{pointer-events:none}}footer{{padding-bottom:calc(190px + env(safe-area-inset-bottom,0px))!important}}</style>
<script>try{{var _t=localStorage.getItem("togyu-theme");if(_t)document.documentElement.dataset.theme=_t;}}catch(e){{}}</script>
<script src="https://cdn.jsdelivr.net/npm/@supabase/supabase-js@2/dist/umd/supabase.min.js"></script>
<script src="{_asset_url(prefix, 'supabase-config.js')}"></script>
{head_scripts_html}</head>
<body{(" class=\"" + body_class + "\"") if body_class else ""}>
<!-- ライト／ナイト切替は右上にアイコンで（写真に被ってよい、ゆぴ指定 2026-12-12）。
     固定配置で画面内に収め、見切れないようにする。表示は今のモード。 -->
<button type="button" class="theme-fab" data-theme-toggle aria-label="表示モードを切り替える"><span class="theme-fab-icon" aria-hidden="true">🌙</span><span class="theme-fab-label">ナイト</span></button>
<main>
{header_photo_html}
<div class="pc-logo"><a href="{prefix}index.html"><span class="pc-logo-main">徳之島<em>闘牛</em>サイト</span><span class="pc-logo-sub">TOKUNOSHIMA TOGYU</span></a></div>
{menu_html}
{account_html}
{crumb_html}
{body}
<section class="ads-box js-ads" aria-label="広告" hidden></section>
</main>
<footer>
  <nav class="footer-nav" aria-label="主なページ">
    {nav}
  </nav>
  <p><a href="{prefix}terms/">利用規約</a>　<a href="{prefix}privacy-policy/">プライバシーポリシー</a>　<a href="{prefix}tokushoho/">特定商取引法に基づく表記</a></p>
  <p>徳之島闘牛サイト</p>
</footer>
<script src="{_asset_url(prefix, 'auth-nav.js')}"></script>
<script src="{_asset_url(prefix, 'ads.js')}"></script>
<script src="{_asset_url(prefix, 'theme.js')}"></script>
{extra_scripts_html}</body>
</html>
"""


def bull_link(bid, name, depth=1, bold=False):
    label = f'<span class="winner-name">{esc(name)}</span>' if bold else esc(name)
    if bid:
        prefix = "../" * depth
        return f'<a href="{prefix}bulls/{esc(bid)}.html">{label}</a>'
    return label


def former_display(f):
    """元名表示：ラベルと重複する先頭の「元」を落とす（元沖縄 ○○→沖縄 ○○）。"""
    return re.sub(r"^元\s*", "", f or "").strip()


def former_chip(f):
    """戦歴ページの元名チップ。「元沖縄 ○○」は「元名：沖縄 ○○」ではなく
    「元沖縄名：○○」と表示する（ゆぴ指定 2026-12-12）。八重山も同様。"""
    for prefix in ("元沖縄", "元八重山"):
        if (f or "").startswith(prefix):
            return f"{prefix}名：{f[len(prefix):].strip()}"
    return f"元名：{former_display(f)}"


def former_groups(former):
    """元名を場所ごとにまとめた表示文字列のリスト（ゆぴ指定 2026-12-25）。

    「元」だけ・前置きなし＝徳之島（島）、「元沖縄」「元八重山」＝その場所。
    同じ場所が複数あればラベル1回＋名前を半角「,」区切り、場所が混在すれば
    グループごとに分ける。グループの並びは元名リストで最初に出た順。"""
    groups = {}
    for f in former or []:
        label, name = "元名", former_display(f)
        for prefix in ("元沖縄", "元八重山"):
            if (f or "").startswith(prefix):
                label, name = f"{prefix}名", f[len(prefix):].strip()
                break
        if name:
            groups.setdefault(label, []).append(name)
    return [f"{label}：{','.join(names)}" for label, names in groups.items()]


def result_badge(result):
    cls = {"勝ち": "result-win", "負け": "result-lose"}.get(result, "result-draw")
    return f'<span class="{cls}">{esc(result)}</span>'


def title_label_class(label):
    return {"チャンピオン": "champion",
            "チャレンジャー": "challenger"}.get(label, "")


# ---------------------------------------------------------------- ページ生成
def build_home_page(bulls, matches, tournaments, by_date, program_dates,
                    programs_by_date, output_filename="index.html",
                    page_title="トップ", mockup=False):
    """ホーム（index.html）。ゆぴ確認済みのホーム強化モックアップ構成を
    本体に反映したもの（2026-12-12）。同じ構成でモックアップページ
    （home-mockup.html）も生成する。
    並びはゆぴ指定（2026-12-12）：最新記事／勝敗予想受付中／注目の対戦／
    現チャンピオン／連勝牛（5位まで）／闘牛大会日程／闘牛場。ヒーローには
    次の大会までの「あと何日」カウントダウンを置く。"""
    import urllib.parse
    jst = JST
    now = _now_jst()
    today_key = (now.year, now.month, now.day)
    bull_by_id = {b["id"]: b for b in bulls}
    bull_index = _bull_name_index(bulls)

    def internal_href(t):
        dk = t["date_key"]
        if t["kind"] == "プログラム" and dk in program_dates:
            return program_href(dk)
        if t["kind"] == "結果" and dk in by_date:
            return result_href(dk)
        return t["url"]

    # 予想対象大会（締切前）と、大会日 -> 締切時刻の対応表。
    # 締切は upcoming.json だけでなく vote_archive.json（終わって移した大会）
    # からも引く。結果公開時に大会をarchiveへ移した後でも、ホームの
    # 次大会判定が締切を見られるようにするため（2026-12-23）。
    vote_tournaments = []
    deadline_by_date = {}
    all_vote_by_date = {}
    for fname in ("upcoming.json", "vote_archive.json"):
        path = DATA_DIR / fname
        if not path.exists():
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        for t in sorted(data.get("tournaments", []), key=lambda x: x["date"]):
            deadline = _deadline_of(t)
            if deadline is None:
                continue
            deadline_by_date[t["date"]] = deadline
            all_vote_by_date.setdefault(t["date"], t)
            if fname == "upcoming.json" and now < deadline:
                vote_tournaments.append((t, deadline))

    # 今後の大会とヒーロー（カウントダウン付き）。
    # NEXT FIGHT／注目の対戦／大会日程の切り替えは対戦開始の2時間後
    # （ゆぴ指定 2026-12-23。大会自体が2〜2時間半位で終わるため）。
    # 当日0時から上部は TODAY'S FIGHT、開始〜+2時間は下枠が開催中表示
    # （速報モードONの時だけ速報中表示）
    # （ゆぴ指定 2026-12-29）。投票締切は開始時刻のままで、
    # ここでは変えない。静的サイトでも開始・+2時間を跨いで自動で
    # 切り替わるよう、次の大会分の表示を <template> に埋め込んで
    # クライアントJSが時刻で差し替える（再公開なしで切り替わる）。
    def _start_of(t):
        dk = t["date_key"]
        return deadline_by_date.get(
            f"{dk[0]:04d}-{dk[1]:02d}-{dk[2]:02d}",
            datetime.datetime(dk[0], dk[1], dk[2], 13, 0, tzinfo=jst))

    def _cancelled_count(dk):
        prefix = slug(tuple(dk)) + "-"
        return sum(1 for k in CANCELLED_MATCHES if k.startswith(prefix))

    def _is_complete(t):
        dk = tuple(t["date_key"])
        prog = programs_by_date.get(dk)
        # 取り消し試合は戦歴行が無いので、解決済みとして数える
        # （2027-01-01 県対抗。数えないと全試合入力後も切り替わらない）
        return bool(prog and prog.get("matches")
                    and len(by_date.get(dk, [])) + _cancelled_count(dk)
                    >= len(prog["matches"]))

    def _switch_at(t):
        # 全試合入力済みのビルドでは次の大会へ切り替える
        # （ゆぴ指定 2026-12-30・2027-01-01）。入力直後（再生成前）は
        # ホーム側JSが速報データを見て切り替える。
        if _is_complete(t):
            return _start_of(t)
        hold = NEXT_FIGHT_HOLD_UNTIL.get(tuple(t["date_key"]))
        if hold:
            return hold
        return _start_of(t) + datetime.timedelta(hours=2)

    candidates = [t for t in tournaments
                  if t["kind"] == "プログラム" and t["date_key"]
                  and now < _switch_at(t)]
    candidates.sort(key=lambda t: (_start_of(t), t["date_key"]))

    def render_next(t, rest, initial=False):
        """大会tをNEXT FIGHTとして表示する hero／注目の対戦／日程 を作る。"""
        dk = t["date_key"]
        date_iso = f"{dk[0]:04d}-{dk[1]:02d}-{dk[2]:02d}"
        weekday = "月火水木金土日"[datetime.date(*dk).weekday()]
        prog = programs_by_date.get(dk)
        meta_line = ""
        if prog and prog.get("meta"):
            meta_line = esc(re.sub(r"^日\s*時：.*?日\s*", "", prog["meta"][0]))
        vote_t = all_vote_by_date.get(date_iso)
        deadline = _start_of(t)
        switch_at = _switch_at(t)
        day_start = datetime.datetime(dk[0], dk[1], dk[2], 0, 0, tzinfo=jst)
        # ビルド時点で当日／開催中なら、JSなしでもその表示になるよう
        # 初期表示に反映する。テンプレート分はJSが時刻で切り替える。
        today_now = initial and day_start <= now < switch_at
        live_now = initial and deadline <= now < switch_at
        # 枠全体がリンク（ゆぴ指定 2026-12-23）。通常は開始前も開催中も
        # プログラムへ飛び、開催中は「開催中」だけを中央に表示する。
        # 速報モードON（LIVE_REPORT_MODE）の時だけ、開催中は結果ページへ
        # 飛んで「速報中」表示になる（ゆぴ指定 2026-12-29 21:20）。
        live_label = "速報中" if LIVE_REPORT_MODE else "開催中"
        countdown_html = f"""
<a class="hm-countdown{' is-live' if live_now else ''}" href="{esc(result_href(dk) if (live_now and LIVE_REPORT_MODE) else internal_href(t))}" data-countdown-to="{esc(deadline.isoformat())}" data-program-href="{esc(internal_href(t))}" data-result-href="{esc(result_href(dk))}" data-live-report="{'1' if LIVE_REPORT_MODE else '0'}">
<span class="hm-countdown-label">対戦開始まで</span>
<strong class="hm-countdown-value">{live_label if live_now else 'あと計算中…'}</strong>
</a>"""
        hero_html = f"""
<section class="hero hm-hero" data-nf-hero data-nf-current="{esc(date_iso)}" data-nf-day-start="{esc(day_start.isoformat())}" data-nf-start="{esc(deadline.isoformat())}" data-nf-switch-at="{esc(switch_at.isoformat())}" data-nf-live-label="{esc(NEXT_FIGHT_LIVE_LABEL)}" data-nf-hold="{'1' if tuple(dk) in NEXT_FIGHT_HOLD_UNTIL else '0'}" data-nf-match-total="{len(prog['matches']) if prog and prog.get('matches') else 0}" data-nf-cancelled="{_cancelled_count(dk)}">
<div class="hero-shade"></div>
<div class="hero-in">
<p class="hero-kicker" data-nf-kicker>{esc(NEXT_FIGHT_LIVE_LABEL) if today_now else 'NEXT FIGHT'}</p>
<h1 class="hero-title"><a href="{esc(internal_href(t))}">{esc(t['title'])}</a></h1>
<p class="hero-when">{dk[1]}月{dk[2]}日（{weekday}）{('　' + meta_line) if meta_line else ''}</p>
{countdown_html}
</div>
</section>"""
        rows = "\n".join(
            f'<a class="dark-row" href="{esc(internal_href(r))}">'
            f'<span class="dark-row-main">{esc(r["title"])}</span>'
            f'<span class="dark-row-date">{r["date_key"][1]}/{r["date_key"][2]}</span></a>'
            for r in rest)
        schedule_html = f"""<div data-nf-schedule>
<h2 class="section-title">闘牛大会日程</h2>
{rows}</div>"""

        # 注目の対戦（ゆぴ指定 2026-12-12）：1番上と一番下の試合と、
        # 番付に指名特別・スペシャルマッチ・争奪戦等を含む試合を入れる
        featured_inner = ""
        if prog and prog.get("matches"):
            last_idx = len(prog["matches"]) - 1
            picked = [(idx, pm) for idx, pm in enumerate(prog["matches"])
                      if idx in (0, last_idx)
                      or any(word in (pm.get("banzuke") or "")
                             for word in ("指名", "スペシャル", "争奪戦"))]
            cards = []
            for idx, pm in picked:
                sides = []
                side_names = {}
                for side_key in ("east", "west"):
                    cell = pm.get(side_key) or {}
                    name = cell.get("name") or cell.get("head") or ""
                    bid = cell.get("bull_id") or ""
                    # 個別例外を対戦表と同じく効かせる（例：「靁 Raihou 宝」は
                    # 全体が牛名で、末尾の「宝」だけの別牛へはリンクしない。
                    # ゆぴ確認 2026-12-12）
                    head_full = cell.get("head") or ""
                    for table in (CELL_DISPLAY_OVERRIDES,
                                  CELL_DISPLAY_OVERRIDES_BY_HEAD):
                        for (d, sd, hp), val in table.items():
                            if d == slug(dk) and sd == side_key \
                                    and head_full.startswith(hp):
                                if "name" in val:
                                    name = val["name"]
                                if val.get("no_record_link"):
                                    bid = ""
                    side_names[side_key] = name
                    name_html = (f'<a href="bulls/{esc(bid)}.html">{esc(name)}</a>'
                                 if bid in bull_by_id else esc(name))
                    district = cell.get("district") or pm.get(
                        f"{side_key}_district") or ""
                    title_label = next(
                        (w for w in ("チャンピオン", "チャレンジャー")
                         if w in (cell.get("prefix") or "").split()), "")
                    title_label_html = (
                        f'<span class="hm-vs-title {title_label_class(title_label)}">'
                        f'{esc(title_label)}</span>' if title_label else "")
                    record = cell.get("record") or ""
                    # デビュー戦は元データ（プログラム）に記載がある牛だけ
                    # 文字で出す。記載が無ければ何も書かない
                    # （戦歴ページが無いだけでは付けない。ゆぴ指定 2026-12-12）
                    debut_label = cell.get("debut_label") or ""
                    if debut_label and debut_label not in record:
                        record = (f"{debut_label}・{record}" if record
                                  else debut_label)
                    sides.append(f"""
<div class="hm-vs-side hm-vs-{side_key}">
<span class="hm-vs-district">{esc(district)}</span>
{title_label_html}
<strong class="hm-vs-name">{name_html}</strong>
<span class="hm-vs-record">{esc(record)}</span>
</div>""")
                vote_link = ""
                vote_total_html = ""
                my_vote_html = ""
                if vote_t and idx < len(vote_t.get("matches", [])):
                    mk = vote_t["matches"][idx]["match_key"]
                    # 締切（対戦開始）後は「予想する」リンクを出さない。
                    # ビルド時点で締切後なら初期表示から外し、テンプレート分は
                    # JSが締切時刻で隠す。投票合計は締切後も表示する。
                    if not (initial and now >= deadline):
                        vote_link = (
                            f'<a class="hm-card-link hm-card-vote" '
                            f'href="vote.html?match={esc(mk)}'
                            f'#vote-m-{esc(mk)}" '
                            f'data-vote-link-deadline="{esc(deadline.isoformat())}">'
                            f'この対戦を予想する</a>')
                    # 合計の投票人数はログインの有無にかかわらず表示
                    # （ゆぴ希望 2026-12-15。内訳・支持率は出さない）
                    vote_total_html = (
                        f'<p class="hm-vote-total" data-vote-total '
                        f'data-match-key="{esc(mk)}" '
                        f'data-deadline="{esc(deadline.isoformat())}" '
                        f'hidden></p>')
                    # ログイン中の本人が投票済みなら「あなたは○○を予想中」を
                    # 出す（ゆぴ希望 2026-12-30）。表示は vote-totals.js が
                    # 本人の投票行を読んで行う。未投票・未ログインでは出ない。
                    # 管理者の投票も本人の画面では出す（集計除外とは別）。
                    _fw = vote_t["matches"][idx].get("winner") or (
                        "cancelled" if vote_t["matches"][idx].get(
                            "cancelled") else "")
                    my_vote_html = (
                        f'<p class="hm-my-vote" data-my-vote '
                        f'data-match-key="{esc(mk)}" '
                        f'data-deadline="{esc(deadline.isoformat())}" '
                        f'data-winner="{esc(_fw)}" '
                        f'data-east-name="{esc(side_names.get("east", ""))}" '
                        f'data-west-name="{esc(side_names.get("west", ""))}" '
                        f'hidden></p>')
                cards.append(f"""
<article class="hm-vs-card">
<p class="hm-vs-banzuke">{esc(pm.get('banzuke') or '対戦')}</p>
<div class="hm-vs-grid">{sides[0]}<span class="hm-vs-mark">VS</span>{sides[1]}</div>
{my_vote_html}
{vote_total_html}
<div class="hm-card-links">
<a class="hm-card-link" href="{esc(internal_href(t))}">プログラムを見る</a>
{vote_link}
</div>
</article>""")
            if cards:
                featured_inner = f"""
<h2 class="section-title">注目の対戦</h2>
<p class="hm-section-lead">{dk[1]}月{dk[2]}日大会の見どころをピックアップ</p>
{''.join(cards)}"""
        featured_html = f'<div data-nf-featured>{featured_inner}</div>'
        return hero_html, featured_html, schedule_html

    def render_none():
        hero_html = """
<section class="hero hm-hero" data-nf-hero data-nf-current="none">
<div class="hero-shade"></div>
<div class="hero-in">
<p class="hero-kicker">TOKNOSHIMA BULLFIGHTING</p>
<h1 class="hero-title">徳之島闘牛サイト</h1>
<p class="hero-when">対戦表・結果と、各牛の戦歴</p>
</div>
</section>"""
        return (hero_html, '<div data-nf-featured></div>',
                '<div data-nf-schedule></div>')

    if candidates:
        hero_html, featured_html, schedule_html = render_next(
            candidates[0], candidates, initial=True)
        templates = []
        for i, t in enumerate(candidates[1:], start=1):
            dk = t["date_key"]
            date_iso = f"{dk[0]:04d}-{dk[1]:02d}-{dk[2]:02d}"
            h, f, s = render_next(t, candidates[i:])
            templates.append(
                f'<template data-nf-variant="{esc(date_iso)}" '
                f'data-nf-switch-at="{esc(_switch_at(t).isoformat())}">'
                f'{h}{f}{s}</template>')
        h, f, s = render_none()
        templates.append(
            f'<template data-nf-variant="none">{h}{f}{s}</template>')
        next_fight_templates_html = "\n".join(templates)
    else:
        hero_html, featured_html, schedule_html = render_none()
        next_fight_templates_html = ""

    # NEXT FIGHTの自動切り替え＋カウントダウン＋締切後の投票導線隠し。
    # 1秒ごとに判定するので、ページを開いたまま当日0時・開始・開始+2時間を
    # 跨いでも TODAY'S FIGHT→開催中（速報モード時は速報中）→次の大会へ切り替わる。
    countdown_script = next_fight_templates_html + """
<script>
(function () {
  var templates = Array.prototype.slice.call(
    document.querySelectorAll("template[data-nf-variant]"));
  function pad(n) { return (n < 10 ? "0" : "") + n; }
  function swapTo(tpl) {
    var frag = tpl.content;
    var pairs = [["[data-nf-hero]", "[data-nf-hero]"],
                 ["[data-nf-featured]", "[data-nf-featured]"],
                 ["[data-nf-schedule]", "[data-nf-schedule]"]];
    pairs.forEach(function (pair) {
      var cur = document.querySelector(pair[0]);
      var next = frag.querySelector(pair[1]);
      if (cur && next) cur.replaceWith(next.cloneNode(true));
    });
    if (window.togyuRefreshVoteTotals) window.togyuRefreshVoteTotals();
  }
  function tick() {
    var nowMs = Date.now();
    // 切り替え判定：現在の大会の開始+2時間を過ぎたら、
    // まだ切り替え時刻が来ていない最初の大会（無ければ通常表示）へ。
    var hero = document.querySelector("[data-nf-hero]");
    if (hero && templates.length) {
      var curSwitch = Date.parse(hero.getAttribute("data-nf-switch-at") || "");
      if (!isNaN(curSwitch) && nowMs >= curSwitch) {
        var chosen = null;
        templates.forEach(function (tpl) {
          if (chosen) return;
          var sw = Date.parse(tpl.getAttribute("data-nf-switch-at") || "");
          if (!isNaN(sw) && nowMs < sw) chosen = tpl;
        });
        if (!chosen) {
          templates.forEach(function (tpl) {
            if (tpl.getAttribute("data-nf-variant") === "none") chosen = tpl;
          });
        }
        if (chosen
            && chosen.getAttribute("data-nf-variant")
               !== hero.getAttribute("data-nf-current")) {
          swapTo(chosen);
          hero = document.querySelector("[data-nf-hero]");
        }
      }
    }
    // 当日表示：日付が変わった0時から上部は TODAY'S FIGHT。
    // 下の枠の「開催中」（速報モード時は「速報中」）は対戦開始〜開始+2時間
    // だけ（ゆぴ指定 2026-12-29）。当日0時〜開始前はカウントダウンのまま。
    if (hero) {
      var dayStart = Date.parse(hero.getAttribute("data-nf-day-start") || "");
      var start = Date.parse(hero.getAttribute("data-nf-start") || "");
      var sw2 = Date.parse(hero.getAttribute("data-nf-switch-at") || "");
      var live = !isNaN(start) && !isNaN(sw2)
        && nowMs >= start && nowMs < sw2;
      var isToday = !isNaN(dayStart) && !isNaN(sw2)
        && nowMs >= dayStart && nowMs < sw2;
      var kicker = hero.querySelector("[data-nf-kicker]");
      if (kicker) {
        kicker.textContent = isToday
          ? (hero.getAttribute("data-nf-live-label") || "TODAY'S FIGHT")
          : "NEXT FIGHT";
      }
      var box = hero.querySelector("[data-countdown-to]");
      if (box) {
        var label = box.querySelector(".hm-countdown-label");
        var value = box.querySelector(".hm-countdown-value");
        var diff = start - nowMs;
        box.classList.toggle("is-live", live);
        // 通常は開始前も開催中もプログラムへ。速報モードONの時だけ
        // 開催中は枠タップで結果ページへ（ゆぴ指定 2026-12-29 21:20）。
        var liveReport = box.getAttribute("data-live-report") === "1";
        var dest = (live && liveReport)
          ? box.getAttribute("data-result-href")
          : box.getAttribute("data-program-href");
        if (dest) box.setAttribute("href", dest);
        if (live) {
          if (value) value.textContent = liveReport ? "速報中" : "開催中";
        } else if (diff > 0) {
          if (label) label.textContent = "対戦開始まで";
          var s = Math.floor(diff / 1000);
          var d = Math.floor(s / 86400);
          var h = Math.floor((s % 86400) / 3600);
          var m = Math.floor((s % 3600) / 60);
          var sec = s % 60;
          if (value) {
            value.textContent = "あと" + d + "日 " + pad(h) + "時間"
              + pad(m) + "分" + pad(sec) + "秒";
          }
        }
      }
    }
    // 投票締切（対戦開始）を過ぎた「予想する」導線は隠す。
    document.querySelectorAll("[data-vote-link-deadline]").forEach(
      function (el) {
        if (nowMs >= Date.parse(el.getAttribute("data-vote-link-deadline"))) {
          el.hidden = true;
        }
      });
    var voteSection = document.querySelector("[data-vote-section]");
    if (voteSection) {
      var anyOpen = false;
      voteSection.querySelectorAll("[data-vote-row-deadline]").forEach(
        function (el) {
          var closed = nowMs
            >= Date.parse(el.getAttribute("data-vote-row-deadline"));
          el.hidden = closed;
          if (!closed) anyOpen = true;
        });
      voteSection.hidden = !anyOpen;
    }
  }
  tick();
  setInterval(tick, 1000);
  // 全試合が入力されたら次の大会表示へ切り替える
  // （ゆぴ指定 2026-12-30 15:11・2027-01-01）。
  // 速報データを30秒ごとに確認するので、再生成・公開を待たない。
  // 取り消し試合は速報データに入らないので、解決済みとして足す。
  function checkComplete() {
    var hero = document.querySelector("[data-nf-hero]");
    if (!hero) return;
    var startMs = Date.parse(hero.getAttribute("data-nf-start") || "");
    if (isNaN(startMs) || Date.now() < startMs) return;
    var total = parseInt(hero.getAttribute("data-nf-match-total") || "0", 10)
      - parseInt(hero.getAttribute("data-nf-cancelled") || "0", 10);
    var current = hero.getAttribute("data-nf-current") || "";
    if (!total || !window.TOGYU_SUPABASE_URL
        || !window.TOGYU_SUPABASE_PUBLISHABLE_KEY) return;
    var slug = current.replace(/-/g, "");
    fetch(window.TOGYU_SUPABASE_URL +
      "/rest/v1/live_results?select=match_key&match_key=like." + slug + "-*",
      { cache: "no-store", headers: {
        apikey: window.TOGYU_SUPABASE_PUBLISHABLE_KEY,
        Authorization: "Bearer " + window.TOGYU_SUPABASE_PUBLISHABLE_KEY
      } })
      .then(function (res) { return res.ok ? res.json() : []; })
      .then(function (rows) {
        var seen = {};
        (rows || []).forEach(function (r) { seen[r.match_key] = true; });
        if (Object.keys(seen).length < total) return;
        var nowMs = Date.now();
        var chosen = null;
        templates.forEach(function (tpl) {
          if (chosen) return;
          var sw = Date.parse(tpl.getAttribute("data-nf-switch-at") || "");
          if (!isNaN(sw) && nowMs < sw) chosen = tpl;
        });
        if (!chosen) {
          templates.forEach(function (tpl) {
            if (tpl.getAttribute("data-nf-variant") === "none") chosen = tpl;
          });
        }
        if (chosen
            && chosen.getAttribute("data-nf-variant") !== current) {
          swapTo(chosen);
          tick();
        }
      })
      .catch(function () {});
  }
  setTimeout(checkComplete, 800);
  setInterval(checkComplete, 30000);
})();
</script>"""

    # 予想の盛り上がり（投票受付中大会への導線）
    vote_html = ""
    if vote_tournaments:
        vote_rows = []
        for t, deadline in vote_tournaments:
            y, mo, d = (int(x) for x in t["date"].split("-"))
            weekday = "月火水木金土日"[datetime.date(y, mo, d).weekday()]
            first_key = (t["matches"][0]["match_key"]
                         if t.get("matches") else "")
            href = (f"vote.html?match={esc(first_key)}#vote-m-{esc(first_key)}"
                    if first_key else "vote.html")
            vote_rows.append(f"""
<a class="hm-vote-row" href="{href}" data-vote-row-deadline="{esc(deadline.isoformat())}">
<span class="hm-vote-date">{mo}/{d}<small>（{weekday}）</small></span>
<span class="hm-vote-main"><strong>{esc(t['title'])}</strong>
<small>全{len(t.get('matches', []))}試合・投票締切 {mo}月{d}日 {deadline:%H:%M}</small></span>
<span class="hm-vote-go">予想する ›</span>
</a>""")
        vote_html = f"""<div data-vote-section>
<h2 class="section-title">勝敗予想 受付中</h2>
<p class="hm-section-lead">勝つと思う牛をタップして予想しよう。締切までは変更・取り消しOK</p>
{''.join(vote_rows)}
<a class="vote-cta" href="vote.html">予想ページで投票する</a></div>"""

    # 連勝中の牛ランキング（直近2年以内に試合がある牛）
    results_by_bull = defaultdict(list)
    for m in matches:
        for side in ("a", "b"):
            bid = m[f"{side}_id"]
            if bid not in bull_by_id:
                continue
            if m["winner"] == "引き分け":
                result = "分"
            elif (m["winner"] == "A") == (side == "a"):
                result = "勝"
            else:
                result = "敗"
            results_by_bull[bid].append((m["date_key"] or (0, 0, 0), result, m))
    streak_rows = []
    cutoff = (now.date() - datetime.timedelta(days=730))
    cutoff_key = (cutoff.year, cutoff.month, cutoff.day)
    for bid, rows in results_by_bull.items():
        rows.sort(key=lambda x: x[0], reverse=True)
        if not rows or rows[0][0] < cutoff_key:
            continue
        streak = 0
        for _dk, result, _m in rows:
            if result == "勝":
                streak += 1
            else:
                break
        if streak < 3:
            continue
        wins = sum(1 for _dk, r, _m in rows if r == "勝")
        losses = sum(1 for _dk, r, _m in rows if r == "敗")
        draws = sum(1 for _dk, r, _m in rows if r == "分")
        streak_rows.append((streak, wins, rows[0][0], bid, losses, draws,
                            rows[0][2]["date"]))
    streak_rows.sort(reverse=True)
    streak_html = ""
    if streak_rows:
        items = []
        for rank, (streak, wins, _dk, bid, losses, draws, last_date) in \
                enumerate(streak_rows[:5], 1):
            items.append(f"""
<a class="hm-rank-row" href="bulls/{esc(bid)}.html">
<span class="hm-rank-no">{rank}</span>
<span class="hm-rank-main"><strong>{esc(bull_by_id[bid]['name'])}</strong>
<small>{wins}勝{losses}敗{draws}分・最終戦 {esc(last_date)}</small></span>
<span class="hm-streak-badge">{streak}連勝中</span>
</a>""")
        streak_html = f"""
<h2 class="section-title">連勝牛ベスト5</h2>
<p class="hm-section-lead">直近の試合から連勝が続いている牛を、連勝数の多い順に5頭紹介します。名前を押すと戦歴が見られます</p>
{''.join(items)}"""

    # 歴代王者ハイライト（現チャンピオン4階級）
    # 名前は最新のプログラムの表記を採用する（ゆぴ指定 2026-12-12。
    # 例：突撃 ヤッチャうよ→突撃☆ヤッチャ、Tyson→TYSON）
    def latest_program_name(bid, fallback):
        if not bid:
            return fallback
        for dk in sorted(programs_by_date, reverse=True):
            prog = programs_by_date[dk]
            for pm in prog.get("matches", []):
                for side in ("east", "west"):
                    cell = pm.get(side) or {}
                    if cell.get("bull_id") != bid:
                        continue
                    prefix = (cell.get("prefix") or "").strip()
                    name = (cell.get("name") or cell.get("head")
                            or fallback).strip()
                    head_full = cell.get("head") or ""
                    for table in (CELL_DISPLAY_OVERRIDES,
                                  CELL_DISPLAY_OVERRIDES_BY_HEAD):
                        for (d, sd, hp), val in table.items():
                            if d == slug(dk) and sd == side \
                                    and head_full.startswith(hp):
                                prefix = val.get("prefix", prefix)
                                name = val.get("name", name)
                    # チャンピオン／チャレンジャー等の肩書きと祝い表記は
                    # 牛名ではないので外し、それ以外はプログラム通り並べる
                    tokens = [t for t in prefix.split()
                              if t not in ("チャンピオン", "チャレンジャー")
                              and not t.startswith("祝")]
                    return " ".join(tokens + [name]).strip() or fallback
        return fallback

    champ_cards = []
    for slug_name, _title in REKIDAI_CLASSES:
        path = DATA_DIR / "rekidai" / f"{slug_name}.txt"
        if not path.exists():
            continue
        rows = []
        for line in path.read_text(encoding="utf-8").splitlines():
            if "|" in line and not line.startswith(("#", ">", "!")):
                rows.append([c.strip() for c in line.split("|")])
        if not rows:
            continue
        first = rows[0]
        _no, champ, opp, _time, date, place, _note = (first + [""] * 7)[:7]
        # 防衛回数：歴代王者データで先頭から同じ王者が続く行数-1
        # （ゆぴ指定 2027-01-01）。まだ防衛戦が無ければ別の文言。
        defenses = 0
        for row in rows[1:]:
            if len(row) > 1 and _norm_name(row[1]) == _norm_name(champ):
                defenses += 1
            else:
                break
        defense_label = (f"{defenses}度防衛中" if defenses
                         else "新チャンピオン・初防衛戦へ")
        bid = _resolve_vote_name(bull_index, champ)
        champ = latest_program_name(bid, champ)
        champ_html = (f'<a href="bulls/{esc(bid)}.html">{esc(champ)}</a>'
                      if bid in bull_by_id else esc(champ))
        champ_cards.append(f"""
<article class="hm-champ-card">
<p class="hm-champ-class">{esc(REKIDAI_SHORT[slug_name])}チャンピオン <span class="hm-champ-defense">{esc(defense_label)}</span></p>
<strong class="hm-champ-name">{champ_html}</strong>
<p class="hm-champ-meta">{esc(date)}・{esc(place)}<br>{esc(opp)}に勝利</p>
<a class="hm-card-link" href="{esc(slug_name)}.html">歴代王者を見る</a>
</article>""")
    champ_html = ""
    if champ_cards:
        champ_html = f"""
<h2 class="section-title">現チャンピオン</h2>
<div class="hm-champ-grid">{''.join(champ_cards)}</div>"""

    # 最新記事（現在のホームと同じ）
    def pub_key(t):
        return (t["published"] or "", t["date_key"] or (0, 0, 0))
    latest = sorted(tournaments, key=pub_key, reverse=True)[:5]
    latest_items = []
    for t in latest:
        dk = t["date_key"]
        date_label = f"{dk[1]}/{dk[2]}" if dk else ""
        kind = "結果" if t["kind"] == "結果" else "プログラム"
        latest_items.append(f"""
<a class="dark-row" href="{esc(internal_href(t))}">
<span class="dark-row-main">{esc(t['title'])}<small>{kind}</small></span>
<span class="dark-row-date">{esc(date_label)}</span>
</a>""")

    # 闘牛場マップ（現在のホームと同じ）
    venue_items = []
    for vname, vaddr in [
            ("徳之島なくさみ館", "鹿児島県大島郡伊仙町大字目手久626"),
            ("わいど〜む あまぎ", "鹿児島県大島郡天城町大字浅間331-6"),
            ("松原闘牛場", "鹿児島県大島郡天城町松原57"),
            ("花徳闘牛場", "鹿児島県大島郡徳之島町花徳3357-1")]:
        q = urllib.parse.quote(f"{vname} {vaddr}")
        venue_items.append(f"""
<details class="venue">
<summary><strong>{esc(vname)}</strong><span>住所：{esc(vaddr)}</span><span class="venue-map-label">地図を開く</span></summary>
<div class="venue-map">
<iframe title="{esc(vname)}の地図" loading="lazy" referrerpolicy="no-referrer-when-downgrade"
 src="https://www.google.com/maps?q={q}&amp;output=embed"></iframe>
<p><a href="https://www.google.com/maps/search/?api=1&amp;query={q}" target="_blank" rel="noopener">Googleマップで開く</a></p>
</div>
</details>""")

    mockup_note = ('<p class="hm-mockup-note">'
                   '※ホーム強化のモックアップです（本体のホームと同じ構成です）</p>'
                   if mockup else "")
    body = f"""
{hero_html}
<div class="pc-logo"><a href="index.html"><span class="pc-logo-main">徳之島<em>闘牛</em>サイト</span><span class="pc-logo-sub">TOKUNOSHIMA TOGYU</span></a></div>
<nav class="menu-tiles" aria-label="主なページ">
<a href="index.html" class="active" aria-current="page">ホーム</a>
<a href="programitiran/">対戦表</a>
<a href="search.html">戦歴検索</a>
<a href="vote.html">予想ページ</a>
<a href="rekidai.html">歴代王者</a>
</nav>
{paid_tiles_html("", "index")}
<nav class="account-links" aria-label="会員メニュー">
<a class="account-login js-login-link" href="login.html" data-login-href="login.html" data-mypage-href="mypage.html">ログイン</a>
<a class="account-paid js-member-link" href="member.html" data-member-href="member.html" data-mypage-href="mypage.html">会員登録</a>
</nav>
<h2 class="section-title">最新記事</h2>
{''.join(latest_items)}
{vote_html}
<div class="pc-home-cols"><div class="pc-home-main">
{featured_html}
<div class="pc-home-fill">
<div class="pc-fill-card"><h3>勝敗予想 受付中</h3><p>次の大会の全試合を予想しよう<br>締切は対戦開始まで</p><a class="pc-fill-btn" href="vote.html">予想する</a></div>
<div class="pc-fill-card"><h3>計量結果</h3><p>タイトルマッチの計量結果<br>過去の計量結果も見られます</p><a class="pc-fill-btn" href="keiryoitiran/">計量結果を見る</a></div>
<div class="pc-fill-card"><h3>歴代王者</h3><p>全島一・中量級・軽量級・ミニ軽量級<br>歴代チャンピオンの一覧</p><a class="pc-fill-btn" href="rekidai.html">歴代王者を見る</a></div>
<div class="pc-fill-card"><h3>戦歴検索</h3><p>牛の名前・元の名前で検索<br>通算成績と対戦の記録</p><a class="pc-fill-btn" href="search.html">戦歴を検索する</a></div>
</div>
<section class="pc-member-promo" aria-label="会員登録のご案内">
<div class="pc-member-promo-head">
<p class="pc-member-promo-kicker">MEMBERSHIP</p>
<h2>会員登録で、闘牛をもっと楽しもう</h2>
</div>
<div class="pc-member-plans">
<article class="pc-member-plan">
<h3>無料会員 <span class="pc-member-price">0円</span></h3>
<ul>
<li>勝敗予想に投票できる</li>
<li>予想的中率・結果通知</li>
</ul>
<a class="pc-member-btn pc-member-btn-free js-member-link" href="member.html" data-member-href="member.html" data-mypage-href="mypage.html">無料で登録する</a>
</article>
<article class="pc-member-plan pc-member-plan-paid">
<p class="pc-member-badge">最初の1ヶ月無料</p>
<h3>有料会員 <span class="pc-member-price">月額400円</span></h3>
<ul>
<li>AI予想の勝率％と根拠</li>
<li>ELO・詳細比較・相性データ</li>
<li>調子グラフ・大会シミュレーション</li>
</ul>
<a class="pc-member-btn" href="paid-plan.html">有料会員の内容を見る</a>
</article>
</div>
</section>
</div><div class="pc-home-side">
{champ_html}
{streak_html}
</div></div>
{schedule_html}
<h2 class="section-title">闘牛場</h2>
<div class="venues">
{''.join(venue_items)}
</div>
<h2 class="section-title">関連リンク</h2>
<div class="hm-external-links">
<a class="hm-external-link" href="https://www.instagram.com/togyunoshima" target="_blank" rel="noopener noreferrer">
<strong>Instagram</strong><small>@togyunoshima</small><span aria-hidden="true">↗</span></a>
<a class="hm-external-link" href="https://shimadouraku.com/" target="_blank" rel="noopener noreferrer">
<strong>徳之島闘牛動画サイト</strong><small>shimadouraku.com</small><span aria-hidden="true">↗</span></a>
</div>
{mockup_note}
{countdown_script}
"""
    (DIST / output_filename).write_text(
        page(page_title, body, active="index",
             body_class="top-page hm-page", menu=False,
             extra_scripts=["vote-totals.js"]), encoding="utf-8")


def _resolve_vote_name(bull_index, name):
    """予想ページの牛名表記から投稿IDを引く（対戦表と同じ照合）。"""
    bid = PROGRAM_ALIASES.get(_norm_name(name))
    if not bid and bull_index:
        bid, _method = _resolve(bull_index, name)
    if not bid and bull_index:
        # 「進撃 赤荒嵐」のように団体名等が前に付いた表記は、
        # 後ろだけが現在名と完全一致する場合に限って照合する
        tokens = name.split()
        for i in range(1, len(tokens)):
            entry = bull_index.get(_norm_name(" ".join(tokens[i:])))
            if entry:
                ids = [b for b, kind in entry.items() if kind == 4]
                if len(ids) == 1:
                    bid = ids[0]
                    break
    return bid


def _upcoming_vote_entries(bulls):
    """出場予定（締切前の予想対象大会）の牛ID -> match_key。
    戦歴ページの「次の大会を予想する」を出す牛の判定に使う。"""
    path = DATA_DIR / "upcoming.json"
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    now = _now_jst()
    bull_index = _bull_name_index(bulls)
    entries = {}
    for t in sorted(data.get("tournaments", []), key=lambda x: x["date"]):
        deadline = t.get("deadline") or f"{t['date']}T00:00:00+09:00"
        try:
            if now >= datetime.datetime.fromisoformat(deadline):
                continue
        except ValueError:
            continue
        for m in t.get("matches", []):
            for side in ("east", "west"):
                bid = _resolve_vote_name(bull_index, m.get(side, ""))
                if bid and bid not in entries:
                    entries[bid] = m["match_key"]
    return entries



def _vote_match_class(banzuke):
    """番付から階級を判定する（的中率の階級別集計用）。
    全島一・中量級・軽量級・ミニ軽量級のタイトルマッチ
    （争奪戦・決定戦）だけをその階級とし、それ以外（成人杯や
    通常の試合）は階級別集計に入れないため None を返す。
    全体・大会ごとの集計はこの値によらず全試合を数える。"""
    b = banzuke or ""
    if "争奪戦" not in b and "決定戦" not in b:
        return None
    for klass in ("ミニ軽量級", "軽量級", "中量級", "全島一"):
        if klass in b:
            return klass
    return None


def build_vote_meta(bulls, matches):
    """的中率表示用の試合メタデータを dist/assets/vote-meta.js に生成する。

    対象は data/upcoming.json（開催予定）と data/vote_archive.json
    （終わった大会）の全試合。match_key ごとに東・西の牛ID、番付、
    階級、勝者（east/west/draw/未確定はnull）を持つ。
    勝者は、upcoming/archive の各試合に "winner": "east"|"west"|"draw"
    が明示されていればそれを優先し、無ければ戦歴データ（matches）から
    日付＋牛ID（無ければ名前）の組で照合する。つまり結果が戦歴に
    入って再ビルドされれば、的中率へ自動で反映される。
    将来の大会も upcoming.json に追加して再ビルドすれば同じ仕組みで増える。"""
    data = json.loads((DATA_DIR / "upcoming.json").read_text(encoding="utf-8"))
    archive_path = DATA_DIR / "vote_archive.json"
    archive = (json.loads(archive_path.read_text(encoding="utf-8"))
               if archive_path.exists() else {"tournaments": []})
    bull_index = _bull_name_index(bulls)
    by_date = {}
    for m in matches:
        if m["date_key"]:
            by_date.setdefault(m["date_key"], []).append(m)
    # 戦歴ページの速報差し込み用に、大会ごとの場所も持たせる
    # （プログラムの meta「場 所：○○」から引く。無ければ空）。
    place_by_date = {}
    programs_path = SRC / "export" / "programs" / "programs.json"
    if programs_path.exists():
        try:
            for prog in json.loads(programs_path.read_text(encoding="utf-8")):
                for line in prog.get("meta", []):
                    if "所：" in line:
                        place_by_date[prog.get("date", "")] = \
                            line.split("所：", 1)[1].strip()
        except (ValueError, AttributeError):
            pass

    def winner_of(t, m, east_id, west_id):
        if m.get("cancelled") or cancelled_reason(m.get("match_key")):
            return "cancelled"
        explicit = m.get("winner")
        if explicit in ("east", "west", "draw"):
            return explicit
        y, mo, d = (int(x) for x in t["date"].split("-"))
        east, west = _norm_name(m["east"]), _norm_name(m["west"])
        for r in by_date.get((y, mo, d), []):
            ids_match = (east_id and west_id and r["a_id"] and r["b_id"]
                         and {str(east_id), str(west_id)}
                         == {str(r["a_id"]), str(r["b_id"])})
            names_match = ({_norm_name(r["a_name"]), _norm_name(r["b_name"])}
                           == {east, west})
            if not (ids_match or names_match):
                continue
            if r["winner"] == "引き分け":
                return "draw"
            east_is_a = (east_id and str(east_id) == str(r["a_id"])) or \
                east == _norm_name(r["a_name"])
            east_won = (r["winner"] == "A") == bool(east_is_a)
            return "east" if east_won else "west"
        return None

    entries = []
    tournaments = sorted(
        list(data.get("tournaments", []))
        + list(archive.get("tournaments", [])),
        key=lambda t: t["date"])
    for t in tournaments:
        y, mo, d = (int(x) for x in t["date"].split("-"))
        for m in t.get("matches", []):
            east_id = _resolve_vote_name(bull_index, m.get("east", ""))
            west_id = _resolve_vote_name(bull_index, m.get("west", ""))
            entries.append({
                "match_key": m["match_key"],
                "date": t["date"],
                "date_label": f"{mo}月{d}日",
                "tournament": t.get("title", ""),
                "banzuke": m.get("banzuke", ""),
                "klass": _vote_match_class(m.get("banzuke", "")),
                "east": m.get("east", ""),
                "west": m.get("west", ""),
                "east_id": str(east_id) if east_id else None,
                "west_id": str(west_id) if west_id else None,
                "place": place_by_date.get(
                    "%04d%02d%02d" % (y, mo, d), ""),
                "winner": winner_of(t, m, east_id, west_id),
            })
    out = DIST / "assets" / "vote-meta.js"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        "/* 的中率表示用の試合メタデータ（build.py が生成。手で編集しない） */\n"
        "window.TOGYU_VOTE_META = "
        + json.dumps({"matches": entries}, ensure_ascii=False) + ";\n",
        encoding="utf-8")
    return entries


def build_push_meta(entries):
    """通知送信（Edge Function send-push-reminders）用のメタデータを
    dist/assets/push-meta.json に生成する（ゆぴ指定 2026-12-30）。

    - matches: 結果速報・大会結果完成の文言（番付・牛名・結果ページURL）
    - tournaments: 投票受付開始の判定（締切が未来の大会）
    - articles: プログラム／計量結果／その他の記事の新規公開検知。
      posts_inventory の全行から分類する（結果記事は結果系通知で扱う
      ため除く）。既存分は Edge Function 側の初回記録で送信対象から
      外れるので、過去記事が一斉に飛ぶことはない。"""
    tournaments = []
    for fname in ("upcoming.json", "vote_archive.json"):
        path = DATA_DIR / fname
        if path.exists():
            tournaments += json.loads(
                path.read_text(encoding="utf-8")).get("tournaments", [])
    articles = []
    inv = SRC / "export" / "posts_inventory.csv"
    if inv.exists():
        with open(inv, encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                kind = row["カテゴリー"].split("/")[0].strip()
                if kind == "結果":
                    continue
                if kind == "プログラム":
                    notify_kind = "program"
                elif kind == "計量結果":
                    notify_kind = "weighin"
                else:
                    notify_kind = "article"
                url = row["URL"].strip()
                path = re.sub(r"^https?://[^/]+", "", url) or "/"
                articles.append({
                    "kind": notify_kind,
                    "title": row["タイトル"].strip(),
                    "url": path,
                    "published": row["公開日"].strip(),
                })
    out = DIST / "assets" / "push-meta.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({
        "matches": [{
            "match_key": e["match_key"],
            "date": e["date"],
            "date_label": e["date_label"],
            "banzuke": e["banzuke"],
            "east": e["east"],
            "west": e["west"],
            "result_url": "/" + e["date"].replace("-", "") + "result/",
            "cancelled": e.get("winner") == "cancelled",
        } for e in entries],
        "tournaments": [{
            "date": t["date"],
            "deadline": t.get("deadline") or "",
            "title": t.get("title", ""),
            "match_count": len(t.get("matches", [])),
        } for t in sorted(tournaments, key=lambda x: x["date"])],
        "articles": articles,
    }, ensure_ascii=False), encoding="utf-8")


def build_bull_pages(bulls, matches, programs=()):
    out = DIST / "bulls"
    out.mkdir(parents=True, exist_ok=True)
    vote_entries = _upcoming_vote_entries(bulls)
    # 今の地区・牛主（調教師）は、直近のプログラム記載から拾う
    # （ゆぴ指定 2027-01-01）。記載が無い牛は過去を振り返らず何も書かない。
    latest_info = {}
    for prog in sorted(programs, key=lambda p: p.get("date") or ""):
        for m in prog.get("matches", []):
            for side in ("east", "west"):
                cell = m.get(side) or {}
                bid = cell.get("bull_id")
                if not bid:
                    continue
                district = (cell.get("district") or "").strip()
                owner = (cell.get("owner") or "").strip()
                owner = re.sub(r"^[(（]\s*|\s*[)）]$", "", owner).strip()
                owner = re.sub(r"\s*[:：]\s*", "：", owner)
                if district or owner:
                    latest_info[bid] = (district, owner)
    for b in bulls:
        mine = []
        for m in matches:
            if m["a_id"] == b["id"]:
                mine.append((m, "A"))
            elif m["b_id"] == b["id"]:
                mine.append((m, "B"))
        mine.sort(key=lambda x: x[0]["date_key"] or (0, 0, 0), reverse=True)
        win = lose = draw = 0
        trs = []
        # No.は現行サイトと同じく古い試合から1,2,3…（表示は新しい順のまま）
        for idx, (m, side) in enumerate(mine):
            no = len(mine) - idx
            if m["winner"] == "引き分け":
                result = "引き分け"
                draw += 1
            elif (m["winner"] == "A") == (side == "A"):
                result = "勝ち"
                win += 1
            else:
                result = "負け"
                lose += 1
            opp = (bull_link(m["b_id"], m["b_name"]) if side == "A"
                   else bull_link(m["a_id"], m["a_name"]))
            date_html = esc(m["date"])
            if m["date_key"] and m["place"] in TOKUNOSHIMA_VENUES:
                date_html = f'<a href="{result_href(m["date_key"], depth=1)}">{esc(m["date"])}</a>'
            trs.append(
                f'<tr><td class="senreki-no">{no}</td>'
                f'<td>{opp}</td><td>{result_badge(result)}</td>'
                f'<td class="time">{esc(m["time"])}</td>'
                f'<td class="date">{date_html}</td><td>{esc(m["place"])}</td></tr>'
            )
        former_html = ""
        if b["former"]:
            chips = "".join(f'<span class="chip">{esc(g)}</span>' for g in former_groups(b["former"]))
            former_html = f'<div class="chips">{chips}</div>'
        total = len(mine)
        win_rate = f"{win / total * 100:.0f}%" if total else "—"
        winbar = (f'<div class="winbar"><div style="width:{win / total * 100:.1f}%"></div></div>'
                  if total else "")
        # 直近の連勝のみ表示（連敗中は書かない。mine は新しい順）
        streak_html = ""
        if mine:
            results = []
            for m, side in mine:
                if m["winner"] == "引き分け":
                    results.append("分")
                elif (m["winner"] == "A") == (side == "A"):
                    results.append("勝")
                else:
                    results.append("敗")
            streak = 0
            for r in results:
                if r == results[0] and r in ("勝", "敗"):
                    streak += 1
                else:
                    break
            if streak >= 2 and results[0] == "勝":
                streak_html = f' ・ {streak}連勝中'
        if total:
            table_html = f"""
<div class="table-wrap"><table class="senreki-table">
<thead><tr><th>No.</th><th>対戦相手</th><th>勝敗</th><th>対戦タイム</th><th>日付</th><th>場所</th></tr></thead>
<tbody>
{chr(10).join(trs)}
</tbody>
</table></div>"""
        else:
            table_html = '<div class="empty">まだ試合記録がありません（デビュー前、または記録未掲載）。</div>'
        # 「次の大会を予想する」は出場予定の牛だけ表示し、
        # 予想ページのその牛の対戦へ直接飛ぶ
        match_key = vote_entries.get(b["id"])
        vote_cta = (f'<a class="vote-cta" href="../vote.html?match={esc(match_key)}'
                    f'#vote-m-{esc(match_key)}">次の大会を予想する</a>'
                    if match_key else "")
        info_html = ""
        district, owner = latest_info.get(b["id"], ("", ""))
        info_parts = ([f"地区：{esc(district)}"] if district else []) + \
            ([esc(owner)] if owner else [])
        if info_parts:
            info_html = (f'<p class="bull-hero-info">'
                         f'{" ・ ".join(info_parts)}</p>')
        body = f"""
<section class="bull-hero">
<div class="hero-shade"></div>
<div class="bull-hero-in">
<p class="hero-kicker">戦 歴</p>
<h1 class="bull-hero-name">{esc(b['name'])}</h1>
<p class="bull-hero-rec"><b>{win}勝</b> {lose}敗 {draw}分{streak_html} ・ 勝率{win_rate}</p>
{info_html}
{former_html}
</div>
</section>
<div class="record">
  <div class="stat"><span class="num">{win}</span><span class="label">勝</span></div>
  <div class="stat"><span class="num">{lose}</span><span class="label">敗</span></div>
  <div class="stat"><span class="num">{total}</span><span class="label">試合数</span></div>
  <div class="stat"><span class="num">{win_rate}</span><span class="label">勝率</span></div>
</div>
{winbar}
<div class="bull-accuracy" data-bull-accuracy data-bull-id="{esc(b['id'])}" data-bull-name="{esc(b['name'])}" hidden></div>
<h2 class="section-title">戦歴</h2>
{table_html}
{vote_cta}
<p class="back-link"><a href="../search.html">← 戦歴検索に戻る</a></p>
"""
        (out / f"{b['id']}.html").write_text(
            page(b["name"] + " の戦歴", body, depth=1, active="search", breadcrumb=["戦歴検索", b["name"]],
                 body_class="bull-page",
                 extra_scripts=["vote-meta.js", "prediction-accuracy.js"]),
            encoding="utf-8")



def _basho_label(title):
    """場所表の列見出し用に大会名を短くする（現行サイトの表記に寄せる）。"""
    t = re.sub(r"\(結果\)$", "", title or "").strip()
    t = re.sub(r"^第\d+回\s*", "", t)
    t = t.replace("徳之島", "", 1)
    t = t.replace("全島一決定戦・", "全島一・")
    t = re.sub(r"\s*(徳之島町|天城町|伊仙町)大会$", "", t)
    t = re.sub(r"\s*闘牛大会$", "", t)
    t = re.sub(r"\s*大会$", "", t)
    return t.strip() or title


def basho_table_html(date_key, tournaments, programs_by_date, by_date, depth=1, current_kind="program"):
    """現行サイトと同じ「○年○月場所」表：同じ場所の大会のプログラム／結果リンク。
    場所のグルーピングは投稿カテゴリー（○年○月場所）を使う。"""
    y, mo, _d = date_key
    basho = f"{y}年{mo}月場所"
    dates = {}
    for t in tournaments:
        if t.get("basho") == basho and t["date_key"]:
            dates.setdefault(t["date_key"], {})[t["kind"]] = t
    if date_key not in dates:
        # カテゴリーに無い大会（再構成のみ等）は同じ月のプログラム／結果から拾う
        for dk in list(programs_by_date) + list(by_date):
            if dk[0] == y and dk[1] == mo:
                dates.setdefault(dk, {})
        dates.setdefault(date_key, {})
    if not dates:
        return ""
    cols = []
    for dk in sorted(dates):
        prog_t = dates[dk].get("プログラム")
        res_t = dates[dk].get("結果")
        title = (prog_t or res_t or {}).get("title") or jp_date(dk)
        label = _basho_label(title)
        # 開いているページ自身へのリンクは貼らない（ゆぴ指定 2026-12-11）
        if dk == date_key and current_kind == "program":
            head = f'<span class="basho-current">{esc(label)}</span>'
        elif dk in programs_by_date and programs_by_date[dk].get("matches"):
            head = f'<a href="{program_href(dk, depth=depth)}">{esc(label)}</a>'
        elif prog_t:
            head = f'<a href="{esc(prog_t["url"])}">{esc(label)}</a>'
        else:
            head = esc(label)
        if dk == date_key and current_kind == "result":
            result = '<span class="basho-current">結果</span>'
        elif dk in by_date:
            result = f'<a href="{result_href(dk, depth=depth)}">結果</a>'
        elif res_t:
            result = f'<a href="{esc(res_t["url"])}">結果</a>'
        else:
            # まだ結果が無い場合はリンクなしで「結果」の文字だけ
            result = '<span class="basho-noresult">結果</span>'
        cols.append((head, result))
    head_cells = "".join(f"<td>{h}</td>" for h, _ in cols)
    result_cells = "".join(f"<td>{r}</td>" for _, r in cols)
    # コンパクトに：場所名の列幅を確保して縦書き化を防ぎ、残りを等分する
    n = max(1, len(cols))
    name_w = 19
    col_w = (100 - name_w) / n
    colgroup = (f'<col style="width:{name_w}%">'
                + f'<col style="width:{col_w:.1f}%">' * n)
    return f"""
<div class="table-wrap basho-wrap"><table class="basho-table">
<colgroup>{colgroup}</colgroup>
<tbody>
<tr><td class="basho-name" rowspan="2">{y}年<br>{mo}月場所</td>{head_cells}</tr>
<tr>{result_cells}</tr>
</tbody>
</table></div>"""


def tournament_screen_vars(title, meta_lines, rows, notes_count=0,
                           extra_reserve=0):
    """1画面表示用：対戦表の行数と、表以外（ナビ・タイトル・日時等）の
    高さ見積もり(px)をCSS変数で渡す。見積もりは実際より少し大きめに取り、
    文字サイズの上限（--row-budget比例）が安全側になるようにする。
    場所表・戻るリンク・フッターは1画面の対象外（表の下に残す）。"""
    title_lines = max(1, -(-len(title or "") // 20))
    # 日時・場所・主催・入場料は1項目1行で綺麗に改行する（ゆぴ指定）
    meta_lines_est = sum(max(1, -(-len(x or "") // 30)) for x in meta_lines)
    # 項目（メニュータイル）は基本上に置く（ゆぴ指定）ので高さに含める
    # 実寸見積もり：上余白8＋項目タイル約40＋タイトル23/行＋公開日15
    # ＋日時等21/行＋表見出し26＋備考22/行＋余白16。
    # 以前は94px等の余分な加算で見積もりが過大になり、対戦表の文字が
    # 全部小さくなっていた（ゆぴ指摘 2026-12-12）ため実寸に合わせた
    # ヘッダー写真は対戦表ページでは細く（56px）して1画面表示を守る
    reserve = (8 + 56 + 40 + title_lines * 23 + 15 + meta_lines_est * 21
               + 26 + notes_count * 22 + 16 + extra_reserve)
    return (f'style="--match-rows:{max(rows, 1)};'
            f'--screen-reserve:{reserve}px"')


def time_line_html(time_text, east_win, west_win, col_vw, max_px=13.5,
                   wrap_units=5.5):
    """対戦タイムの行：○はタイムの隣（東勝ち=左、西勝ち=右）に置く。
    左右に同じ幅の○用スロットを常時確保するので、○の有無・左右で
    タイムは常に真ん中固定（ずれない）。"""
    if not time_text and not (east_win or west_win):
        return ""
    units = _text_units(time_text) if time_text else 5.0
    wrap = " wrap-ok" if units > wrap_units else ""
    # ○スロット2つ分（各1.15em）を幅予算に含める
    style = _vw_font_style(min(units, wrap_units) + 2.3, col_vw, max_px,
                           height_frac=0.17)
    left = '<span class="win-mark">○</span>' if east_win else ""
    right = '<span class="win-mark">○</span>' if west_win else ""
    text = esc(time_text) if time_text else "&nbsp;"
    return (f'<span class="time-line" style="{style}">'
            f'<span class="win-slot">{left}</span>'
            f'<span class="match-time{wrap}">{text}</span>'
            f'<span class="win-slot">{right}</span></span>')



def tournament_nav_html(date_key, program_dates, titles=None):
    """プログラム／結果ページ下部の前後移動ナビ。
    リンク先はあくまで対戦表（プログラム）ページ（ゆぴ指定 2026-12-12）。
    プログラムが無い大会（結果のみ）はナビの対象から外し、現在の大会日付を
    基準に直前・直後のプログラムページへリンクする。
    中央は対戦表・結果の一覧へのリンク。最初・最後では無い側の枠を出さない。
    対応する結果／プログラムへのリンクは場所表（basho_table_html）に
    既にあるため、ここでは重複させない。"""
    ordered = sorted(set(program_dates))
    titles = titles or {}

    def side(dk, label, cls):
        if dk is None:
            # 最初・最後の大会では空の枠自体を出さない
            return ""
        # リンク先はプログラムなので「(結果)」等の表記は付けない
        title = re.sub(r"\s*[(（]結果[)）]\s*$", "", titles.get(dk, ""))
        title_html = (f'<small>{esc(title)}</small>' if title else "")
        return (f'<a class="tournament-nav-side {cls}" '
                f'href="{program_href(dk, depth=1)}">'
                f'<span>{label}</span>'
                f'<strong>{esc(jp_date(dk))}</strong>{title_html}</a>')

    prev_dk = max((dk for dk in ordered if dk < date_key), default=None)
    next_dk = min((dk for dk in ordered if dk > date_key), default=None)
    return (
        '<nav class="tournament-nav" aria-label="前後の大会">'
        + side(prev_dk, "← 前の大会", "is-prev")
        + '<a class="tournament-nav-list" href="../programitiran/">'
          '対戦表・結果の一覧に戻る</a>'
        + side(next_dk, "次の大会 →", "is-next")
        + '</nav>')


def build_result_pages(matches, tournaments, programs_by_date):
    """結果個別ページを <YYYYMMDD>result/index.html に生成する（現行サイトと同じURL・構成）。
    プログラムデータがある大会はB案の対戦表形式（東方｜番付｜西方の3列、地区は牛名の上に小さく、
    番付の下に対戦タイム、その隣に勝ち○を付ける。
    無い大会は戦歴データから再構成した対戦表を出す。"""
    by_date = defaultdict(list)
    for m in matches:
        if m["date_key"]:
            by_date[m["date_key"]].append(m)
    info_by_date = {}
    for t in tournaments:
        if t["kind"] == "結果" and t["date_key"]:
            info_by_date[t["date_key"]] = t
    # 前後ナビはプログラムページがある大会だけを対象にする
    nav_dates = [dk for dk, prog in programs_by_date.items()
                 if prog.get("matches") and not prog.get("error")]
    nav_titles = {dk: programs_by_date[dk].get("title", "")
                  for dk in nav_dates}

    # リアタイ速報（ゆぴ指定 2026-12-29）：開催中はホームの枠から
    # 結果ページへ飛ぶため、結果が1試合も入っていない段階でも
    # 結果ページ自体は生成しておく（404にしない）。ただし by_date には
    # 入れないので、対戦表一覧・場所表の「結果」リンクは今まで通り
    # 結果が入ってから付く。開始時刻は upcoming／archive の締切から引く。
    now = _now_jst()
    start_by_date = {}
    extra_dates = []
    for fname in ("upcoming.json", "vote_archive.json"):
        path = DATA_DIR / fname
        if not path.exists():
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        for t in data.get("tournaments", []):
            deadline = _deadline_of(t)
            if deadline is None:
                continue
            try:
                dk = tuple(int(x) for x in t["date"].split("-"))
            except (ValueError, KeyError, AttributeError):
                continue
            start_by_date[dk] = deadline
            prog = programs_by_date.get(dk)
            if dk not in by_date and prog and prog.get("matches") \
                    and dk not in extra_dates:
                extra_dates.append(dk)

    page_dates = list(by_date.items()) + [(dk, []) for dk in extra_dates]
    for date_key, rows in page_dates:
        prog = programs_by_date.get(date_key)
        info = info_by_date.get(date_key)
        title = (info["title"] if info else
                 (prog["title"] + "(結果)" if prog else f"{jp_date(date_key)} の試合結果"))
        published = info["published"] if info else ""
        pub_html = (f'<p class="published">◷ {esc(published.replace("-", "."))}</p>'
                    if published else "")

        if prog and prog.get("matches"):
            meta_html = "\n".join(f'<p class="program-meta">{esc(line)}</p>'
                                  for line in prog["meta"])
            # 結果の照合：投稿IDの組、次に名前の組
            by_ids, by_names = {}, {}
            for m in rows:
                if m["a_id"] and m["b_id"]:
                    by_ids[frozenset((m["a_id"], m["b_id"]))] = m
                by_names[frozenset((_norm_name(m["a_name"]), _norm_name(m["b_name"])))] = m
            trs = []
            entered = 0
            for pm_no, pm in enumerate(prog["matches"], start=1):
                east, west = pm["east"], pm["west"]
                m = None
                if east["bull_id"] and west["bull_id"]:
                    m = by_ids.get(frozenset((east["bull_id"], west["bull_id"])))
                if m is None:
                    m = by_names.get(frozenset((_norm_name(east["name"]),
                                                _norm_name(west["name"]))))
                if m is None:
                    # 片側だけ照合できている場合（前付け等で名前が崩れたセル対策）：
                    # その牛のその日の試合が1件だけならそれを使う
                    known = east["bull_id"] or west["bull_id"]
                    if known and not (east["bull_id"] and west["bull_id"]):
                        cands = [r for r in rows if known in (r["a_id"], r["b_id"])]
                        if len(cands) == 1:
                            m = cands[0]
                east_win = west_win = False
                time_text = ""
                if cancelled_reason(date_key=date_key, no=pm_no):
                    # 取り消し：タイム欄に「取り消し」、勝ち○なし。
                    # 戦歴データに同組の行があっても結果として数えない
                    time_text = "取り消し"
                    entered += 1
                    m = None
                if m:
                    entered += 1
                    east_is_a = (east["bull_id"] and east["bull_id"] == m["a_id"]) or \
                        _norm_name(east["name"]) == _norm_name(m["a_name"])
                    if m["winner"] in ("A", "B"):
                        east_win = (m["winner"] == "A") == bool(east_is_a)
                        west_win = not east_win
                    time_text = m["time"] or ""
                time_html = time_line_html(
                    time_text, east_win, west_win, COL_VW_BANZUKE_RESULT)
                trs.append(
                    f'<tr data-live-no="{pm_no}">{side_td(east, col_vw=COL_VW_RESULT_SIDE, side="east")}'
                    f'<td class="banzuke">{banzuke_html(pm["banzuke"], COL_VW_BANZUKE_RESULT, has_time=bool(time_html))}{time_html}</td>'
                    f'{side_td(west, col_vw=COL_VW_RESULT_SIDE, side="west")}</tr>')
            # 画面予算はプログラムページと同一条件で計算する（ベースは
            # プログラムの形。結果との違いは対戦タイム＋○だけにするため、
            # タイトル末尾の「(結果)」で文字サイズがズレないようにする）
            # 速報中表示：開始〜開始+2時間で、結果がまだ全部入っていない間だけ。
            # 全部入った／時間窓を過ぎたビルドでは出さない（通常表示に戻る）。
            start_at = start_by_date.get(date_key)
            badge_end = (NEXT_FIGHT_HOLD_UNTIL.get(tuple(date_key))
                         or (start_at + datetime.timedelta(hours=2)
                             if start_at else None))
            # バッジ＋自動更新は速報モードOFF（開催中表示）でも残す。
            # 文言だけ LIVE_REPORT_MODE で「速報中」／「開催中」を切り替える。
            show_badge = bool(start_at
                              and entered < len(prog["matches"])
                              and now < badge_end)
            screen_vars = tournament_screen_vars(
                prog["title"], prog["meta"], len(trs), len(prog["notes"]),
                extra_reserve=72 if show_badge else 0)
            table_html = f"""
<div class="table-wrap tournament-table-wrap" {screen_vars}><table class="program-table result-program-table">
<thead><tr><th class="th-east">東方</th><th class="th-banzuke">番付</th><th class="th-west">西方</th></tr></thead>
<tbody>
{chr(10).join(trs)}
</tbody>
{notes_row(prog["notes"], 3)}
</table></div>"""
        else:
            show_badge = False
            start_at = badge_end = None
            places = sorted({m["place"] for m in rows if m["place"]})
            meta_lines = [f"日 時：{era_date(date_key)}"]
            if places:
                meta_lines.append("場 所：" + "／".join(places))
            meta_html = "\n".join(f'<p class="program-meta">{esc(line)}</p>'
                                  for line in meta_lines)
            by_place = defaultdict(list)
            for m in rows:
                by_place[m["place"]].append(m)
            sections = []
            for place, ms in sorted(by_place.items(), key=lambda kv: -len(kv[1])):
                trs = []
                for m in ms:
                    draw = "（引き分け）" if m["winner"] == "引き分け" else ""
                    # 牛名・タイムのサイズ係数はプログラム／結果（対戦表形式）
                    # と同じにする（ベースはプログラムの形）
                    a_style = _vw_font_style(
                        _text_units(m["a_name"]), COL_VW_FALLBACK_SIDE, 21.5,
                        height_frac=0.345)
                    b_style = _vw_font_style(
                        _text_units(m["b_name"]), COL_VW_FALLBACK_SIDE, 21.5,
                        height_frac=0.345)
                    time_text = f'{m["time"]}{draw}'
                    time_html = time_line_html(
                        time_text, m["winner"] == "A", m["winner"] == "B",
                        COL_VW_FALLBACK_TIME, max_px=13.5, wrap_units=8)
                    trs.append(
                        f'<tr><td class="side-cell">'
                        f'<span class="bull-name" style="{a_style}">{esc(m["a_name"])}</span></td>'
                        f'<td class="banzuke">{time_html}</td>'
                        f'<td class="side-cell">'
                        f'<span class="bull-name" style="{b_style}">{esc(m["b_name"])}</span></td></tr>')
                heading = f"<h2>{esc(place)}</h2>" if len(by_place) > 1 and place else ""
                screen_vars = tournament_screen_vars(
                    title, meta_lines, len(trs))
                sections.append(f"""
{heading}
<div class="table-wrap tournament-table-wrap" {screen_vars}><table class="program-table result-fallback-table">
<thead><tr><th class="th-east">東方</th><th class="th-banzuke">対戦タイム</th><th class="th-west">西方</th></tr></thead>
<tbody>
{chr(10).join(trs)}
</tbody>
</table></div>""")
            table_html = "".join(sections)

        basho_html = basho_table_html(date_key, tournaments, programs_by_date, by_date, current_kind="result")
        nav_html = tournament_nav_html(date_key, nav_dates, nav_titles)
        # 速報中バッジ：開始前は隠しておき、開始〜開始+2時間だけJSで出す。
        # ページを開いたまま開始・終了を跨いでも切り替わる。自動更新で
        # 結果が全部入れば、次のビルドでバッジ自体が消える。
        # 速報中は管理ページと同じ形で「30秒ごとに自動更新します。
        # 今すぐ更新（○:○○:○○ 更新）」を出し、30秒ごとに新しい結果が
        # （ゆぴ指定 2026-12-30 14:25。手動更新ボタンもあるため30秒でよい）
        # 入っていないか確認して、入っていれば再読み込みする
        # （ゆぴ指定 2026-12-30）。
        badge_html = ""
        if show_badge:
            live_at_build = start_at <= now < badge_end
            badge_html = f"""
<p data-live-result-badge data-live-start="{esc(start_at.isoformat())}" data-live-end="{esc(badge_end.isoformat())}" style="margin:2px 0 4px;text-align:center;color:#ff5a4d;font-weight:900;letter-spacing:.2em"{'' if live_at_build else ' hidden'}>{'速報中' if LIVE_REPORT_MODE else '開催中'}</p>
<p class="ai-note" data-live-refresh style="margin:4px 0 8px"{'' if live_at_build else ' hidden'}>30秒ごとに自動更新します。
<button type="button" data-live-reload>今すぐ更新</button>
<span data-live-updated></span></p>
<script>
(function () {{
  var el = document.querySelector("[data-live-result-badge]");
  var refreshEl = document.querySelector("[data-live-refresh]");
  if (!el) return;
  var start = Date.parse(el.getAttribute("data-live-start") || "");
  var end = Date.parse(el.getAttribute("data-live-end") || "");
  var updatedEl = document.querySelector("[data-live-updated]");
  var reloadBtn = document.querySelector("[data-live-reload]");
  var completed = false;
  function inWindow() {{
    var nowMs = Date.now();
    return !completed && nowMs >= start && nowMs < end;
  }}
  function markCompletedIfAll(count) {{
    var total = document.querySelectorAll("tr[data-live-no]").length;
    if (total && count >= total) {{
      completed = true;
      el.hidden = true;
      if (refreshEl) refreshEl.hidden = true;
    }}
  }}
  // 完了判定は速報データの件数ではなく、表で入力済みの試合数で見る。
  // 取り消し試合（表に「取り消し」）も入力済みとして数える。
  // 静的HTMLに全試合入っている場合も、開いた時点で速報表示を消す
  // （ゆぴ指定 2027-01-01「終わったら消すようにしてね」）。
  function filledCount() {{
    var filled = 0;
    document.querySelectorAll(
      ".result-program-table tr[data-live-no] .match-time")
      .forEach(function (mt) {{ if (mt.textContent.trim()) filled++; }});
    return filled;
  }}
  function tick() {{
    markCompletedIfAll(filledCount());
    var show = inWindow();
    el.hidden = !show;
    if (refreshEl) refreshEl.hidden = !show;
  }}
  function stamp() {{
    if (!updatedEl) return;
    var t = new Date();
    updatedEl.textContent = "（" + t.getHours() + ":" +
      ("0" + t.getMinutes()).slice(-2) + ":" +
      ("0" + t.getSeconds()).slice(-2) + " 更新）";
  }}
  function tableHtml(doc) {{
    var table = doc.querySelector(".result-program-table");
    return table ? table.outerHTML : "";
  }}
  var currentTable = tableHtml(document);
  var checking = false;
  // Pages公開待ちを避けるため、repoに保存された最新の結果表を直接読む。
  var rawPath = location.pathname;
  if (!/\.html$/.test(rawPath)) rawPath = rawPath.replace(/\/?$/, "/index.html");
  var rawUrl = "https://raw.githubusercontent.com/togyunoshima/togyu.net/main/dist" + rawPath;
  function applyHtml(html) {{
    if (!html) return;
    var doc = new DOMParser().parseFromString(html, "text/html");
    var next = tableHtml(doc);
    if (next && next !== currentTable) {{
      var table = document.querySelector(".result-program-table");
      if (table) table.outerHTML = next;
      currentTable = next;
    }}
    var filled = 0;
    document.querySelectorAll(".result-program-table .match-time")
      .forEach(function (mt) {{ if (mt.textContent.trim()) filled++; }});
    markCompletedIfAll(filled);
    stamp();
  }}
  function fmtTime(t) {{
    t = String(t || "").trim();
    var m = t.match(/^(\d+)[:：](\d{{1,2}})$/);
    if (m) return m[1] + "分" + ("0" + m[2]).slice(-2) + "秒";
    return t;
  }}
  function applyLive(rows) {{
    var changed = false;
    rows.forEach(function (r) {{
      var cancelledRow = String(r.time_text || "").trim() === "取り消し";
      var no = parseInt(String(r.match_key || "").slice(-2), 10);
      var tr = document.querySelector('tr[data-live-no="' + no + '"]');
      if (!tr) return;
      var cell = tr.querySelector(".banzuke");
      if (!cell) return;
      var left = (!cancelledRow && r.winner === "east")
        ? '<span class="win-mark">○</span>' : "";
      var right = (!cancelledRow && r.winner === "west")
        ? '<span class="win-mark">○</span>' : "";
      var html = '<span class="time-line" style="font-size:min(calc(13.5px*var(--time-scale,1)),calc(3.2*var(--prog-vw,1vw)*var(--time-scale,1)),calc(var(--row-budget,999px)*0.17*var(--time-scale,1)))">' +
        '<span class="win-slot">' + left + '</span>' +
        '<span class="match-time"></span>' +
        '<span class="win-slot">' + right + '</span></span>';
      var cur = cell.querySelector(".time-line");
      if (!cur) {{
        cell.insertAdjacentHTML("beforeend", html);
        cur = cell.querySelector(".time-line");
      }} else if (cur.outerHTML.replace(/<span class="match-time">[^<]*<\/span>/, '<span class="match-time"></span>') !== html) {{
        cur.outerHTML = html;
        cur = cell.querySelector(".time-line");
      }}
      var mt = cur.querySelector(".match-time");
      var text = fmtTime(r.time_text);
      if (mt.textContent !== text) {{ mt.textContent = text; changed = true; }}
    }});
    markCompletedIfAll(filledCount());
    stamp();
    return changed;
  }}
  var dateMatch = location.pathname.match(/(\d{{8}})result/);
  function checkLive() {{
    if (!dateMatch || !window.TOGYU_SUPABASE_URL) return Promise.resolve(false);
    var url = window.TOGYU_SUPABASE_URL + "/rest/v1/live_results" +
      "?select=match_key,winner,time_text&match_key=like." + dateMatch[1] + "-*";
    return fetch(url, {{ cache: "no-store", headers: {{
        apikey: window.TOGYU_SUPABASE_PUBLISHABLE_KEY,
        Authorization: "Bearer " + window.TOGYU_SUPABASE_PUBLISHABLE_KEY
      }} }})
      .then(function (res) {{ return res.ok ? res.json() : []; }})
      .then(function (rows) {{
        if (rows && rows.length) {{ applyLive(rows); return true; }}
        return false;
      }})
      .catch(function () {{ return false; }});
  }}
  function check() {{
    if (!inWindow() || checking) return;
    checking = true;
    // 保存側を短くするため、まずSupabaseの速報結果を直接読む。
    // まだ無い／読めない時だけ、従来のrepo最新表にフォールバックする。
    checkLive().then(function (done) {{
      if (done) {{ checking = false; return; }}
      fetch(rawUrl + "?_live=" + Date.now(), {{ cache: "no-store" }})
      .then(function (res) {{ return res.ok ? res.text() : ""; }})
      .then(function (html) {{
        if (html) {{ checking = false; applyHtml(html); return; }}
        return fetch(location.pathname + "?_live=" + Date.now(),
                     {{ cache: "no-store" }})
          .then(function (res) {{ return res.ok ? res.text() : ""; }})
          .then(function (html2) {{ checking = false; applyHtml(html2); }});
      }})
      .catch(function () {{ checking = false; }});
    }});
  }}
  if (reloadBtn) reloadBtn.addEventListener("click", function () {{
    if (inWindow()) check();
  }});
  tick();
  stamp();
  setInterval(tick, 1000);
  setInterval(check, 30000);
  setTimeout(check, 800);
}})();
</script>"""
        body = f"""
<h1>{esc(title)}</h1>
{badge_html}
{pub_html}
{meta_html}
{table_html}
{basho_html}
{nav_html}
"""
        out = DIST / f"{slug(date_key)}result"
        out.mkdir(parents=True, exist_ok=True)
        (out / "index.html").write_text(
            page(title, body, depth=1, active="tournaments",
                 breadcrumb=tournament_breadcrumb(date_key, title),
                 body_class="tournament-page"), encoding="utf-8")
    return by_date


def read_template(name):
    return (ROOT / "templates" / name).read_text(encoding="utf-8")


def build_search():
    body = read_template("search_body.html")
    bulls_json = DATA_DIR / "bulls.json"
    if bulls_json.exists():
        digest = hashlib.sha256(bulls_json.read_bytes()).hexdigest()[:10]
        body = body.replace("fetch('data/bulls.json')",
                            f"fetch('data/bulls.json?v={digest}')")
    (DIST / "search.html").write_text(page("戦歴検索", body, active="search", breadcrumb=["戦歴検索"]), encoding="utf-8")


def build_tournaments(tournaments, by_date, program_dates):
    """対戦表一覧。現行サイト https://togyu.net/programitiran/ と同じ形：
    日付／大会名(プログラム)／結果 の表を、場所（○年○月場所／正月場所）
    ごとに区切って並べる。結果がまだ無い大会は「結果」の文字だけ（リンクなし）。
    URLも現行と同じ /programitiran/。旧 tournaments.html は転送ページにする。"""
    programs = [t for t in tournaments if t["kind"] == "プログラム" and t["date_key"]]
    # 開催予定（プログラム未公開）はリンクなし文字だけの行で出す。
    # 同じ日付のプログラムが公開されたら予定行は出さない。
    program_date_keys = {t["date_key"] for t in programs}
    for s in SCHEDULED_TOURNAMENTS:
        if s["date_key"] in program_date_keys:
            continue
        y, mo, _d = s["date_key"]
        programs.append({
            "title": s["title"], "url": "", "kind": "プログラム",
            "date_key": s["date_key"], "published": "",
            "basho": f"{y}年{mo}月場所",
            "scheduled": True,
        })
    result_posts = {t["date_key"]: t for t in tournaments
                    if t["kind"] == "結果" and t["date_key"]}
    groups = {}
    for t in programs:
        groups.setdefault(t["basho"] or f"{t['date_key'][0]}年{t['date_key'][1]}月場所",
                          []).append(t)
    ordered = sorted(groups.items(),
                     key=lambda kv: max(t["date_key"] for t in kv[1]),
                     reverse=True)
    # 計量結果がある場所は、場所見出しの隣にその場所の計量結果ページへの
    # リンクを出す（ゆぴ案 2026-12-25）。新しい入口（タイル）は増やさない。
    weighin_slugs = {w["basho"]: w["slug"] for w in weighin_bashos()}
    rows = []
    for basho, items in ordered:
        label = basho.replace("1月場所", "正月場所")
        weighin_link = ""
        if label in weighin_slugs:
            weighin_link = (
                f'<a class="basho-weighin-link" '
                f'href="../{weighin_slugs[label]}/">計量結果</a>')
        rows.append(
            f'<tr class="basho-sep"><td colspan="3">'
            f'<span class="basho-sep-label">{esc(label)}</span>'
            f'{weighin_link}</td></tr>')
        for t in sorted(items, key=lambda x: x["date_key"], reverse=True):
            dk = t["date_key"]
            if t.get("scheduled"):
                # 開催予定はリンクなしで大会名だけ（場所・主催等は出さない）
                title_html = esc(t["title"])
            elif dk in program_dates:
                title_html = f'<a href="../{program_href(dk)}">{esc(t["title"])}</a>'
            else:
                title_html = f'<a href="{esc(t["url"])}">{esc(t["title"])}</a>'
            if dk in by_date:
                result_html = f'<a href="../{result_href(dk)}">結果</a>'
            elif dk in result_posts:
                result_html = f'<a href="{esc(result_posts[dk]["url"])}">結果</a>'
            else:
                # まだ結果が無い場合はリンクなしで「結果」の文字だけ
                result_html = '<span class="basho-noresult">結果</span>'
            # 大会名は現行サイトと同じく、ほとんど1行・長いものだけ
            # 空白位置で2行になるよう、題名の長さで文字サイズを決める
            coeff = 63.0 / (_text_units(t["title"]) * 1.04)
            title_style = (f"font-size:max(8.5px,min(12.5px,{coeff:.3f}vw))")
            rows.append(
                f'<tr data-year="{dk[0]}" data-date="{dk[0] * 10000 + dk[1] * 100 + dk[2]}">'
                f'<td class="prog-date">{esc(jp_date(dk))}</td>'
                f'<td class="prog-title" style="{title_style}">{title_html}</td>'
                f'<td class="prog-result">{result_html}</td></tr>')
    # 年ごとのカテゴリ（ゆぴ指定 2026-12-12）：年タブで絞り込める。
    # 場所グループの表示はそのまま（該当大会が無い場所の区切り行は隠す）。
    year_counts = {}
    for t in programs:
        year_counts[t["date_key"][0]] = year_counts.get(t["date_key"][0], 0) + 1
    year_tabs = [
        '<button type="button" class="year-tab active" data-year-filter="" '
        f'aria-pressed="true">すべて（{len(programs)}）</button>']
    for year in sorted(year_counts, reverse=True):
        year_tabs.append(
            f'<button type="button" class="year-tab" data-year-filter="{year}" '
            f'aria-pressed="false">{year}年（{year_counts[year]}）</button>')
    body = f"""
<h1>対戦表</h1>
<p class="year-filter-label">年で見る</p>
<nav class="year-filter" aria-label="年で絞り込む">
{chr(10).join(year_tabs)}
</nav>
<div class="sort-filter" role="group" aria-label="並び順">
<span class="sort-filter-label">並び順</span>
<button type="button" class="year-tab sort-tab active" data-sort-order="desc" aria-pressed="true">降順（新しい順）</button>
<button type="button" class="year-tab sort-tab" data-sort-order="asc" aria-pressed="false">昇順（古い順）</button>
</div>
<div class="table-wrap"><table class="program-list-table" id="program-list">
<thead><tr><th class="prog-date">日付</th><th>大会名(プログラム)</th><th class="prog-result">結果</th></tr></thead>
<tbody>
{chr(10).join(rows)}
</tbody>
</table></div>
<script>
(function () {{
  var tabs = document.querySelectorAll("[data-year-filter]");
  tabs.forEach(function (tab) {{
    tab.addEventListener("click", function () {{
      var year = tab.getAttribute("data-year-filter");
      tabs.forEach(function (t) {{
        var on = t === tab;
        t.classList.toggle("active", on);
        t.setAttribute("aria-pressed", on ? "true" : "false");
      }});
      var rows = document.querySelectorAll("#program-list tbody tr");
      var sep = null, sepHasVisible = false;
      function flushSep() {{
        if (sep) sep.style.display = sepHasVisible ? "" : "none";
      }}
      rows.forEach(function (row) {{
        if (row.classList.contains("basho-sep")) {{
          flushSep();
          sep = row; sepHasVisible = false;
          return;
        }}
        var show = !year || row.getAttribute("data-year") === year;
        row.style.display = show ? "" : "none";
        if (show) sepHasVisible = true;
      }});
      flushSep();
    }});
  }});
  // 昇順／降順の切替（ゆぴ指定 2026-12-12）：場所グループごと並び替える
  var tbody = document.querySelector("#program-list tbody");
  var sortTabs = document.querySelectorAll("[data-sort-order]");
  sortTabs.forEach(function (tab) {{
    tab.addEventListener("click", function () {{
      var asc = tab.getAttribute("data-sort-order") === "asc";
      sortTabs.forEach(function (t) {{
        var on = t === tab;
        t.classList.toggle("active", on);
        t.setAttribute("aria-pressed", on ? "true" : "false");
      }});
      var groups = [], cur = null;
      Array.prototype.forEach.call(tbody.rows, function (row) {{
        if (row.classList.contains("basho-sep")) {{
          cur = {{ sep: row, items: [] }};
          groups.push(cur);
        }} else if (cur) {{
          cur.items.push(row);
        }}
      }});
      function keyOf(g) {{
        var ds = g.items.map(function (r) {{
          return parseInt(r.getAttribute("data-date"), 10) || 0;
        }});
        return asc ? Math.min.apply(null, ds) : Math.max.apply(null, ds);
      }}
      groups.sort(function (a, b) {{
        return asc ? keyOf(a) - keyOf(b) : keyOf(b) - keyOf(a);
      }});
      groups.forEach(function (g) {{
        g.items.sort(function (a, b) {{
          var da = parseInt(a.getAttribute("data-date"), 10) || 0;
          var db = parseInt(b.getAttribute("data-date"), 10) || 0;
          return asc ? da - db : db - da;
        }});
        tbody.appendChild(g.sep);
        g.items.forEach(function (r) {{ tbody.appendChild(r); }});
      }});
    }});
  }});
}})();
</script>
"""
    out = DIST / "programitiran"
    out.mkdir(parents=True, exist_ok=True)
    (out / "index.html").write_text(
        page("対戦表", body, depth=1, active="tournaments", breadcrumb=["対戦表"]),
        encoding="utf-8")
    # 旧URL tournaments.html は /programitiran/ へ転送
    (DIST / "tournaments.html").write_text(
        '<!DOCTYPE html>\n<html lang="ja"><head><meta charset="utf-8">'
        '<meta http-equiv="refresh" content="0; url=programitiran/">'
        '<link rel="canonical" href="programitiran/">'
        '<link rel="icon" type="image/png" sizes="512x512" href="image.png">'
        '<link rel="icon" type="image/svg+xml" href="favicon.svg">'
        '<link rel="apple-touch-icon" href="image.png">'
        '<title>対戦表 | 徳之島闘牛サイト</title></head>'
        '<body><p><a href="programitiran/">対戦表</a>へ移動しました。</p>'
        '</body></html>\n', encoding="utf-8")


def build_vote_matches(matches=(), bulls=(), programs_by_date=None):
    """data/upcoming.json（投票対象の大会・対戦）から投票カードHTMLを生成する。
    大会が変わったら upcoming.json を差し替えて再ビルドする。
    過去の予想結果も入れられるよう、終わった大会は data/vote_archive.json
    （upcoming.json と同じ形式）に移すと「過去の予想結果」として
    日付ボタンに残り、締切後の投票数・支持率と実際の勝者が表示される。
    upcoming.json 内でも締切を過ぎた大会は自動で過去分として扱う。"""
    data = json.loads((DATA_DIR / "upcoming.json").read_text(encoding="utf-8"))
    archive_path = DATA_DIR / "vote_archive.json"
    archive = (json.loads(archive_path.read_text(encoding="utf-8"))
               if archive_path.exists() else {"tournaments": []})
    now = _now_jst()

    def deadline_of(t):
        return t.get("deadline") or f"{t['date']}T00:00:00+09:00"

    def is_past(t):
        try:
            return now >= datetime.datetime.fromisoformat(deadline_of(t))
        except ValueError:
            return False

    all_t = list(data["tournaments"]) + list(archive.get("tournaments", []))
    upcoming = sorted((t for t in all_t if not is_past(t)),
                      key=lambda t: t["date"])
    past = sorted((t for t in all_t if is_past(t)),
                  key=lambda t: t["date"], reverse=True)
    ordered = [(t, False) for t in upcoming] + [(t, True) for t in past]

    # 実際の勝者（過去分の結果表示用）：その日の試合と名前で照合する
    by_date = {}
    for m in matches:
        if m["date_key"]:
            by_date.setdefault(m["date_key"], []).append(m)

    def actual_winner(t, m):
        y, mo, d = (int(x) for x in t["date"].split("-"))
        east, west = _norm_name(m["east"]), _norm_name(m["west"])
        for r in by_date.get((y, mo, d), []):
            a, b = _norm_name(r["a_name"]), _norm_name(r["b_name"])
            if {a, b} != {east, west}:
                continue
            if r["winner"] == "引き分け":
                return ("引き分け", "draw")
            winner_name = r["a_name"] if r["winner"] == "A" else r["b_name"]
            side = "east" if _norm_name(winner_name) == east else "west"
            return (f"{winner_name} の勝ち", side)
        return None

    # 各牛の戦歴ページへのリンク用（名前照合は対戦表と同じ仕組み）
    bull_index = _bull_name_index(bulls) if bulls else {}

    def record_link(name, debut_label=""):
        bid = _resolve_vote_name(bull_index, name)
        if bid:
            return (f'<a class="vote-record-link" href="bulls/{esc(bid)}.html">'
                    f'戦歴を見る ›</a>')
        # デビュー戦は元データ（プログラム等）に記載がある牛だけ文字で出す。
        # 記載が無ければ何も書かない（戦歴ページが無いだけでは付けない。
        # ゆぴ指定 2026-12-12）。空欄でも左右の位置がずれないよう枠は残す
        return ('<span class="vote-record-link vote-record-none">'
                f'{esc(debut_label)}</span>')

    def debut_label_of(t, match_idx, m, side):
        # upcoming.json 側に明示があればそれを優先（将来の入力用）
        label = m.get(f"{side}_debut_label") or (
            "デビュー戦" if m.get(f"{side}_debut") else "")
        if label:
            return label
        # プログラム元データの同じ大会・同じ試合・同じ側のセルを見る。
        # 牛名が一致する場合だけ採用し、順番のずれで誤表示しない
        prog = (programs_by_date or {}).get(
            tuple(int(x) for x in t["date"].split("-")))
        if not prog or match_idx >= len(prog.get("matches", [])):
            return ""
        cell = prog["matches"][match_idx].get(side) or {}
        label = cell.get("debut_label") or ""
        if not label:
            return ""
        vote_name = _norm_name(m.get(side) or "")
        head = _norm_name(cell.get("head") or "")
        return label if vote_name and vote_name in head else ""

    def title_label_of(t, match_idx, m, side):
        # チャンピオン／チャレンジャーは共通判定（program_title_label）
        dk = tuple(int(x) for x in t["date"].split("-"))
        return program_title_label(programs_by_date, dk, match_idx, m, side)

    sections = []
    date_buttons = []
    for idx, (t, past_flag) in enumerate(ordered):
        y, mo, d = (int(x) for x in t["date"].split("-"))
        label = f"{y}年{mo}月{d}日 {esc(t['title'])}"
        # 大会選択はドロップ式ではなく日付の横並びボタン（ゆぴ指定 2026-12-20）。
        # 大会が増えたら横スクロールで対応する。過去分は「結果」表示で区別する
        weekday = "月火水木金土日"[datetime.date(y, mo, d).weekday()]
        sub = "結果" if past_flag else f"{weekday}曜"
        date_buttons.append(
            f'<button type="button" class="vote-date-btn'
            f'{" is-active" if idx == 0 else ""}'
            f'{" is-past" if past_flag else ""}"'
            f' data-target="vote-t-{idx}"'
            f' aria-pressed="{"true" if idx == 0 else "false"}"'
            f' aria-label="{label}" title="{label}">'
            f'<span class="vote-date-main">{mo}/{d}</span>'
            f'<span class="vote-date-sub">{sub}</span></button>')
        deadline = deadline_of(t)
        dl_date, _, dl_time = deadline.partition("T")
        dl_y, dl_mo, dl_d = (int(x) for x in dl_date.split("-"))
        dl_hh, dl_mm = (int(x) for x in dl_time[:5].split(":"))
        cards = []
        for match_idx, m in enumerate(t["matches"]):
            banzuke = esc(m["banzuke"]) if m.get("banzuke") else ""
            result_html = ""
            winner_side = m.get("winner") or ""
            if m.get("cancelled") or cancelled_reason(m.get("match_key")):
                winner_side = "cancelled"
            if past_flag:
                aw = actual_winner(t, m)
                winner = aw[0] if aw else None
                if aw and not winner_side:
                    winner_side = aw[1]
                if winner_side == "cancelled":
                    reason = cancelled_reason(m.get("match_key"))
                    result_html = (f'<p class="vote-result">結果：取り消し'
                                   + (f'（{esc(reason)}）' if reason else '')
                                   + f'　<a href="{y:04d}{mo:02d}{d:02d}result/">'
                                   f'結果ページ</a></p>')
                    winner = None
                if winner:
                    result_html = (f'<p class="vote-result">結果：{esc(winner)}'
                                   f'　<a href="{y:04d}{mo:02d}{d:02d}result/">'
                                   f'結果ページ</a></p>')
            # 予想的中バッジ（ゆぴ希望 2027-01-01）。本人の投票と
            # 結果が一致した時だけ vote-totals.js が表示する。
            # 外れは小さく、未投票・引き分け・取り消しでは出さない。
            hit_html = (
                f'<p class="vote-hit-badge" data-hit-badge '
                f'data-match-key="{esc(m["match_key"])}" '
                f'data-winner="{esc(winner_side)}" '
                f'data-east-name="{esc(m["east"])}" '
                f'data-west-name="{esc(m["west"])}" hidden></p>')
            east_title = title_label_of(t, match_idx, m, 'east')
            west_title = title_label_of(t, match_idx, m, 'west')
            east_title_html = (
                f'<span class="vote-title-label {title_label_class(east_title)}">'
                f'{esc(east_title)}</span>' if east_title else "")
            west_title_html = (
                f'<span class="vote-title-label {title_label_class(west_title)}">'
                f'{esc(west_title)}</span>' if west_title else "")
            cards.append(f"""
<div class="vote-match" id="vote-m-{esc(m['match_key'])}" data-match-key="{esc(m['match_key'])}" data-deadline="{esc(deadline)}">
  <div class="vote-banzuke">{banzuke}</div>
  <div class="vote-sides">
    <button type="button" class="vote-btn" data-choice="east">
      <span class="vote-side vote-east">東</span>
      {east_title_html}
      <span class="vote-name">{esc(m['east'])}</span>
      <span class="vote-voted" aria-hidden="true"></span>
      <span class="vote-count" data-count="east"></span>
    </button>
    <span class="vote-vs">vs</span>
    <button type="button" class="vote-btn" data-choice="west">
      <span class="vote-side vote-west">西</span>
      {west_title_html}
      <span class="vote-name">{esc(m['west'])}</span>
      <span class="vote-voted" aria-hidden="true"></span>
      <span class="vote-count" data-count="west"></span>
    </button>
  </div>
  <div class="vote-record-links">{record_link(m['east'], debut_label_of(t, match_idx, m, 'east'))}{record_link(m['west'], debut_label_of(t, match_idx, m, 'west'))}</div>
  <div class="vote-bar" hidden><div class="vote-bar-east"></div></div>
  <p class="vote-total" data-vote-total data-match-key="{esc(m['match_key'])}" data-deadline="{esc(deadline)}" hidden></p>
  <p class="vote-note" data-note></p>
  <button type="button" class="vote-cancel" data-cancel hidden>投票を取り消す</button>
  {result_html}
  {hit_html}
</div>""")
        prog_href = f"{y:04d}{mo:02d}{d:02d}program/"
        past_badge = ('<p class="vote-deadline">過去の予想結果'
                      '（投票数・支持率は締切後に公開されています）</p>'
                      if past_flag else
                      f'<p class="vote-deadline">投票締切：{dl_mo}月{dl_d}日 '
                      f'{dl_hh}:{dl_mm:02d}</p>')
        sections.append(f"""
<section class="vote-tournament{' vote-past' if past_flag else ''}" id="vote-t-{idx}"{' hidden' if idx else ''}>
<h2><a href="{prog_href}">{y}年{mo}月{d}日 {esc(t['title'])}</a></h2>
{past_badge}
{''.join(cards)}
</section>""")
    # 大会切り替えボタンは上だけでなく全試合カードの下にも置く
    # （ゆぴ希望 2026-12-30）。上下は同じクラス・同じ data-target で
    # 下のスクリプトが両方を連動させる
    def select_box(extra_class=""):
        return (
            f'<div class="vote-select-box{extra_class}">'
            '<p class="vote-select-label">'
            '📅 予想する大会を選ぶ</p>'
            '<p class="vote-select-hint">日付をタップして大会を切り替えられます'
            '（過去の大会の予想結果も見られます）</p>'
            '<div class="vote-date-row" role="group" aria-label="予想する大会を選ぶ">'
            + "".join(date_buttons) + "</div></div>")

    select_html = (
        select_box()
        # このスクリプトは大会セクションより前に置かれるため、
        # 対戦カードを探す処理は DOM 構築完了後に実行する
        # （即時実行だとカードがまだ無く、?match= が空振りする）
        + '<script>(function(){function init(){'
        'var btns=document.querySelectorAll(".vote-date-btn");'
        'function show(id,clicked){document.querySelectorAll(".vote-tournament").forEach(function(sec){'
        'sec.hidden = sec.id !== id;});'
        'btns.forEach(function(btn){var on=btn.getAttribute("data-target")===id;'
        'btn.classList.toggle("is-active",on);'
        'btn.setAttribute("aria-pressed",on?"true":"false");'
        # 上下どちらの行も、ページを上下に動かさず行内だけ横スクロールする
        'if(on){var row=btn.parentElement;'
        'row.scrollLeft=btn.offsetLeft-row.clientWidth/2+btn.clientWidth/2;}});'
        # 下のボタンで切り替えたら、新しい大会のカード先頭へ戻る
        'if(clicked&&clicked.closest(".vote-select-box-bottom")){'
        'var sec=document.getElementById(id);'
        'if(sec)sec.scrollIntoView({behavior:"smooth",block:"start"});}}'
        'btns.forEach(function(btn){btn.addEventListener("click",function(){'
        'show(btn.getAttribute("data-target"),btn);});});'
        # 戦歴ページから ?match=<match_key>（無ければ #vote-m-<match_key>）で
        # 来たら、その大会を表示して対戦へスクロールし、目印を付ける
        'var key=new URLSearchParams(location.search).get("match");'
        'if(!key&&location.hash.indexOf("#vote-m-")===0)'
        'key=decodeURIComponent(location.hash.slice(8));'
        'if(key){var card=document.getElementById("vote-m-"+key);'
        'if(card){var sec=card.closest(".vote-tournament");'
        'if(sec){show(sec.id);}'
        'card.classList.add("vote-match-focus");'
        'requestAnimationFrame(function(){setTimeout(function(){'
        'card.scrollIntoView({behavior:"smooth",block:"center"});},50);});}}'
        '}'
        'if(document.readyState==="loading")'
        'document.addEventListener("DOMContentLoaded",init);else init();'
        '})();</script>')
    return (select_html + "\n" + "\n".join(sections) + "\n"
            + select_box(" vote-select-box-bottom"))


def build_vote_login(matches=(), bulls=(), programs_by_date=None):
    vote_body = read_template("vote_body.html").replace(
        "<!-- VOTE_MATCHES -->",
        build_vote_matches(matches, bulls, programs_by_date))
    (DIST / "vote.html").write_text(page("予想ページ", vote_body, active="vote", breadcrumb=["予想ページ"], extra_scripts=["vote-totals.js"]), encoding="utf-8")
    login_body = read_template("login_body.html")
    (DIST / "login.html").write_text(page("ログイン", login_body, active="login", breadcrumb=["ログイン"]), encoding="utf-8")


# ---------------------------------------------------------------- プログラム（対戦表）
# データソース: ~/workspace/togyu-master/export/programs/programs.json
# （現行サイトのプログラム59件を書き出したもの。セルは east_raw / west_raw の全文）
# 表記ルール（ゆぴ指定）: チャンピオン=赤文字、チャレンジャー=青文字、
# 戦績表記にはその牛の戦歴ページへのリンクを付ける。
import unicodedata
from collections import Counter

# 照合の別名（プログラム表記 -> 投稿ID）。ゆぴ確認済み・既知の重複ページ対策のみ。
PROGRAM_ALIASES = {
    "成人記念ライト": "918",   # 成人記念ライト（元 らいとパンダ。ゆぴ確認 2027-01-01）
    "二代目友心花形": "1034",  # 二代目 友人花形（多分改名、ゆぴ確認済み）
    "桓騎": "897",             # 疾風（元 桓騎）が正規ページ。桓騎(4046)は重複ページ
    "竜芯煌輝": "1036",        # 森組竜芯☆煌輝（プログラムでは森組が付かない表記）
}

_OWNER_LABELS = "牛主|調教師|オーナー|代表|所属|監督|社長|世話係|勢子士|応援団|調教"
_OWNER_RE = re.compile(
    r"[(（]\s*(?:" + _OWNER_LABELS + r")\s*[:：](?:[^)）(（]|[(（][^)）]*[)）])*[)）]")
_OWNER_BARE_RE = re.compile(r"\s*(?:代表|調教師|牛主)\s*[:：]\s*\S+\s*$")
_RECORD_RE = re.compile(
    r"【[^】]*】"
    r"|(?:只今)?(?:沖縄含む|沖縄|八重山含む|八重山|徳之島)?\s*\d+\s*(?:勝|連勝|敗|引分)"
    r"(?:\s*\d+\s*(?:勝|敗|引分))*(?:中)?")
_FORMER_RE = re.compile(r"(?:^|[\s)）】])(元沖縄|元八重山|元)\s*(.+)$")
_READING_RE = re.compile(r"[(（][ぁ-んァ-ヶー]+[)）]")
_ANNOTATION_RE = re.compile(r"\d[\d,]*\s*kg|\d+歳(?:\d+ヶ月|\d+日)?")


def _norm_name(s):
    """照合用の正規化。空白・記号・括弧内（読みや（勝）等）を落とし、號/會を統一する。"""
    s = unicodedata.normalize("NFKC", s or "").lower()
    s = s.replace("號", "号").replace("會", "会")
    s = re.sub(r"[(（][^)）]*[)）]", "", s)
    # 漢字に挟まれたローマ字の読み（勝-KachiDoki-鬨 等）を落とす
    s = re.sub(r"(?<=[^\x00-\x7f])[-a-z]+(?=[^\x00-\x7f])", "", s)
    s = re.sub(r"[\s　☆★・･\-~〜「」『』:：/／&＆.．,、!！?？❤︎♥♡]", "", s)
    return s


# 計量結果（タイトルマッチのみ。全島一は体重記載なし）。
# 各計量ページにはプログラム／結果リンクも置く（2026-12-25）。
# data/weighin.json の history（2024年10月場所〜）を計量結果ページと
# 対戦表一覧のリンク表示に使う（プログラム・結果・戦歴には出さない、
# ゆぴ指定 2026-12-25 C案のみ）。matches はAI予想等が使う。
_WEIGHIN_HISTORY = None


def load_weighin_history():
    global _WEIGHIN_HISTORY
    if _WEIGHIN_HISTORY is None:
        path = DATA_DIR / "weighin.json"
        history = []
        if path.exists():
            history = json.loads(
                path.read_text(encoding="utf-8")).get("history", [])
        _WEIGHIN_HISTORY = history
    return _WEIGHIN_HISTORY



def weighin_bashos():
    """計量結果を場所ごとにまとめたリスト（新しい場所順）。

    各要素: basho（例「2027年正月場所」）/ slug（旧サイトの計量ページと
    同じ YYYYMMweihing 形式）/ entries（階級順の計量データ）。
    対戦表一覧の場所見出しリンクと、計量結果ページ生成の両方で使う。"""
    # 階級は上からミニ軽量級・軽量級・中量級・全島一（ゆぴ指定 2026-12-25）
    class_order = {"ミニ軽量級": 0, "軽量級": 1, "中量級": 2, "全島一": 3}
    # 旧サイト計量ページ冒頭の計量日文言（場所ごと。未確認の場所は無し）
    notes = {}
    weighin_path = DATA_DIR / "weighin.json"
    if weighin_path.exists():
        notes = json.loads(
            weighin_path.read_text(encoding="utf-8")).get("basho_notes", {})
    by_basho = {}
    for entry in load_weighin_history():
        by_basho.setdefault(entry["basho"], []).append(entry)
    bashos = []
    for basho, entries in by_basho.items():
        entries = sorted(entries,
                         key=lambda e: class_order.get(e["class"], 9))
        y, mo, _d = (int(x) for x in entries[0]["date"].split("-"))
        bashos.append({
            "basho": basho,
            "slug": f"{y:04d}{mo:02d}weihing",
            "ym": (y, mo),
            "entries": entries,
            "note": notes.get(basho, ""),
        })
    return sorted(bashos, key=lambda w: w["ym"], reverse=True)


def _weighin_name_html(name):
    """牛名をプログラムページ（render_program_cell）と同じ描画にする。

    代目・生年・英字読み・読み仮名の括弧は小さい文字（0.62em）にして
    実効幅を割り引く。これをしないと「平成16.17年生 千寿」のような
    牛名がプログラムより小さく縮んでしまう（ゆぴ指摘 2026-12-25）。
    戻り値は (html, 実効幅units)。"""
    small = lambda t: (f'<span style="font-size:.62em;font-weight:700">'
                       f'{esc(t)}</span>')
    parts, eff_units = [], 0.0
    m = re.match(r"^(初代|二代目|三代目|四代目|五代目)\s+(.+)$", name)
    if m:
        parts.append(small(m.group(1)))
        eff_units += _text_units(m.group(1)) * 0.68 + 0.3
        name = m.group(2)
    ntokens = name.split(" ")
    for t in ntokens:
        if re.fullmatch(r"(昭和|平成|令和)[0-9０-９・･.]+年生?", t) or \
                re.fullmatch(r"[SHR][0-9０-９]{1,2}", t) or \
                t in LATIN_READING_TOKENS:
            parts.append(small(t))
            eff_units += _text_units(t) * 0.68
        else:
            for seg in re.split(r"([(（][ぁ-んァ-ヶー〜]+[)）])", t):
                if not seg:
                    continue
                if re.fullmatch(r"[(（][ぁ-んァ-ヶー〜]+[)）]", seg):
                    parts.append(small(seg))
                    eff_units += _text_units(seg) * 0.68
                else:
                    parts.append(esc(seg))
                    eff_units += _text_units(seg)
    eff_units += 0.35 * max(len(ntokens) - 1, 0)
    return " ".join(parts), eff_units


def build_weighin_pages(tournaments=(), by_date=None, program_dates=()):
    """計量結果ページ（場所ごと）と過去の計量結果一覧を生成する。

    入口は対戦表一覧の場所見出し隣の「計量結果」リンク（新しいタイルは
    作らない。ゆぴ案 2026-12-25）。場所ごとのURLは旧サイトの計量ページ
    と同じ /YYYYMMweihing/、一覧は対戦表一覧（programitiran）に合わせ
    /keiryoitiran/。前／次の場所ナビはプログラムページと同じ形。"""
    bashos = weighin_bashos()
    if not bashos:
        return
    # その場所のタイトル戦の日ごとのプログラム／結果リンク。
    # 各計量結果ページと過去の計量結果一覧で同じ形を使う
    # （ゆぴ指定 2026-12-25）。結果が無い日は文字だけ
    by_date = by_date or {}
    result_posts = {t["date_key"]: t for t in tournaments
                    if t.get("kind") == "結果" and t.get("date_key")}
    prog_posts = {t["date_key"]: t for t in tournaments
                  if t.get("kind") == "プログラム" and t.get("date_key")}

    def day_links(w):
        days = sorted({tuple(int(x) for x in e["date"].split("-"))
                       for e in w["entries"]})
        prog_links, result_links = [], []
        for dk in days:
            label = f"{dk[1]}月{dk[2]}日"
            if dk in program_dates:
                prog_links.append(
                    f'<a href="../{program_href(dk)}">{label}</a>')
            elif dk in prog_posts:
                prog_links.append(
                    f'<a href="{esc(prog_posts[dk]["url"])}">{label}</a>')
            else:
                prog_links.append(f'<span>{label}</span>')
            if dk in by_date:
                result_links.append(
                    f'<a href="../{result_href(dk)}">{label}</a>')
            elif dk in result_posts:
                result_links.append(
                    f'<a href="{esc(result_posts[dk]["url"])}">{label}</a>')
            else:
                result_links.append(
                    f'<span class="basho-noresult">{label}</span>')
        return "".join(prog_links), "".join(result_links)

    for i, w in enumerate(bashos):
        rows = []
        for entry in w["entries"]:
            # 全島一は体重記載なし。旧サイト計量ページの文言
            # （intro・heading・前付けラベル）をそのまま使う
            if entry.get("intro"):
                # 見出し（全島一王者決定戦(無差別級)等）は階級欄へ入れる
                # ので、ここは「決定しております。」の文だけ残す
                # （ゆぴ指定 2026-12-25）
                rows.append(
                    '<tr class="basho-sep"><td colspan="3">'
                    f'{esc(entry["intro"])}</td></tr>')

            def cell(side, cls):
                # 牛名の上にプログラムと同様の前付け（チャンピオン赤／
                # チャレンジャー青）。チャンピオン不在の決定戦は入れず、
                # 旧計量ページの前付けラベルだけそのまま出す
                # （ゆぴ指定 2026-12-25）。牛名自体は通常の文字色。
                if entry.get("decision"):
                    label = entry.get(side + "_label")
                    label_html = (f'<span class="weighin-label">'
                                  f'{esc(label)}</span>' if label else "")
                else:
                    label = ("チャンピオン" if side == "champion"
                             else "チャレンジャー")
                    label_html = (f'<span class="weighin-label {cls}">'
                                  f'{esc(label)}</span>')
                kg = entry.get(side + "_kg")
                kg_html = (f'<span class="weighin-kg">{kg}kg</span>'
                           if kg else "")
                # 牛名はプログラムページと同じ大きさ・同じ計算
                # （上限21.5px、東・西38%列＝列幅35.8vwで1行に収める。
                # 代目・生年等の小さい文字もプログラムと同じ扱い。
                # ゆぴ指定 2026-12-25）
                name_html, eff_units = _weighin_name_html(entry[side])
                name_style = _vw_font_style(
                    max(eff_units, 1.0), COL_VW_PROGRAM_SIDE, 21.5)
                return (f'<td>{label_html}'
                        f'<span class="weighin-name" style="{name_style}">'
                        f'{name_html}</span>{kg_html}</td>')

            # 階級欄は正式名称を改行して書く（ゆぴ指定 2026-12-25）。
            # 争奪戦／決定戦はプログラム番付由来の decision フラグと
            # 全島一の旧見出しで判定する
            heading = entry.get("heading", "")
            if heading.startswith(entry["class"]):
                rest = heading[len(entry["class"]):]
                m = re.match(r"^(.*?)\((.*)\)$", rest)
                class_lines = [entry["class"]]
                if m:
                    class_lines += [m.group(1), f"({m.group(2)})"]
                elif rest:
                    class_lines.append(rest)
            else:
                kind = "優勝旗決定戦" if entry.get("decision") \
                    else "優勝旗争奪戦"
                class_lines = [entry["class"], kind]
            class_html = "<br>".join(esc(x) for x in class_lines)
            rows.append(
                f'<tr><td class="prog-date weighin-class">{class_html}</td>'
                + cell("champion", "champion")
                + cell("challenger", "challenger") + '</tr>')
        # 前の場所＝古い方、次の場所＝新しい方（プログラムページと同じ向き）
        older = bashos[i + 1] if i + 1 < len(bashos) else None
        newer = bashos[i - 1] if i > 0 else None

        def side(other, label, cls):
            if other is None:
                return ""
            return (f'<a class="tournament-nav-side {cls}" '
                    f'href="../{other["slug"]}/">'
                    f'<span>{label}</span>'
                    f'<strong>{esc(other["basho"])}</strong></a>')

        nav_html = (
            '<nav class="tournament-nav" aria-label="前後の場所の計量結果">'
            + side(older, "← 前の場所", "is-prev")
            + '<a class="tournament-nav-list" href="../keiryoitiran/">'
              '過去の計量結果を見る</a>'
            + side(newer, "次の場所 →", "is-next")
            + '</nav>')
        # 計量日の文言は旧サイトそのまま。スマホでも区切りよく
        # 改行できるよう、日付・会場・文末の境目を折り返し単位に
        # する（ゆぴ指定 2026-12-25）
        note_html = ""
        if w.get("note"):
            note_parts = re.split(r"(?<=\)) |(?<=市場)にて",
                                  w["note"])
            # 分割で消えた接続語を戻す。「計量が行われました。」は
            # 一つの単位にして途中で切れないようにする
            chunks = []
            for part in note_parts:
                if part.endswith("市場"):
                    chunks.append(part + "にて")
                elif part:
                    chunks.append(part)
            note_html = ('<p class="weighin-note">'
                         + " ".join(
                             f'<span class="weighin-note-chunk">'
                             f'{esc(c)}</span>' for c in chunks)
                         + '</p>\n')
        prog_links, result_links = day_links(w)
        related_html = f"""
<div class="table-wrap"><table class="program-list-table weighin-list-table keiryo-list-table">
<thead><tr><th class="prog-result" style="width:50%">プログラム</th><th class="prog-result" style="width:50%">結果</th></tr></thead>
<tbody>
<tr><td class="prog-result weighin-day-links" style="width:50%">{prog_links}</td><td class="prog-result weighin-day-links" style="width:50%">{result_links}</td></tr>
</tbody>
</table></div>
"""
        body = f"""
<h1>{esc(w["basho"])} 計量結果</h1>
{note_html}<div class="table-wrap"><table class="program-list-table weighin-list-table">
<thead><tr><th class="prog-date" style="width:24%">階級</th><th style="width:38%">東方</th><th style="width:38%">西方</th></tr></thead>
<tbody>
{chr(10).join(rows)}
</tbody>
</table></div>
{related_html}{nav_html}
"""
        out = DIST / w["slug"]
        out.mkdir(parents=True, exist_ok=True)
        (out / "index.html").write_text(
            page(f"{w['basho']} 計量結果", body, depth=1,
                 active="tournaments",
                 breadcrumb=["対戦表", f"{w['basho']} 計量結果"]),
            encoding="utf-8")
    # 過去の計量結果一覧：対戦表一覧と同じ表の形で場所ごとに並べる。
    # 列は 計量結果／プログラム／結果（場所列は無し、ゆぴ指定
    # 2026-12-25）。プログラム・結果はその場所のタイトル戦の日ごとに
    # 日付リンクを並べ、結果が無い日は対戦表一覧と同じく文字だけ
    rows = []
    for w in bashos:
        prog_links, result_links = day_links(w)
        rows.append(
            f'<tr><td class="prog-title"><a href="../{w["slug"]}/">'
            f'{esc(w["basho"])} 計量結果</a></td>'
            f'<td class="prog-result weighin-day-links">'
            f'{prog_links}</td>'
            f'<td class="prog-result weighin-day-links">'
            f'{result_links}</td></tr>')
    body = f"""
<h1>計量結果</h1>
<div class="table-wrap"><table class="program-list-table weighin-list-table keiryo-list-table">
<thead><tr><th>計量結果</th><th class="prog-result">プログラム</th><th class="prog-result">結果</th></tr></thead>
<tbody>
{chr(10).join(rows)}
</tbody>
</table></div>
<nav class="tournament-nav" aria-label="対戦表へ戻る">
<a class="tournament-nav-list" href="../programitiran/">対戦表・結果の一覧に戻る</a>
</nav>
"""
    out = DIST / "keiryoitiran"
    out.mkdir(parents=True, exist_ok=True)
    (out / "index.html").write_text(
        page("計量結果", body, depth=1, active="tournaments",
             breadcrumb=["対戦表", "計量結果"]),
        encoding="utf-8")


def program_title_label(programs_by_date, dk, match_idx, match, side):
    """チャンピオン／チャレンジャー表記をプログラム側の前付けから取る
    （load_programs の補完を含む）。判定をここに一本化し、予想・AI予想・
    詳細比較・シミュレーションで食い違わせない。牛名が一致する場合だけ
    採用し、順番のずれで誤表示しない。成人杯優勝旗争奪戦・優勝旗決定戦は
    前付け自体が無いので付かない。"""
    prog = (programs_by_date or {}).get(dk)
    if not prog or match_idx >= len(prog.get("matches", [])):
        return ""
    cell = prog["matches"][match_idx].get(side) or {}
    label = next((w for w in ("チャンピオン", "チャレンジャー")
                  if w in (cell.get("prefix") or "").split()), "")
    if not label:
        return ""
    name = _norm_name(match.get(side) or "")
    head = _norm_name(cell.get("head") or "")
    return label if name and name in head else ""


def title_label_span(label, cls="ai-title-label"):
    """チャンピオン（赤）／チャレンジャー（青）の肩書き表示。無ければ空。"""
    if not label:
        return ""
    return (f'<span class="{cls} {title_label_class(label)}">'
            f'{esc(label)}</span>')


def _bull_name_index(bulls):
    """正規化した名前 -> {投稿ID: 種別}。種別は優先順位（大きいほど強い）。"""
    index = defaultdict(dict)

    def add(name, bid, kind):
        n = _norm_name(name)
        if n and index[n].get(bid, 0) < kind:
            index[n][bid] = kind

    for b in bulls:
        bid = b["id"]
        add(b["name"], bid, 4)                       # 現在名
        title = re.sub(r"\((元[^)]*)\)$", "", b["title"])
        add(title, bid, 3)                           # タイトル（元名部分を除く）
        tokens = re.split(r"[\s☆★]+", b["name"])
        for i in range(1, len(tokens)):              # 後ろだけの表記（志悟郎會 天昇龍→天昇龍）
            add(" ".join(tokens[i:]), bid, 2)
        for f in b["former"]:
            add(f, bid, 1)                           # 元名リスト
            stripped = re.sub(r"^元沖縄\s*|^元八重山\s*|^元\s*", "", f)
            add(stripped, bid, 1)
            ftokens = stripped.split()
            for i in range(1, len(ftokens)):
                add(" ".join(ftokens[i:]), bid, 1)
    return index


def _resolve(index, name, former_hint=False):
    """名前から投稿IDを引く。一意に決まらなければ None（誤リンク回避）。
    former_hint のときは、その名前を元名として持つ牛を優先する
    （例: 絆（元 パプリカ）と現在名パプリカの取り違え防止）。"""
    entry = index.get(_norm_name(name))
    if not entry:
        return None, "none"
    if former_hint:
        former_ids = [bid for bid, kind in entry.items() if kind == 1]
        if len(former_ids) == 1:
            return former_ids[0], "ok"
        if len(former_ids) > 1:
            return None, "ambiguous"
    top = max(entry.values())
    ids = [bid for bid, kind in entry.items() if kind == top]
    if len(ids) == 1:
        return ids[0], "ok"
    return None, "ambiguous"


def parse_program_cell(raw, record_override=None):
    """対戦表セルの全文を 前付け/牛名/戦績/牛主/元名/デビュー/注記 に分解する。"""
    s = re.sub(r"\s+", " ", (raw or "")).strip()
    owner = None
    m = _OWNER_RE.search(s)
    if m:
        owner = m.group(0)
        s = (s[:m.start()] + " " + s[m.end():]).strip()
    else:
        m = _OWNER_BARE_RE.search(s)
        if m:
            owner = m.group(0).strip()
            s = s[:m.start()].strip()
    if record_override:
        record_override = re.sub(r"^【|】$", "", record_override.strip())
    celebration = None
    # 【元○○】／(元 ○○) 形式の元名（戦績リンクと紛らわしいので先に取る）
    bracket_former = None
    m = re.search(r"【(元[^】]*)】", s)
    if not m:
        m = re.search(r"[(（](元\s*[^)）]+)[)）]\s*$", s)
    if m:
        bracket_former = re.sub(r"\s+", " ", m.group(1)).strip()
        s = (s[:m.start()] + " " + s[m.end():]).strip()
    # 牛名の後ろに付く祝○○（例：それいけ!!真平 デビュー戦 祝1歳茉莉）は
    # 牛名と同格にせず、小さい文字の行へ回す
    m = re.search(r"\s(祝\s*\d+歳\s*\S+)\s*$", s)
    if m:
        celebration = re.sub(r"\s+", " ", m.group(1)).strip()
        s = (s[:m.start()] + " " + s[m.end():]).strip()
    record = record_override
    m = _RECORD_RE.search(s)
    if m:
        if not record:
            record = m.group(0).strip()
        s = (s[:m.start()] + " " + s[m.end():]).strip()
    debut_label = None
    m = re.search(r"(徳之島デビュー戦|デビュー戦)", s)
    if m:
        debut_label = m.group(1)
        s = (s[:m.start()] + " " + s[m.end():]).strip()
    debut = debut_label is not None
    # 注記（体重・年齢）は牛主の後ろ等、末尾にあるものだけ取る。
    # 祝1歳○○／○○1歳おめでとう の「1歳」は前付けの一部なので取らない
    notes = []
    for m in list(_ANNOTATION_RE.finditer(s)):
        if "kg" in m.group(0) or not s[m.end():].strip():
            notes.append(m.group(0))
    for note in notes:
        s = s.replace(note, " ", 1)
    s = re.sub(r"\s+", " ", s).strip()
    former = bracket_former
    m = _FORMER_RE.search(s)
    if not former and m and m.start() > 0 and m.group(2).strip():
        former = (m.group(1) + " " + m.group(2).strip()).strip()
        s = s[:m.start() + (1 if m.group(0)[0] in ")）" else 0)].strip()
    s = re.sub(r"\s+元$", "", s).strip()  # 「元」だけ残った断片を落とす
    head = re.sub(r"\s+", " ", s).strip()
    return {"raw": raw, "head": head, "record": record, "owner": owner,
            "former": former, "debut": debut, "debut_label": debut_label,
            "note": " ".join(notes) or None,
            "celebration": celebration}


def match_program_cell(cell, index):
    """セルを牛マスタと照合し、bull_id / prefix / name / method を埋める。"""
    head = _READING_RE.sub("", cell["head"])
    head = re.sub(r"\s+", " ", head).strip()
    cell.update({"bull_id": None, "prefix": "", "name": head, "method": "unmatched"})
    if not head:
        cell["method"] = "empty"
        return cell
    alias = PROGRAM_ALIASES.get(_norm_name(head))
    if alias:
        cell.update({"bull_id": alias, "method": "alias"})
        return cell
    former_id = None
    if cell["former"]:
        former_id, _ = _resolve(
            index, re.sub(r"^元沖縄\s*|^元八重山\s*|^元\s*", "", cell["former"]),
            former_hint=True)
    tokens = head.split(" ")
    # 末尾のトークン列を長い順に照合（前付け表記＋牛名の形）
    for k in range(len(tokens), 0, -1):
        name_part = " ".join(tokens[-k:])
        bid, status = _resolve(index, name_part)
        if status == "ok":
            cell.update({"bull_id": bid, "prefix": " ".join(tokens[:-k]),
                         "name": name_part, "method": "suffix"})
            return cell
        if status == "ambiguous":
            entry = index.get(_norm_name(name_part), {})
            if former_id and former_id in entry:
                cell.update({"bull_id": former_id, "prefix": " ".join(tokens[:-k]),
                             "name": name_part, "method": "former-disambiguate"})
                return cell
            cell.update({"prefix": " ".join(tokens[:-k]), "name": name_part,
                         "method": "ambiguous"})
            return cell
    # 空白なしで前付けがくっついている場合（既知の牛名が末尾に一致、2文字以上）
    nh = _norm_name(head)
    best = None
    for n, entry in index.items():
        if len(n) >= 3 and nh != n and nh.endswith(n):
            if best is None or len(n) > len(best[0]):
                best = (n, entry)
    if best:
        top = max(best[1].values())
        ids = [bid for bid, kind in best[1].items() if kind == top]
        if len(ids) == 1:
            cell.update({"bull_id": ids[0], "method": "nospace-suffix"})
            return cell
    # 間に団体名などが挟まる型（凜 MK友人会 道 / 覇 晃建設従業員 久）
    for i in range(len(tokens)):
        for j in range(i + 1, min(i + 4, len(tokens))):
            bid, status = _resolve(index, tokens[i] + tokens[j])
            if status == "ok":
                # 覇 晃建設従業員 久／極 ごくしょう 昇 のように間の団体名・読みは
                # 現行サイトでは牛名と同じ行。並びを変えず、前付けは先頭部分だけ
                cell.update({"bull_id": bid, "prefix": " ".join(tokens[:i]),
                             "name": " ".join(tokens[i:]), "method": "split-name"})
                return cell
    if former_id:
        cell.update({"bull_id": former_id, "method": "former-only"})
    return cell


def load_programs(bulls):
    """プログラム書き出しJSONを読み、セル分解＋牛照合まで済ませて返す。"""
    path = SRC / "export" / "programs" / "programs.json"
    if not path.exists():
        return [], Counter(), []
    index = _bull_name_index(bulls)
    programs = json.loads(path.read_text(encoding="utf-8"))
    stats = Counter()
    unmatched = []
    for p in programs:
        for m in p["matches"]:
            # ゆぴ確認（2026-12-12）：令和9年1月2日は牛名が
            # 「かずゆきホワイトドラゴン」（スペースなし）で、番付は他と同じくVS。
            # 書き出し時点の表記が古いため、読み込み時に現行サイト通りに直す。
            if p.get("date") == "20270102" and m.get("west_raw") == "かずゆき ホワイトドラゴン":
                m["west_raw"] = "かずゆきホワイトドラゴン"
                if not m.get("banzuke"):
                    m["banzuke"] = "VS"
            for side in ("east", "west"):
                cell = parse_program_cell(m[side + "_raw"], m.get(side + "_record"))
                cell["district"] = m[side + "_district"]
                cell["_date"] = p["date"]
                cell["_side"] = side
                match_program_cell(cell, index)
                # ゆぴ指定（2026-12-12）：ミニ軽量級・軽量級・中量級・
                # 全島一の優勝旗争奪戦は、過去大会も含め牛名の上に
                # チャンピオン（東方・左）／チャレンジャー（西方・右）を
                # 付ける。過去34試合は歴代王者データと照合し、東方が
                # その時点のチャンピオンと全て一致することを確認済み。
                # 番付の「優勝機」は現行サイト側の表記ゆれとして対象に含める。
                # 成人杯優勝旗争奪戦・優勝旗決定戦には付けない。
                banzuke = (m.get("banzuke") or "").replace(" ", "")
                is_title_match = (
                    "争奪戦" in banzuke
                    and "成人杯" not in banzuke
                    and "決定戦" not in banzuke
                    and any(cls in banzuke for cls in
                            ("ミニ軽量級", "軽量級", "中量級", "全島一")))
                label = ({"east": "チャンピオン",
                          "west": "チャレンジャー"}.get(side)
                         if is_title_match else None)
                if label and label not in (cell.get("prefix") or "").split():
                    cell["prefix"] = (label + " " +
                                      (cell.get("prefix") or "")).strip()
                m[side] = cell
                stats[cell["method"]] += 1
                if not cell["bull_id"]:
                    unmatched.append({
                        "date": p["date"], "side": side, "raw": cell["raw"],
                        "head": cell["head"], "record": cell["record"],
                        "debut": cell["debut"], "method": cell["method"],
                    })
    # 照合結果はプログラムデータ側に残す（牛マスタは変更しない）
    report = {"stats": dict(stats), "unmatched": unmatched}
    if not os.environ.get("TOGYU_SKIP_MATCH_REPORT"):
        (SRC / "export" / "programs" / "match-report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    return programs, stats, unmatched


def _color_prefix(prefix):
    html_prefix = esc(prefix)
    html_prefix = html_prefix.replace(
        "チャンピオン", '<span class="champion">チャンピオン</span>')
    html_prefix = html_prefix.replace(
        "チャレンジャー", '<span class="challenger">チャレンジャー</span>')
    return html_prefix


def _text_units(text):
    """表示幅の目安（em単位）。全角=1、半角英数字=0.55、空白=0.4、中黒=0.65。
    実フォントの字幅より少し大きめに見積もる安全側の値。"""
    units = 0.0
    for ch in text or "":
        if ch in " 　":
            units += 0.4
        elif ch == "･":
            units += 0.55
        elif "A" <= ch <= "Z":
            units += 0.9  # 明朝の英大文字は幅広（Mは約1em）
        elif "a" <= ch <= "z":
            units += 0.65
        elif ch.isdigit():
            units += 0.62
        elif ord(ch) < 128:
            units += 0.45
        else:
            units += 1.0
    return max(units, 1.0)


# 対戦表の列幅（style.css の割合）から求めた、各列で文字が使える幅の予算（vw）。
# 表幅=画面幅-8px（main左右余白4pxずつ）、セル余白と罫線を引いた実内容幅より
# 少し小さめに取り、どの端末幅でも枠内に収まるようにする。
# B案（2026-12-11 ゆぴ選択）：地区列をなくし地区は牛名の上に小さく統合、
# 東／番付／西の3列（38%｜24%｜38%）にして横幅に余裕を持たせる
COL_VW_PROGRAM_SIDE = 35.8    # プログラム東・西（38%列）
COL_VW_RESULT_SIDE = 35.8     # 結果東・西（38%列）
COL_VW_BANZUKE_PROGRAM = 22.2  # プログラム番付（24%列）
COL_VW_BANZUKE_RESULT = 22.2   # 結果番付・対戦タイム（24%列）
COL_VW_FALLBACK_SIDE = 35.8   # 結果フォールバック東・西（38%列）
COL_VW_FALLBACK_TIME = 22.2   # 結果フォールバック対戦タイム（24%列）


def _vw_font_style(units, col_vw, max_px, height_frac=None):
    """画面幅に比例する決定的なフォントサイズ指定を返す。

    font-size:min(上限px, ○○vw) として、文字数（units）から
    列幅（col_vw）内に必ず収まるサイズをCSSだけで決める。
    JSの実測には頼らない（実機で効かず文字が切れたため。2026-12-11）。
    安全係数1.04で字幅の見積もり誤差を吸収する。
    height_frac を渡すと、1画面表示用に「1行分の高さ予算
    （--row-budget）の○倍」も上限に加える（スマホのtournament-page
    でのみ --row-budget が定義され、PCでは効かない）。"""
    coeff = col_vw / (max(units, 1.0) * 1.04)
    # PC版を大きく（css70）：上限pxに倍率変数を掛け、vw項は
    # --prog-vw（スマホ=1vw、PC=表幅基準）で長い名前の縮小を保つ。
    # タイム・○（13.5px）だけスマホでも1.11倍にするためvw項にも掛ける。
    var = {10: "--scale-10", 11: "--scale-11", 12.5: "--scale-125",
           13: "--scale-13", 16: "--scale-16", 21.5: "--scale-215",
           13.5: "--time-scale"}.get(max_px)
    if var is None:
        if height_frac:
            return (f"font-size:min({max_px:g}px,{coeff:.3f}vw,"
                    f"calc(var(--row-budget,999px)*{height_frac:g}))")
        return f"font-size:min({max_px:g}px,{coeff:.3f}vw)"
    vw_term = (f"calc({coeff:.3f}*var(--prog-vw,1vw)*var({var},1))"
               if max_px == 13.5 else
               f"calc({coeff:.3f}*var(--prog-vw,1vw))")
    if height_frac:
        return (f"font-size:min(calc({max_px:g}px*var({var},1)),{vw_term},"
                f"calc(var(--row-budget,999px)*{height_frac:g}*var({var},1)))")
    return f"font-size:min(calc({max_px:g}px*var({var},1)),{vw_term})"


def _split_chunks(text):
    """空白・中黒の位置で折り返し単位に分ける（区切りは前の単位に付ける）。
    牛主名の途中で切れず、区切りの位置でのみ改行できるようにするため。"""
    parts = re.findall(r"[^ 　・･]*[ 　・･]|[^ 　・･]+", text or "")
    return [p for p in parts if p.strip()] or ([text] if text else [])


# 現行サイト全ページ照合（2026-12-11）で確認した個別例外。
# キーは (日付, 東西)。prefix/name の分解、sub末尾の注記(tail)、
# デビュー前に置く注記(note_before_debut)、牛主の後ろのデビュー
# (debut_after_owner)、取得データに無かった(former) を指定する。
CELL_DISPLAY_OVERRIDES = {
("20240102", "west", "ヤンバシ会"): {"prefix": "", "name": "ヤンバシ会 Kｰ３"},
("20240331", "west", "がんばれ"): {"prefix": "がんばれ凜樹・大翔", "name": "大砲",
"tail": "岩手県産"},
("20240504", "west", "伊仙中"): {"name": "伊仙中41年生号", "tail": "代表 森一仁"},
("20240504", "east", "南郷豪龍"): {"prefix": "南郷豪龍 祝 中学入学おめでとう",
"name": "GOLD☆萌愛"},
("20240505", "west", "将"): {"prefix": "", "name": "将 大勝同志会 軍"},
("20240512", "west", "Bar"): {"prefix": "Bar Shinka", "name": "武虎煌",
"tail": "調教師：光輝"},
("20240811", "west", "昇龍拳"): {"debut_after_owner": True},
("20250101", "east", "祝成人 藍海"): {"prefix": "祝成人 藍海･莉緒斗",
"name": "覇 晃建設従業員 久"},
("20250102", "west", "ヤンバシ会"): {"prefix": "", "name": "ヤンバシ会 闘心ニーズ"},
("20250628", "east", "サムライ"): {"prefix": "", "name": "サムライ",
"tail": "王鯱の代理出場"},
("20260101", "west", "輝赤"): {"former": "元 虎王"},
("20260102", "east", "祝1周年"): {"prefix": "祝1周年IZARABI",
"name": "覇 晃建設従業員 久"},
("20260102", "west", "兄丸トガイ"): {"name": "兄丸トガイ", "tail": "(松原・松元産駒・木脇黒岩)"},
("20260307", "west", "小美剣"): {"prefix": "小美剣", "name": "武 V 威"},
("20260308", "west", "希"): {"former": "元 希燗"},
("20260419", "west", "浜心隆"): {"former": "元 平成13･14年生 Z"},
("20260501", "west", "平成20年"): {"prefix": "", "name": "平成20年 はろじ同志会 鼠", "birth_small": False},
("20260502", "west", "也"): {"prefix": "", "name": "也 Ya-hho 宝"},
("20260503", "east", "一撃グラタン"): {"former": "元 シロインジャー"},
("20260503", "west", "ミニエルマッチョ"): {"former": "元 ミニハヤテ號"},
("20260607", "east", "小原闘神会"): {"prefix": "", "name": "小原闘神会 大輔"},
("20261230", "east", "進撃"): {"prefix": "", "name": "進撃 赤荒嵐"},
# 珀銀：10/4プログラム・結果に元名を表示（ゆぴ指定 2026-12-12）
("20261004", "east", "しろがね"): {"former": "元八重山 サーバル白金"},
# 「靁 Raihou 宝」は全体が牛名（ゆぴ確認 2026-12-12）。末尾の「宝」だけで
# 照合された既存の別牛（黒★宝）へ戦歴リンクを貼らない
("20261230", "west", "靁"): {"prefix": "匠 成人記念", "name": "靁 Raihou 宝",
"no_record_link": True},
# 神三郎：公式プログラム通り「成人記念」と読み「かんざぶろう」を別行に
# （ゆぴ指定 2026-12-30）
("20261230", "west", "成人記念"): {"prefix_lines": ["成人記念", "かんざぶろう"]},
    ("20260101", "west", "祝成人 優愛"): {"prefix": "祝成人 優愛", "name": "3-3突撃白嵐"},
# 勝鬨（6198）：現行サイトでは生年表記が牛名の上の行、牛名は下の行
# （20270101は「平成18・19年生」／「勝 -KachiDoki- 鬨」、
#  20260814は「18･19年生」／「勝-KachiDoki-鬨」）。
# 生年表記を牛名と同じ行の小文字にすると1行に詰まって小さくなりすぎる
("20270101", "east", "平成18・19年生"): {"prefix": "平成18・19年生",
"name": "勝 -KachiDoki- 鬨", "birth_small": False},
("20260814", "west", "18･19年生"): {"prefix": "18･19年生",
"name": "勝-KachiDoki-鬨", "birth_small": False},
}
# 同じ日付・東西に複数セルある場合は head の先頭で振り分ける
CELL_DISPLAY_OVERRIDES_BY_HEAD = {
("20240331", "west", "二代目"): {"prefix": "二代目 七錻会", "name": "カイドウ"},
("20240309", "west", "暴れ無法松"): {"prefix": "", "name": "暴れ無法松",
"note_before_debut": "前心☆美乱の兄弟"},
("20240309", "west", "輝・望"): {"prefix": "輝・望卒業記念 東(祈)勝", "name": "ゴン"},
("20260308", "west", "祝 力斗"): {"former": "元ブルースカイ農園栄号"},
}
# 牛名の先頭トークンが現行サイトで上の行（小さい文字）になる団体名等
PREFIX_FIRST_TOKENS = {
"龍(古)桜", "闘(必勝)将", "東(祈)勝", "昇(政)龍", "絆結心", "闘(将)龍",
"豊(祈)島", "むっちむち", "大昇", "蓮心★力輝", "ブルースカイ農園",
"3年3組", "岡田律希", "志悟郎會", "天神會", "住木野", "松田自動車",
"一閃小力", "きりん組", "ラウンジ", "HOPE",
}
# 英字でも読みとして小さい文字になるもの（それ以外は牛名と同サイズ）
LATIN_READING_TOKENS = {"Houryu", "bull", "fighting", "performer"}

def render_program_cell(cell, col_vw=COL_VW_PROGRAM_SIDE, side="east"):
    """現行サイト通りの並び（ゆぴ指定 2026-12-11）：
    地区（小・両端寄せ：東=左、西=右）／前付け表記（牛名の上の独立行・中央）／
    牛名（大・太字）／戦績・牛主（小）。
    前付け・牛名・牛主の上下順と文字サイズのバランスは現行サイトに合わせる
    （牛名20px前後、前付け13px前後、戦績・牛主11px前後が上限の目安）。"""
    lines = []
    district = (cell.get("district") or "").strip()
    name = cell["name"]
    prefix = cell["prefix"]
    ov = {}
    if cell.get("_date"):
        head_full = cell.get("head") or ""
        for table in (CELL_DISPLAY_OVERRIDES, CELL_DISPLAY_OVERRIDES_BY_HEAD):
            for (d, sd, hp), val in table.items():
                if d == cell["_date"] and sd == cell["_side"] \
                        and head_full.startswith(hp):
                    ov.update(val)
    if "prefix" in ov:
        prefix = ov["prefix"]
    if "name" in ov:
        name = ov["name"]
    if not prefix and not cell["bull_id"]:
        tokens0 = name.split(" ")
        if len(tokens0) >= 3 and tokens0[0] in ("祝成人", "祝還暦"):
            prefix = " ".join(tokens0[:2])
            name = " ".join(tokens0[2:])
        elif len(tokens0) >= 2 and tokens0[0] == "祝成人":
            prefix = tokens0[0]
            name = " ".join(tokens0[1:])
    if not prefix:
        tokens0 = name.split(" ")
        if len(tokens0) >= 3 and tokens0[0] == "Bar" and tokens0[1] == "Shinka":
            prefix, name = "Bar Shinka", " ".join(tokens0[2:])
        elif len(tokens0) >= 2 and tokens0[0] in PREFIX_FIRST_TOKENS:
            prefix, name = tokens0[0], " ".join(tokens0[1:])
    # チャンピオン／チャレンジャーが牛名側に残っている場合は前付け行へ回す
    for word in ("チャンピオン", "チャレンジャー"):
        if name.startswith(word):
            prefix = (prefix + " " + word).strip()
            name = name[len(word):].strip()
    # 二代目 力道山 のように代目は牛名と同じ行に置く（現行サイト通り。
    # 代目の部分だけ牛名より少し小さい文字にする）
    if re.fullmatch(r"(初代|二代目|三代目|四代目|五代目)", prefix or ""):
        name = (prefix + " " + name).strip()
        prefix = ""
    # 三代目七錻会 華 七／大勝同志会 RYOMA のように団体名が牛名側に
    # 残る場合は前付け行へ回す（現行サイトでは団体名が牛名の上の行）
    tokens = name.split(" ")
    if not prefix and "prefix" not in ov and len(tokens) >= 2 and (
            (re.search(r"(会|同志会|一家)$", tokens[0])
             and len("".join(tokens[1:])) <= 6)
            or re.search(r"(軍団|産業|グループ|総業|従業員|七錻会|七錻會)$",
                         tokens[0])
            or tokens[0] == "四強嵐"):
        # 兄丸軍団／サウザー、眞喜屋産業／岩 bull fighting performer 鶴、
        # 四強嵐／宝 Houryu 劉 のように団体名・前半部分は上の行に小さく
        prefix = tokens[0]
        name = " ".join(tokens[1:])
    # 分割照合で読み（Houryu 等）が前付け側に残った場合は牛名の途中へ戻す
    # （四強嵐 宝 Houryu 劉）。1文字の英字は牛名にくっつける（小美剣 武V威）
    ptokens = prefix.split(" ") if prefix else []
    if len(ptokens) >= 2 and " " in name and \
            re.fullmatch(r"-?[A-Za-z][A-Za-z-]*-?", ptokens[-1]):
        reading = ptokens[-1]
        if len(reading) == 1:
            name = cell["head"].replace(f" {reading} ", reading)
            prefix = ""
        else:
            first, rest = name.split(" ", 1)
            name = f"{first} {reading} {rest}"
            prefix = " ".join(ptokens[:-1])
    # 読み仮名付き表記（小(くゎりき)力）は現行サイト通り読みも表示する
    if _READING_RE.search(cell["head"]) and \
            _norm_name(cell["head"]) == _norm_name((prefix + " " + name).strip()):
        name = cell["head"][len(prefix):].strip() if prefix and cell["head"].startswith(prefix) else cell["head"]
    # 生年表記（昭和56年生／平成16・17年生）は現行サイト通り
    # 牛名と同じ行に小さい文字で入れる（前付け行には出さない）
    birth = ""
    birth_pos = "head"
    if ov.get("birth_small") is False:
        birth_pos = "none"  # head=牛名の前、middle=牛名の途中（栄 昭和56年生 勝）
    if birth_pos != "none" and re.fullmatch(r"(昭和|平成|令和)[0-9０-９・･.]+年生?", prefix or "") or \
            re.fullmatch(r"[SHR][0-9０-９]{1,2}(?:\s*[SHR][0-9０-９]{1,2})?",
                         prefix or ""):
        birth = prefix
        prefix = ""
        birth_pos = "middle" if (" " in name and len(name.split(" ")) == 2
                                 and all(len(t) <= 2 for t in name.split(" "))) else "head"
    else:
        m = None if birth_pos == "none" else re.match(r"^((?:昭和|平成|令和)[0-9０-９・･.]+年生?|\d+[・･]\d+年生)\s+(.+)$", name)
        if not m:
            # S56 H11 福龍桜／S56 H11福龍桜 のような記号表記も小さく
            m = re.match(r"^([SHR][0-9０-９]{1,2}(?:\s*[SHR][0-9０-９]{1,2})?)"
                         r"\s*(.+)$", name)
        if m:
            birth, name = m.group(1), m.group(2)
    if district:
        # 地区は両端に寄せる（東=左寄せ、西=右寄せ。ゆぴ指定 2026-12-11）。
        # 前付けとは同じ行に混ぜず、地区だけの小さい行にする
        style = _vw_font_style(_text_units(district) * 1.08, col_vw, 10,
                               height_frac=0.16)
        lines.append(
            f'<span class="cell-district cell-district-{side}" '
            f'style="{style}">{esc(district)}</span>')
    if prefix:
        # 前付け表記は現行サイト通り牛名の上の独立行に中央揃え。
        # チャンピオン／チャレンジャーは少し大きく（赤／青・斜体はCSS側）
        # prefix_lines 指定時は公式プログラム通り行を分ける
        prefix_lines = ov.get("prefix_lines") or [prefix]
        for prefix_line in prefix_lines:
            units = _text_units(prefix_line)
            wrap = " wrap-ok" if units > 13 else ""
            max_px = 13 if ("チャンピオン" in prefix_line or
                            "チャレンジャー" in prefix_line) else 12.5
            style = _vw_font_style(min(units, 13), col_vw, max_px,
                                   height_frac=0.20)
            lines.append(
                f'<span class="cell-prefix{wrap}" style="{style}">'
                f'{_color_prefix(prefix_line)}</span>')
    if name or birth:
        # 牛名自体にはリンクを貼らない（現行サイト通り）。
        # 牛名は一番目立たせ（大きく太く）、長さと画面幅から決定的に
        # サイズを決めて必ず1行で枠内に収める。
        # 代目・生年・英字読みの部分は現行サイト通り小さい文字（0.62em）にする
        small = lambda t: f'<span class="name-small">{esc(t)}</span>'
        daime = ""
        m = re.match(r"^(初代|二代目|三代目|四代目|五代目)\s+(.+)$", name)
        if m:
            daime, name = m.group(1), m.group(2)
        parts = []        # 表示する部品（html）
        eff_units = 0.0   # 小さい文字を割り引いた実効幅
        if birth and birth_pos == "head":
            parts.append(small(birth))
            eff_units += _text_units(birth) * 0.68 + 0.3
        if daime:
            parts.append(small(daime))
            eff_units += _text_units(daime) * 0.68 + 0.3
        if birth and birth_pos == "middle" and " " in name:
            first, rest = name.split(" ", 1)
            parts.append(esc(first))
            parts.append(small(birth))
            parts.append(esc(rest))
            eff_units += (_text_units(first) + _text_units(rest)
                          + _text_units(birth) * 0.68 + 0.6)
        elif name:
            # 岩 bull fighting performer 鶴／宝 Houryu 劉 のように
            # 空白で区切られた英字の読みは牛名と同じ行で小さくする
            ntokens = name.split(" ")
            for t in ntokens:
                if ov.get("birth_small") is not False and re.fullmatch(r"(昭和|平成|令和)[0-9０-９・･.]+年生?", t):
                    parts.append(small(t))
                    eff_units += _text_units(t) * 0.68
                elif t in LATIN_READING_TOKENS:
                    parts.append(small(t))
                    eff_units += _text_units(t) * 0.68
                else:
                    # 読みの括弧（(おこりんぼう)等）は小さい文字、
                    # (古)(壽)等の漢字一字は牛名の一部として同サイズ
                    for seg in re.split(r"([(（][ぁ-んァ-ヶー〜]+[)）])", t):
                        if not seg:
                            continue
                        if re.fullmatch(r"[(（][ぁ-んァ-ヶー〜]+[)）]", seg):
                            parts.append(small(seg))
                            eff_units += _text_units(seg) * 0.68
                        else:
                            parts.append(esc(seg))
                            eff_units += _text_units(seg)
            eff_units += 0.35 * max(len(ntokens) - 1, 0)
        # 牛名は気持ち大きく（ゆぴ指定 2026-12-12）。横幅のvw係数は
        # 変えないので長い牛名がはみ出すことはなく、上限pxと
        # 高さ予算の係数だけを少し上げる
        style = _vw_font_style(max(eff_units, 1.0), col_vw, 21.5,
                               height_frac=0.345)
        lines.append(
            f'<span class="bull-name" style="{style}">'
            f'{" ".join(parts)}</span>')
    # 戦績・牛主の行：戦績／デビュー・祝／元名／注記／牛主をそれぞれ
    # 折り返し単位（inline-block）にする。短ければ1行、長ければ
    # 戦績と牛主の境目で改行し、牛主名の途中では切れない（ゆぴ指定）。
    chunks = []  # (html, plain)
    # 戦歴へのリンクは戦績表記に貼る。戦績が無ければ元名部分に貼る
    record = re.sub(r"^【|】$", "", (cell["record"] or "").strip())
    if record:
        if cell["bull_id"] and not ov.get("no_record_link"):
            chunks.append((
                f'<a class="record-link" href="../bulls/{esc(cell["bull_id"])}.html">'
                f'{esc(record)}</a>', record))
        else:
            chunks.append((f'<span class="record-link">{esc(record)}</span>', record))
    # 単位が長すぎて1行に入らない場合だけ、区切りの位置でさらに分ける。
    # 分けすぎると3行になってしまうため、通常は牛主全体を1単位にする
    split_limit = (col_vw * 3.75) / 8.5

    def add_chunks(text, cls):
        pieces = _split_chunks(text) if _text_units(text) > split_limit else [text]
        for piece in pieces:
            chunks.append((f'<span class="{cls}">{esc(piece)}</span>', piece))

    debut_text = cell.get("debut_label") or ("デビュー戦" if cell["debut"] else "")
    if ov.get("note_before_debut"):
        add_chunks(ov["note_before_debut"], "cell-note")
    celebration = cell.get("celebration")
    if debut_text or celebration:
        debut_plain = " ".join(x for x in (debut_text, celebration) if x)
        add_chunks(debut_plain, "debut")
    if cell["owner"] and not ov.get("debut_after_owner"):
        add_chunks(cell["owner"], "owner")
    if ov.get("debut_after_owner") and debut_text:
        chunks = [c for c in chunks if c[1] != debut_text]
        if cell["owner"]:
            add_chunks(cell["owner"], "owner")
        add_chunks(debut_text, "debut")
    if cell["note"] and not celebration:
        add_chunks(cell["note"], "cell-note")
    if ov.get("tail"):
        add_chunks(ov["tail"], "cell-note")
    # 元名は現行サイト通り戦績・牛主の後ろに置く
    # （例：沖縄含む3勝1敗（牛主：大勝同志会）元 新垣ミィーズ）
    former_text = ov.get("former") or cell["former"]
    if former_text:
        if not record and cell["bull_id"] and not ov.get("no_record_link"):
            chunks.append((
                f'<a class="former-name record-link" href="../bulls/{esc(cell["bull_id"])}.html">'
                f'{esc(former_text)}</a>', former_text))
        else:
            add_chunks(former_text, "former-name")
    if chunks:
        total_units = sum(_text_units(p) for _, p in chunks)
        longest_units = max(_text_units(p) for _, p in chunks)
        # 1画面表示のため、375px幅で7px以上を保って1行に収まる長さなら
        # 少し縮めて1行に。それより長い行は無理に小さくせず、境目で
        # 改行する前提で一番長い単位が収まるサイズにする（上限11px）
        one_line_limit = (col_vw * 3.75) / 7.0
        denom = total_units if total_units <= one_line_limit else longest_units
        style = _vw_font_style(denom, col_vw, 11, height_frac=0.18)
        inner = "".join(
            f'<span class="sub-chunk">{html}</span>' for html, _ in chunks)
        lines.append(f'<span class="cell-sub" style="{style}">{inner}</span>')
    return "".join(lines)


def side_td(cell, col_vw=COL_VW_PROGRAM_SIDE, side="east"):
    """東・西セル。勝ち○は番付列の対戦タイムの隣に出す（ゆぴ指定）。
    地区は両端に寄せるため東／西を渡す。"""
    return (f'<td class="side-cell">'
            f'{render_program_cell(cell, col_vw, side)}</td>')


def banzuke_html(banzuke, col_vw=COL_VW_BANZUKE_PROGRAM, has_time=False):
    """番付は現行サイトと同じく空白の位置で改行する（全島一／王者決定戦 等）。
    各行が収まるよう長さと画面幅から決定的に文字サイズを決める。
    スペシャルマッチのような長い番付も現行サイト通り1行にし、番付の文字だけ小さくする。
    牛名など他の文字サイズには一切影響させない（ゆぴ指定 2026-12-12）。"""
    parts = [p for p in (banzuke or "").split(" ") if p]
    if not parts:
        return ""
    units = max(_text_units(p) for p in parts)
    # 番付の文字サイズはプログラム／結果で同一にする（ベースは
    # プログラムの形。結果との違いは対戦タイム＋○だけ。ゆぴ指定）
    # 改行は空白位置のみ（現行サイト通り）。長い行は番付の文字だけを
    # 小さくして1行に収め、牛名等のサイズ計算には触れない。
    frac = {1: 0.34, 2: 0.27}.get(len(parts), 0.20)
    style = _vw_font_style(units, col_vw, 16, height_frac=frac)
    inner = "".join(
        f'<span class="banzuke-part">{esc(p)}</span>' for p in parts)
    return f'<span class="banzuke-text" style="{style}">{inner}</span>'


def notes_row(notes, colspan):
    """「優勝旗返納／…」等の行は表の最後に全列またがりで入れる（現行サイトと同じ）。"""
    if not notes:
        return ""
    rows = "".join(
        f'<tr class="notes-row"><td colspan="{colspan}">{esc(n)}</td></tr>'
        for n in notes)
    return f"<tfoot>{rows}</tfoot>"


def tournament_breadcrumb(date_key, title):
    y, mo, _d = date_key
    return [f"{y}年闘牛大会", f"{y}年{mo}月場所", title]


def build_program_pages(programs, by_date, tournaments):
    """プログラム個別ページを <YYYYMMDD>program/index.html に生成する（現行サイトと同じURL・構成）。"""
    published_by_date = {t["date_key"]: t["published"] for t in tournaments
                         if t["kind"] == "プログラム" and t["date_key"]}
    generated = set()
    nav_dates = []
    nav_titles = {}
    for p in programs:
        if p.get("error") or not p["matches"]:
            continue
        dk = (int(p["date"][:4]), int(p["date"][4:6]), int(p["date"][6:8]))
        nav_dates.append(dk)
        nav_titles[dk] = p.get("title", "")
    for p in programs:
        if p.get("error") or not p["matches"]:
            continue
        date_key = (int(p["date"][:4]), int(p["date"][4:6]), int(p["date"][6:8]))
        generated.add(date_key)
        meta_html = "\n".join(f'<p class="program-meta">{esc(line)}</p>'
                              for line in p["meta"])
        trs = []
        for pm_no, m in enumerate(p["matches"], start=1):
            # プログラムには対戦タイムも○も出さない（ゆぴ指定）。
            # 取り消し試合だけ、番付の下に「取り消し」と書く（○なし）
            cancel_html = ""
            if cancelled_reason(date_key=date_key, no=pm_no):
                cancel_html = time_line_html(
                    "取り消し", False, False, COL_VW_BANZUKE_RESULT)
            trs.append(
                f'<tr>{side_td(m["east"], side="east")}'
                f'<td class="banzuke">{banzuke_html(m["banzuke"], has_time=bool(cancel_html))}{cancel_html}</td>'
                f'{side_td(m["west"], side="west")}</tr>')
        notes_html = notes_row(p["notes"], 3)
        programs_by_date = {}
        for prog in programs:
            if prog.get("date") and len(prog["date"]) == 8:
                dk = (int(prog["date"][:4]), int(prog["date"][4:6]), int(prog["date"][6:8]))
                programs_by_date[dk] = prog
        basho_html = basho_table_html(date_key, tournaments, programs_by_date, by_date, current_kind="program")
        published = published_by_date.get(date_key, "")
        pub_html = (f'<p class="published">◷ {esc(published.replace("-", "."))}</p>'
                    if published else "")
        screen_vars = tournament_screen_vars(
            p["title"], p["meta"], len(trs), len(p["notes"]))
        body = f"""
<h1>{esc(p['title'])}</h1>
{pub_html}
{meta_html}
<div class="table-wrap tournament-table-wrap" {screen_vars}><table class="program-table">
<thead><tr><th class="th-east">東方</th><th class="th-banzuke">番付</th><th class="th-west">西方</th></tr></thead>
<tbody>
{chr(10).join(trs)}
</tbody>
{notes_html}
</table></div>
{basho_html}
{tournament_nav_html(date_key, nav_dates, nav_titles)}
"""
        out = DIST / f"{p['date']}program"
        out.mkdir(parents=True, exist_ok=True)
        (out / "index.html").write_text(
            page(p["title"], body, depth=1, active="tournaments",
                 breadcrumb=tournament_breadcrumb(date_key, p["title"]),
                 body_class="tournament-page"), encoding="utf-8")
    return generated


REKIDAI_CLASSES = [
    ("zentoitirekidai", "徳之島全島一歴代王者"),
    ("tyuryokyurekidai", "徳之島中量級歴代王者"),
    ("keiryokyurekidai", "徳之島軽量級歴代王者"),
    ("minirekidai", "徳之島ミニ軽量級歴代王者"),
]


REKIDAI_SHORT = {
    "zentoitirekidai": "全島一",
    "tyuryokyurekidai": "中量級",
    "keiryokyurekidai": "軽量級",
    "minirekidai": "ミニ軽量級",
}


def rekidai_tabs(current=""):
    """歴代王者の階級タイル（項目の下に項目っぽく並べる）。"""
    return ('<nav class="menu-tiles rekidai-tabs" aria-label="歴代王者の階級">'
            + "".join(
                f'<a href="{slug}.html"'
                f'{" class=\"active\" aria-current=\"page\"" if slug == current else ""}>'
                f'{REKIDAI_SHORT[slug]}</a>'
                for slug, _title in REKIDAI_CLASSES)
            + "</nav>")


def build_rekidai(program_dates=()):
    """徳之島闘牛歴代王者。現行サイトの階級別4ページの内容を
    data/rekidai/*.txt に移行し、新サイト内で表示する（ゆぴ指定：内容は同じで）。
    データ形式：1行1試合「No|チャンピオン名|対戦相手|対戦タイム|日付|場所|備考」、
    「# 」ページタイトル、「## 」見出し、「>」説明文、「!」末尾の注記。"""
    links = "\n".join(
        f'<a class="dark-row" href="{slug}.html">'
        f'<span class="dark-row-main">{esc(title)}</span>'
        f'<span class="dark-row-date">›</span></a>'
        for slug, title in REKIDAI_CLASSES)
    # 最初のページは項目（メニュー）あり・階級タイルなし（ゆぴ指定 2026-12-12。
    # 階級への導線は下の一覧で残す。各階級ページの階級タイルはそのまま）
    body = f"""
<h1>徳之島闘牛歴代王者</h1>
<p class="lead">歴代王者を階級別にまとめたページです。見たい階級を選んでください。</p>
{links}
"""
    (DIST / "rekidai.html").write_text(
        page("徳之島闘牛歴代王者", body, active="rekidai",
             breadcrumb=["徳之島闘牛歴代王者"]), encoding="utf-8")

    for slug, title in REKIDAI_CLASSES:
        lines = (DATA_DIR / "rekidai" / f"{slug}.txt").read_text(
            encoding="utf-8").splitlines()
        parts = [rekidai_tabs(slug), f"<h1>{esc(title)}</h1>"]
        rows = []

        def flush_table():
            if not rows:
                return
            trs = []
            for cells in rows:
                no, champ, opp, time_, date, place, note = (cells + [""] * 7)[:7]
                # 日付：新サイト内にプログラムページがある日付はリンク（ゆぴ指定）
                date_html = esc(date)
                dm = re.match(r"(令和|平成|昭和)(\d+)年(\d+)月(\d+)日", date or "")
                if dm:
                    era_base = {"令和": 2018, "平成": 1988, "昭和": 1925}[dm.group(1)]
                    dk = (era_base + int(dm.group(2)),
                          int(dm.group(3)), int(dm.group(4)))
                    if dk in program_dates:
                        date_html = (f'<a href="{program_href(dk)}">'
                                     f'{esc(date)}</a>')
                trs.append(
                    f'<tr><td class="rekidai-no">{esc(no)}</td>'
                    f'<td class="rekidai-champ">{esc(champ)}</td>'
                    f'<td class="rekidai-opp">{esc(opp)}</td><td class="rekidai-time">{esc(time_)}</td>'
                    f'<td class="rekidai-date">{date_html}</td>'
                    f'<td class="rekidai-place">{esc(place)}</td>'
                    f'<td class="rekidai-note">{esc(note)}</td></tr>')
            parts.append(
                '<div class="table-wrap rekidai-wrap"><table class="rekidai-table"><thead><tr>'
                '<th>No.</th><th>チャンピオン名</th><th>対戦相手</th>'
                '<th>対戦タイム</th><th>日付</th><th>場所</th><th>備考</th>'
                f'</tr></thead><tbody>{"".join(trs)}</tbody></table></div>')
            rows.clear()

        for line in lines:
            line = line.rstrip("\n")
            if not line.strip() or line.startswith("# "):
                continue
            if line.startswith("## "):
                flush_table()
                parts.append(f'<h2 class="section-title">{esc(line[3:].strip())}</h2>')
            elif line.startswith(">"):
                flush_table()
                parts.append(f'<p class="lead">{esc(line[1:].strip())}</p>')
            elif line.startswith("!"):
                flush_table()
                parts.append(f'<p class="note">{esc(line[1:].strip())}</p>')
            elif "|" in line:
                rows.append([c.strip() for c in line.split("|")])
        flush_table()
        (DIST / f"{slug}.html").write_text(
            page(title, "\n".join(parts), active="rekidai",
                 breadcrumb=["徳之島闘牛歴代王者", title]), encoding="utf-8")


# ---------------------------------------------------------------- AI予想
AI_INDOOR_VENUES = {"なくさみ館", "石川多目的ドーム", "わいど〜む あまぎ"}


def _time_secs(s):
    m = re.match(r"^(\d+)分(\d+)秒$", (s or "").strip())
    return int(m.group(1)) * 60 + int(m.group(2)) if m else None


def _fmt_secs(sec):
    return f"{int(sec) // 60}分{int(sec) % 60:02d}秒"


def _elo_update(ra, rb, score, pa, forfeit=False):
    """ELOレーティング更新（初期1500、通常K=32）。

    不戦勝（対戦タイム「不戦勝」）は、対戦していない勝ち側の上昇を
    半分（K=16相当）にし、負け側の下降は通常（K=32相当）にする
    （2026-12-12 ゆぴ決定）。
    score はA側のスコア（勝ち1.0／引き分け0.5。データ上、勝者は常にA側）。
    戻り値は更新後の (ra, rb)。
    """
    ka = kb = 32
    if forfeit:
        if score > 0.5:
            ka = 16
        elif score < 0.5:
            kb = 16
    return (ra + ka * (score - pa),
            rb + kb * ((1 - score) - (1 - pa)))


def build_ai_yosou(bulls, matches, programs_by_date):
    """AI予想の試作ページ（ai-yosou.html）。有料会員向け機能の試作で、
    メニューには入れず直接URLで見てもらう形（2026-12-12）。
    勝率％はELO（初期1500、K=32、全試合）で計算し、計量がある
    タイトルマッチだけ体重差の小さい補正（ELO差＋体重差×1）を入れる。
    会場適性・タイプ・長期戦等の知識材料は、バックテストで的中率が
    上がらなかったため数字には入れず、根拠表示にだけ使う
    （elo-backtest/knowledge-report.md）。「平成○○年生」は牛主の年
    なので年齢には使わない。"""
    bull_by_id = {b["id"]: b for b in bulls}
    bull_index = _bull_name_index(bulls)

    # ELO計算（同日の試合はその日の開始時点のレーティングで予測・更新。
    # バックテストと同じ方式）
    rating = defaultdict(lambda: 1500.0)
    hist = defaultdict(list)  # id -> [(date_key, 結果, 相手ID, 秒, 場所, 相手名)]
    ordered = sorted([m for m in matches if m["date_key"]],
                     key=lambda m: (m["date_key"], m["place"]))
    # 過去大会のAI予想結果は、大会前のレーティングで再現する
    # （結果が入った後の値で予想し直さない。ゆぴ希望 2027-01-01）
    rating_before = {}
    i = 0
    while i < len(ordered):
        j = i
        while j < len(ordered) and ordered[j]["date_key"] == ordered[i]["date_key"]:
            j += 1
        rating_before[ordered[i]["date_key"]] = dict(rating)
        pending = []
        for m in ordered[i:j]:
            ka = ("id:" + m["a_id"]) if m["a_id"] else ("name:" + m["a_name"])
            kb = ("id:" + m["b_id"]) if m["b_id"] else ("name:" + m["b_name"])
            ra, rb = rating[ka], rating[kb]
            pa = 1 / (1 + 10 ** (-(ra - rb) / 400))
            pending.append((m, ka, kb, ra, rb, pa))
        for m, ka, kb, ra, rb, pa in pending:
            score = 1.0 if m["winner"] == "A" else 0.5
            sec = _time_secs(m["time"])
            rating[ka], rating[kb] = _elo_update(
                ra, rb, score, pa, forfeit=(m["time"] == "不戦勝"))
            for side, opp in (("a", "b"), ("b", "a")):
                bid = m[f"{side}_id"]
                if bid not in bull_by_id:
                    continue
                if m["winner"] == "引き分け":
                    result = "分"
                elif (m["winner"] == "A") == (side == "a"):
                    result = "勝"
                else:
                    result = "敗"
                # 末尾は試合前（同日はその日の開始時点）の相手の
                # レーティング。対戦相手の平均は当時の値で出す
                # （ゆぴ指定 2027-01-02）
                pre_opp = rb if side == "a" else ra
                hist[bid].append((m["date_key"], result, m[f"{opp}_id"],
                                  sec, m["place"], m[f"{opp}_name"], m["time"],
                                  pre_opp))
        i = j
    for rows in hist.values():
        rows.sort(key=lambda x: x[0])

    def stats(bid, before_date=None):
        rows = hist.get(bid, []) if bid else []
        if before_date:
            rows = [r for r in rows if r[0] < before_date]
        rating_map = rating_before.get(before_date, rating) if before_date else rating
        wins = sum(1 for r in rows if r[1] == "勝")
        losses = sum(1 for r in rows if r[1] == "敗")
        draws = sum(1 for r in rows if r[1] == "分")
        streak = 0
        for r in reversed(rows):
            if r[1] == "勝":
                streak += 1
            else:
                break
        win_times = [r[3] for r in rows if r[1] == "勝" and r[3]]
        avg_win_t = sum(win_times) / len(win_times) if len(win_times) >= 2 else None
        long_rows = [r for r in rows if r[3] and r[3] >= 600]
        indoor_rows = [r for r in rows if r[4] in AI_INDOOR_VENUES]
        opp_ratings = [r[7] for r in rows if r[2]]  # 戦った当時の相手の値
        return {
            "n": len(rows), "wins": wins, "losses": losses, "draws": draws,
            "streak": streak, "avg_win_t": avg_win_t,
            "long_w": sum(1 for r in long_rows if r[1] == "勝"),
            "long_l": sum(1 for r in long_rows if r[1] == "敗"),
            "indoor_w": sum(1 for r in indoor_rows if r[1] == "勝"),
            "indoor_l": sum(1 for r in indoor_rows if r[1] == "敗"),
            "indoor_n": len(indoor_rows),
            "opp_avg": (sum(opp_ratings) / len(opp_ratings)
                        if opp_ratings else None),
            "rating": rating_map.get("id:" + bid, 1500.0) if bid else 1500.0,
        }

    def type_label(st):
        if st["avg_win_t"] is None:
            return ""
        if st["avg_win_t"] <= 180:
            return "速攻型"
        if st["avg_win_t"] >= 600:
            return "持久型"
        return ""

    weighin = {}
    weighin_path = DATA_DIR / "weighin.json"
    if weighin_path.exists():
        weighin = json.loads(weighin_path.read_text(encoding="utf-8")).get("matches", {})

    # 過去のAI予想結果も残す（ゆぴ希望 2027-01-01）。並びは予想ページと
    # 同じく、開催予定（近い順）→過去分（新しい順）。最初は次の大会を表示
    now = _now_jst()
    all_t = []
    for fname in ("upcoming.json", "vote_archive.json"):
        path = DATA_DIR / fname
        if path.exists():
            all_t += json.loads(path.read_text(encoding="utf-8")).get("tournaments", [])
    def _is_past(t):
        dl = _deadline_of(t)
        return bool(dl and now >= dl)
    future_t = sorted((t for t in all_t if not _is_past(t)), key=lambda t: t["date"])
    past_t = sorted((t for t in all_t if _is_past(t)), key=lambda t: t["date"], reverse=True)
    tournaments = [(t, False) for t in future_t] + [(t, True) for t in past_t]

    # 過去分の実際の勝者（戦歴データと日付＋牛ID／名前で照合）
    by_date = {}
    for m in matches:
        if m["date_key"]:
            by_date.setdefault(m["date_key"], []).append(m)
    def actual_winner(t, m, east_id, west_id):
        if m.get("cancelled") or cancelled_reason(m.get("match_key")):
            return "cancelled"
        if m.get("winner") in ("east", "west", "draw"):
            return m["winner"]
        dk = tuple(int(x) for x in t["date"].split("-"))
        east, west = _norm_name(m["east"]), _norm_name(m["west"])
        for r in by_date.get(dk, []):
            ids_match = (east_id and west_id and r["a_id"] and r["b_id"]
                         and {str(east_id), str(west_id)} == {str(r["a_id"]), str(r["b_id"])})
            names_match = {_norm_name(r["a_name"]), _norm_name(r["b_name"])} == {east, west}
            if not (ids_match or names_match):
                continue
            if r["winner"] == "引き分け":
                return "draw"
            east_is_a = (east_id and str(east_id) == str(r["a_id"])) or east == _norm_name(r["a_name"])
            return "east" if (r["winner"] == "A") == bool(east_is_a) else "west"
        return None

    sections = []
    date_buttons = []
    total = 0
    for idx, (t, past_flag) in enumerate(tournaments):
        y, mo, d = (int(x) for x in t["date"].split("-"))
        dk = (y, mo, d)
        weekday = "月火水木金土日"[datetime.date(*dk).weekday()]
        # 大会切り替えは予想ページと同じ日付ボタン・横並び1行
        # （ゆぴ希望 2027-01-01）。過去分は「結果」表示で区別する
        label = f"{y}年{mo}月{d}日 {esc(t['title'])}"
        sub = "結果" if past_flag else f"{weekday}曜"
        date_buttons.append(
            f'<button type="button" class="vote-date-btn'
            f'{" is-active" if idx == 0 else ""}'
            f'{" is-past" if past_flag else ""}"'
            f' data-target="ai-t-{idx}"'
            f' aria-pressed="{"true" if idx == 0 else "false"}"'
            f' aria-label="{label}" title="{label}">'
            f'<span class="vote-date-main">{mo}/{d}</span>'
            f'<span class="vote-date-sub">{sub}</span></button>')
        prog = programs_by_date.get(dk) or {}
        venue = ""
        for line in prog.get("meta", []):
            if "場" in line and "所" in line:
                venue = re.sub(r"^場\s*所：", "", line).strip()
        cards = []
        hit_n = hit_total = 0
        for match_idx, m in enumerate(t.get("matches", [])):
            if not past_flag:
                total += 1
            sides = {}
            for side in ("east", "west"):
                name = m.get(side, "")
                bid = _resolve_vote_name(bull_index, name)
                if bid not in bull_by_id:
                    bid = ""
                sides[side] = {
                    "name": name, "bid": bid,
                    "st": stats(bid, dk if past_flag else None),
                    "title": program_title_label(
                        programs_by_date, dk, match_idx, m, side)}
            east, west = sides["east"], sides["west"]
            elo_diff = east["st"]["rating"] - west["st"]["rating"]
            wi = weighin.get(m["match_key"])
            weight_diff = (wi["east_kg"] - wi["west_kg"]) if wi else 0
            # 計量がある試合だけ体重差の小さい補正（検証済み範囲）
            adj_diff = elo_diff + weight_diff * 1.0
            p_east = 1 / (1 + 10 ** (-adj_diff / 400))
            pct_east = round(p_east * 100)
            pct_west = 100 - pct_east
            if pct_east > pct_west:
                verdict = f"AI予想：{east['name']} 有利"
            elif pct_west > pct_east:
                verdict = f"AI予想：{west['name']} 有利"
            else:
                verdict = "AI予想：五分五分"

            reasons = []
            # 計量（タイトルマッチのみ）
            if wi:
                heavier = (east if weight_diff > 0 else west)["name"]
                reasons.append(
                    f"計量では{east['name']}{wi['east_kg']}kg、"
                    f"{west['name']}{wi['west_kg']}kg。"
                    f"体重差{abs(weight_diff)}kgで{heavier}がやや有利"
                    f"（過去のタイトルマッチでは重い方が21戦中15勝）")
            # 再戦の相性
            if east["bid"] and west["bid"]:
                past = [r for r in hist.get(east["bid"], [])
                        if r[2] == west["bid"]
                        and (not past_flag or r[0] < dk)]
                if past:
                    ew = sum(1 for r in past if r[1] == "勝")
                    ww = sum(1 for r in past if r[1] == "敗")
                    last = past[-1]
                    last_winner = (east["name"] if last[1] == "勝"
                                   else west["name"] if last[1] == "敗" else "引き分け")
                    reasons.append(
                        f"過去の対戦は{len(past)}回で{east['name']}{ew}勝・"
                        f"{west['name']}{ww}勝。前回は{last_winner}"
                        + (f"が{last[6]}で勝利" if last[1] != "分" and last[6] else ""))
            # 連勝
            for s in (east, west):
                if s["st"]["streak"] >= 3:
                    reasons.append(
                        f"{s['name']}は{s['st']['streak']}連勝中"
                        f"（通算{s['st']['wins']}勝{s['st']['losses']}敗"
                        f"{s['st']['draws']}分）")
            # レーティング・通算成績
            if east["st"]["n"] or west["st"]["n"]:
                def rating_text(s):
                    if not s["st"]["n"]:
                        return f"{s['name']}は戦歴データなし"
                    return (f"{s['name']}{s['st']['rating']:.0f}"
                            f"（{s['st']['wins']}勝{s['st']['losses']}敗"
                            f"{s['st']['draws']}分）")
                reasons.append(
                    f"レーティングは{rating_text(east)}、{rating_text(west)}")
            # 相手の強さ
            ea, wa = east["st"]["opp_avg"], west["st"]["opp_avg"]
            if ea and wa and abs(ea - wa) >= 25:
                stronger = east if ea > wa else west
                reasons.append(
                    f"{stronger['name']}は過去に強い相手と戦ってきた"
                    f"（対戦相手の平均レーティング{max(ea, wa):.0f}・当時の値）")
            # タイプ相性
            et, wt = type_label(east["st"]), type_label(west["st"])
            if et and wt and et != wt:
                reasons.append(
                    f"{east['name']}は勝ち試合の平均"
                    f"{_fmt_secs(east['st']['avg_win_t'])}の{et}、"
                    f"{west['name']}は平均"
                    f"{_fmt_secs(west['st']['avg_win_t'])}の{wt}。"
                    f"速攻を受け止めて持久戦に持ち込めるかが鍵")
            elif et or wt:
                s, label = (east, et) if et else (west, wt)
                reasons.append(
                    f"{s['name']}は勝ち試合の平均"
                    f"{_fmt_secs(s['st']['avg_win_t'])}の{label}")
            # 長期戦
            for s in (east, west):
                if s["st"]["long_w"] >= 2 and s["st"]["long_w"] > s["st"]["long_l"]:
                    reasons.append(
                        f"{s['name']}は10分超の長期戦で"
                        f"{s['st']['long_w']}勝{s['st']['long_l']}敗と粘りに定評")
                    break
            # 会場適性（屋内開催で、屋内成績に差がある場合だけ）
            if venue in AI_INDOOR_VENUES:
                for s, other in ((east, west), (west, east)):
                    st, ot = s["st"], other["st"]
                    if (st["indoor_n"] >= 3 and st["indoor_w"] > st["indoor_l"]
                            and ot["indoor_n"] >= 3
                            and ot["indoor_w"] <= ot["indoor_l"]):
                        reasons.append(
                            f"{venue}など屋内では{s['name']}が"
                            f"{st['indoor_w']}勝{st['indoor_l']}敗と好相性")
                        break
            # 戦歴データなし
            for s in (east, west):
                if not s["st"]["n"]:
                    reasons.append(
                        f"{s['name']}は戦歴データがないため、"
                        f"基準値1500で計算（未知数）")
            reasons = reasons[:4]
            if not reasons:
                reasons = ["両牛ともデータが少なく、互角の予想"]

            side_html = []
            for side, pct in (("east", pct_east), ("west", pct_west)):
                s = sides[side]
                name_html = (f'<a href="bulls/{esc(s["bid"])}.html">{esc(s["name"])}</a>'
                             if s["bid"] else esc(s["name"]))
                record = (f"{s['st']['wins']}勝{s['st']['losses']}敗"
                          f"{s['st']['draws']}分" if s["st"]["n"] else "戦歴データなし")
                fav = " ai-fav" if pct > 50 else ""
                side_html.append(f"""
<div class="ai-side ai-{side}{fav}">
{title_label_span(s["title"])}
<strong class="ai-name">{name_html}</strong>
<span class="ai-record">{esc(record)}・レーティング{s['st']['rating']:.0f}</span>
<span class="ai-pct">{pct}<small>%</small></span>
</div>""")
            reason_items = "".join(f"<li>{esc(r)}</li>" for r in reasons)
            result_html = ""
            if past_flag:
                aw = actual_winner(t, m, east["bid"], west["bid"])
                fav_side = "east" if pct_east > pct_west else "west" if pct_west > pct_east else ""
                if aw == "cancelled":
                    result_html = '<p class="ai-verdict">結果：取り消し</p>'
                elif aw == "draw":
                    result_html = '<p class="ai-verdict">結果：引き分け</p>'
                elif aw in ("east", "west"):
                    winner_name = east["name"] if aw == "east" else west["name"]
                    if fav_side:
                        hit_total += 1
                        if fav_side == aw:
                            hit_n += 1
                            mark = "　🎯 AI予想的中！"
                        else:
                            mark = "　AI予想は外れ…"
                    else:
                        mark = ""
                    result_html = (f'<p class="ai-verdict">結果：{esc(winner_name)} の勝ち'
                                   f'{mark}</p>')
                links_html = (
                    f'<a class="hm-card-link" href="{esc(program_href(dk))}">プログラムを見る</a>'
                    f'<a class="hm-card-link hm-card-vote" href="{esc(result_href(dk))}">結果ページを見る</a>')
            else:
                links_html = (
                    f'<a class="hm-card-link" href="{esc(program_href(dk))}">プログラムを見る</a>'
                    f'<a class="hm-card-link hm-card-vote" href="vote.html?match={esc(m["match_key"])}#vote-m-{esc(m["match_key"])}">自分の予想を投票する</a>')
            # 対戦後のAI予想は対戦前のまま固定する（ゆぴ指定 2027-01-02）。
            # live-elo.js が data-ai-date／data-ai-past を見て、
            # 大会当日以降のカードを速報差し込みで予想し直さない
            cards.append(f"""
<article class="ai-card" data-ai-date="{t['date']}"{' data-ai-past="1"' if past_flag else ''}>
<p class="ai-banzuke">{esc(m.get('banzuke') or '対戦')}</p>
<div class="ai-grid">{side_html[0]}<span class="ai-vs">VS</span>{side_html[1]}</div>
<div class="ai-bar" role="img" aria-label="勝率 東方{pct_east}% 西方{pct_west}%">
<span class="ai-bar-east" style="width:{pct_east}%"></span>
</div>
<p class="ai-verdict">{esc(verdict)}</p>
{result_html}
<ul class="ai-reasons">{reason_items}</ul>
<div class="hm-card-links">
{links_html}
</div>
</article>""")
        past_note = ""
        if past_flag:
            past_note = ('<p class="ai-note">過去のAI予想結果'
                         '（予想は大会前のレーティングで計算しています）'
                         + (f'　AI予想 {hit_total}試合中{hit_n}試合的中' if hit_total else '')
                         + '</p>')
        sections.append(f"""
<section class="ai-tournament" id="ai-t-{idx}"{' hidden' if idx else ''}>
<h2 class="section-title">{mo}月{d}日（{weekday}）{esc(t['title'])}</h2>
{past_note}
{''.join(cards)}
</section>""")

    # 大会切り替えボタンは予想ページと同じく上下両方に置き、連動させる
    def select_box(extra_class=""):
        return (
            f'<div class="vote-select-box{extra_class}">'
            '<p class="vote-select-label">'
            '📅 AI予想を見る大会を選ぶ</p>'
            '<p class="vote-select-hint">日付をタップして大会を切り替えられます（過去の大会のAI予想結果も見られます）</p>'
            '<div class="vote-date-row" role="group" aria-label="AI予想を見る大会を選ぶ">'
            + "".join(date_buttons) + "</div></div>")

    select_html = ""
    if sections:
        select_html = (
            select_box()
            + '<script>(function(){function init(){'
            'var btns=document.querySelectorAll(".vote-date-btn");'
            'function show(id,clicked){document.querySelectorAll(".ai-tournament").forEach(function(sec){'
            'sec.hidden = sec.id !== id;});'
            'btns.forEach(function(btn){var on=btn.getAttribute("data-target")===id;'
            'btn.classList.toggle("is-active",on);'
            'btn.setAttribute("aria-pressed",on?"true":"false");'
            'if(on){var row=btn.parentElement;'
            'row.scrollLeft=btn.offsetLeft-row.clientWidth/2+btn.clientWidth/2;}});'
            'if(clicked&&clicked.closest(".vote-select-box-bottom")){'
            'var sec=document.getElementById(id);'
            'if(sec)sec.scrollIntoView({behavior:"smooth",block:"start"});}}'
            'btns.forEach(function(btn){btn.addEventListener("click",function(){'
            'show(btn.getAttribute("data-target"),btn);});});'
            '}'
            'if(document.readyState==="loading")'
            'document.addEventListener("DOMContentLoaded",init);else init();'
            '})();</script>')

    body = f"""
<section class="hero hm-hero">
<div class="hero-shade"></div>
<div class="hero-in">
<p class="hero-kicker">AI PREDICTION</p>
<h1 class="hero-title">AI予想</h1>
<p class="hero-when">{'全' + str(total) + '試合の勝率と根拠' if total else '次の大会のプログラム公開をお待ちください'}</p>
</div>
</section>
<div class="ai-accuracy">
<strong>AI予想の的中率の実績</strong>
<p>過去の試合で検証した結果、両牛に戦歴がある256試合で的中率62%、2026年は124試合中71試合的中（57%）でした。闘牛は番狂わせも多いので、あくまで予想の材料として見てください。</p>
<p>勝率は戦歴データ{len(matches)}試合から計算したレーティングで出しています。計量があるタイトルマッチだけ、体重差も少し加味しています。連勝・タイプ・会場適性などは根拠表示に使っています。</p>
<p>※レーティングは、あくまで現在把握できている戦歴のみで判断しています。沖縄など島外での試合や、移籍前後などで確認できていない戦歴は含まれていないため、実際の強さとずれる場合があります。</p>
</div>
{select_html}
{''.join(sections) if sections else '<div class="ai-accuracy"><p>現在、予想対象の大会はありません。次の大会のプログラムが公開されたら、ここにAI予想が出ます。</p></div>'}
{select_box(" vote-select-box-bottom") if sections else ''}
<p class="ai-note">※戦歴データがない牛は基準値1500で計算しています。予想は的中を保証するものではありません。</p>
"""
    (DIST / "ai-yosou.html").write_text(
        page("AI予想", body, active="paid-ai",
             breadcrumb=["AI予想"], body_class="ai-page",
             extra_head_scripts=["billing-config.js", "paid-gate.js"],
             extra_scripts=["vote-meta.js", "live-elo.js"]),
        encoding="utf-8")


def _elo_entries(bulls, matches):
    """ELOレーティングと通算成績を牛ごとに集計する。
    build_ai_yosou と同じ方式（初期1500、K=32、同日の試合はその日の
    開始時点のレーティングで更新）。戻り値は (entries, pairs)。
    entries は戦歴データがある牛だけをレーティング順に並べたもの、
    pairs は両牛とも戦歴ページがある直接対戦の記録。"""
    bull_by_id = {b["id"]: b for b in bulls}
    rating = defaultdict(lambda: 1500.0)
    hist = defaultdict(list)  # id -> [(date_key, 結果, 相手ID, 秒, 場所, 相手名, タイム)]
    # 調子グラフ用：試合後のレーティング推移
    # id -> [(date_key, 結果, 相手ID, 相手名, タイム, 場所, 試合後レーティング)]
    rating_hist = defaultdict(list)
    ordered = sorted([m for m in matches if m["date_key"]],
                     key=lambda m: (m["date_key"], m["place"]))
    i = 0
    while i < len(ordered):
        j = i
        while j < len(ordered) and ordered[j]["date_key"] == ordered[i]["date_key"]:
            j += 1
        pending = []
        for m in ordered[i:j]:
            ka = ("id:" + m["a_id"]) if m["a_id"] else ("name:" + m["a_name"])
            kb = ("id:" + m["b_id"]) if m["b_id"] else ("name:" + m["b_name"])
            ra, rb = rating[ka], rating[kb]
            pa = 1 / (1 + 10 ** (-(ra - rb) / 400))
            pending.append((m, ka, kb, ra, rb, pa))
        for m, ka, kb, ra, rb, pa in pending:
            score = 1.0 if m["winner"] == "A" else 0.5
            sec = _time_secs(m["time"])
            rating[ka], rating[kb] = _elo_update(
                ra, rb, score, pa, forfeit=(m["time"] == "不戦勝"))
            for side, opp in (("a", "b"), ("b", "a")):
                bid = m[f"{side}_id"]
                if bid not in bull_by_id:
                    continue
                if m["winner"] == "引き分け":
                    result = "分"
                elif (m["winner"] == "A") == (side == "a"):
                    result = "勝"
                else:
                    result = "敗"
                # 末尾2つは試合前（同日はその日の開始時点）の
                # 自分・相手のレーティング（相性データの当時表示用）
                pre_self, pre_opp = (ra, rb) if side == "a" else (rb, ra)
                hist[bid].append((m["date_key"], result, m[f"{opp}_id"],
                                  sec, m["place"], m[f"{opp}_name"], m["time"],
                                  pre_self, pre_opp))
                rating_hist[bid].append(
                    (m["date_key"], result, m[f"{opp}_id"],
                     m[f"{opp}_name"], m["time"], m["place"],
                     rating["id:" + bid]))
        i = j

    entries = []
    for b in bulls:
        rows = sorted(hist.get(b["id"], []), key=lambda x: x[0])
        if not rows:
            continue
        streak = 0
        for r in reversed(rows):
            if r[1] == "勝":
                streak += 1
            else:
                break
        wins = sum(1 for r in rows if r[1] == "勝")
        losses = sum(1 for r in rows if r[1] == "敗")
        win_times = [r[3] for r in rows if r[1] == "勝" and r[3]]
        all_times = [r[3] for r in rows if r[3]]
        long_rows = [r for r in rows if r[3] and r[3] >= 600]
        indoor_rows = [r for r in rows if r[4] in AI_INDOOR_VENUES]
        opp_ratings = [r[8] for r in rows if r[2]]  # 戦った当時の相手の値
        entries.append({
            "id": b["id"], "name": b["name"], "former": b["former"],
            "rating": rating["id:" + b["id"]],
            "n": len(rows),
            "wins": wins,
            "losses": losses,
            "draws": sum(1 for r in rows if r[1] == "分"),
            "streak": streak,
            "win_rate": (wins / (wins + losses) * 100) if wins + losses else None,
            # 直近3試合の調子（2026-12-12ゆぴ指示）
            "recent": "".join(r[1] for r in rows[-3:]),
            "avg_win_t": (sum(win_times) / len(win_times)
                          if len(win_times) >= 2 else None),
            "avg_t": (sum(all_times) / len(all_times) if all_times else None),
            "max_t": (max(all_times) if all_times else None),
            "long_w": sum(1 for r in long_rows if r[1] == "勝"),
            "long_l": sum(1 for r in long_rows if r[1] == "敗"),
            "indoor_w": sum(1 for r in indoor_rows if r[1] == "勝"),
            "indoor_l": sum(1 for r in indoor_rows if r[1] == "敗"),
            "indoor_n": len(indoor_rows),
            "opp_avg": (sum(opp_ratings) / len(opp_ratings)
                        if opp_ratings else None),
            "hist": rows,
            "rating_hist": sorted(rating_hist.get(b["id"], []),
                                  key=lambda x: x[0]),
        })
    entries.sort(key=lambda e: (-e["rating"], -e["wins"], -e["n"], e["name"]))

    pairs = [[m["a_id"], m["b_id"], m["winner"], jp_date(m["date_key"]),
              m["time"]]
             for m in ordered
             if m["a_id"] in bull_by_id and m["b_id"] in bull_by_id]
    return entries, pairs


def build_elo_ranking(bulls, matches):
    """ELOランキングの試作ページ（elo-ranking.html）。有料会員向け
    機能の試作で、メニューには入れず直接URLで見てもらう形
    （2026-12-12）。"""
    entries, _ = _elo_entries(bulls, matches)
    no_data = len(bulls) - len(entries)
    no_data_note = (f"戦歴データがない牛{no_data}頭は対象外です。"
                    if no_data else "")

    rows = []
    for rank, e in enumerate(entries, 1):
        streak = (f'<span class="elo-streak">{e["streak"]}連勝中</span>'
                  if e["streak"] >= 3 else "")
        search_text = esc(e["name"] + " " + " ".join(e["former"]))
        rows.append(f"""
<a class="elo-row" href="choushi-graph.html?bull={esc(e['id'])}" data-search="{search_text}" aria-label="{esc(e['name'])}の調子グラフを見る">
<span class="elo-rank">{rank}</span>
<span class="elo-main"><strong>{esc(e['name'])}</strong><small>{e['wins']}勝{e['losses']}敗{e['draws']}分・{e['n']}試合</small></span>
{streak}
<span class="elo-rating">{e['rating']:.0f}</span>
</a>""")

    body = f"""
<section class="hero hm-hero">
<div class="hero-shade"></div>
<div class="hero-in">
<p class="hero-kicker">ELO RANKING</p>
<h1 class="hero-title">ELOランキング</h1>
<p class="hero-when">戦歴データ{len(matches)}試合から計算した強さの順位</p>
</div>
</section>
<div class="ai-accuracy">
<strong>レーティングの見方</strong>
<p>全ての牛が1500からスタートし、勝つと上がり、負けると下がります。強い相手に勝つほど大きく上がる計算で、過去の試合で検証したAI予想の的中率は、両牛に戦歴がある256試合で62%でした。あくまで参考程度の順位として見てください。</p>
<p>{no_data_note}牛名を押すと、その牛の調子グラフが見られます。</p>
<p>※このランキングは、あくまで現在把握できている戦歴のみで判断しています。沖縄など島外での試合や、移籍前後などで確認できていない戦歴は含まれていないため、実際の強さと順位がずれる場合があります。</p>
</div>
<div class="elo-search">
<input type="search" id="elo-search" placeholder="牛名で絞り込む（元名でもOK）" aria-label="牛名で絞り込む">
<p class="elo-count" id="elo-count">全{len(entries)}頭</p>
</div>
<div id="elo-list">{''.join(rows)}
</div>
<p class="ai-note">※レーティングは戦歴データの更新に合わせて変わります。</p>
{_paid_trial_links("elo-ranking.html")}
<script>
(function () {{
  var input = document.getElementById("elo-search");
  var rows = Array.prototype.slice.call(document.querySelectorAll(".elo-row"));
  var count = document.getElementById("elo-count");
  function norm(s) {{ return (s || "").replace(/[\\s　]+/g, ""); }}
  input.addEventListener("input", function () {{
    var q = norm(input.value);
    var shown = 0;
    rows.forEach(function (row) {{
      var hit = !q || norm(row.getAttribute("data-search")).indexOf(q) !== -1;
      row.style.display = hit ? "" : "none";
      if (hit) shown++;
    }});
    count.textContent = q ? shown + "頭が見つかりました" : "全" + rows.length + "頭";
  }});
}})();
</script>
"""
    (DIST / "elo-ranking.html").write_text(
        page("ELOランキング", body, active="paid-elo",
             breadcrumb=["ELOランキング"], body_class="ai-page",
             extra_head_scripts=["billing-config.js", "paid-gate.js"],
             extra_scripts=["vote-meta.js", "live-elo.js"]),
        encoding="utf-8")


def build_moshi_taisen(bulls, matches):
    """「もし対戦させたら」の試作ページ（moshi-taisen.html）。牛を2頭
    選ぶとELOから勝率％と根拠が出る。有料会員向け機能の試作で、
    メニューには入れず直接URLで見てもらう形（2026-12-12）。
    データはページ内に埋め込み、静的サイトのまま動かす。"""
    entries, pairs = _elo_entries(bulls, matches)
    data = {
        "bulls": [{
            "i": e["id"], "n": e["name"],
            "f": " ".join(e["former"]),
            "r": round(e["rating"]),
            "w": e["wins"], "l": e["losses"], "d": e["draws"],
            "g": e["n"], "s": e["streak"],
        } for e in entries],
        "pairs": pairs,
    }
    data_json = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")

    body = f"""
<section class="hero hm-hero">
<div class="hero-shade"></div>
<div class="hero-in">
<p class="hero-kicker">WHAT IF</p>
<h1 class="hero-title">もし対戦させたら</h1>
<p class="hero-when">気になる2頭を選ぶと、AIが勝率を出します</p>
</div>
</section>
<div class="ai-accuracy">
<strong>勝率の見方</strong>
<p>戦歴データ{len(matches)}試合から計算したレーティングで勝率を出しています。過去の試合で検証したAI予想の的中率は、両牛に戦歴がある256試合で62%でした。あくまで参考程度に楽しんでください。</p>
<p>※この勝率は、2頭が同じ階級だった場合を仮定し、現在把握できている戦歴などを加味して出した数字です。実際には階級が違う組み合わせでも数字は出ますが、例えば1トン級の牛と700kg級の牛のように体重が大きく違う場合は、そのまま実際の勝敗を表すものではありません。</p>
</div>
<div class="moshi-pickers">
<div class="moshi-picker">
<label for="moshi-input-0">1頭目</label>
<input type="search" id="moshi-input-0" placeholder="牛名で検索（元名でもOK）" autocomplete="off">
<div class="moshi-list" id="moshi-list-0" hidden></div>
</div>
<button type="button" class="moshi-swap" id="moshi-swap" aria-label="左右を入れ替える">⇄ 入れ替え</button>
<div class="moshi-picker">
<label for="moshi-input-1">2頭目</label>
<input type="search" id="moshi-input-1" placeholder="牛名で検索（元名でもOK）" autocomplete="off">
<div class="moshi-list" id="moshi-list-1" hidden></div>
</div>
</div>
<div id="moshi-result"></div>
<p class="ai-note">※予想は的中を保証するものではありません。</p>
{_paid_trial_links("moshi-taisen.html")}
<script>
var MOSHI = {data_json};
(function () {{
  var byId = {{}};
  MOSHI.bulls.forEach(function (b) {{ byId[b.i] = b; }});
  var sel = [MOSHI.bulls[0].i, MOSHI.bulls[1].i];
  var inputs = [document.getElementById("moshi-input-0"),
                document.getElementById("moshi-input-1")];
  var lists = [document.getElementById("moshi-list-0"),
               document.getElementById("moshi-list-1")];
  var result = document.getElementById("moshi-result");

  function norm(s) {{ return (s || "").replace(/[\\s　]+/g, ""); }}
  function esc(s) {{
    return String(s).replace(/[&<>"']/g, function (c) {{
      return {{"&": "&amp;", "<": "&lt;", ">": "&gt;",
               '"': "&quot;", "'": "&#39;"}}[c];
    }});
  }}
  function record(b) {{ return b.w + "勝" + b.l + "敗" + b.d + "分"; }}

  function renderList(side) {{
    var q = norm(inputs[side].value);
    var hits = MOSHI.bulls.filter(function (b) {{
      return !q || norm(b.n + " " + b.f).indexOf(q) !== -1;
    }}).slice(0, 30);
    if (!hits.length) {{
      lists[side].innerHTML = '<p class="moshi-none">見つかりませんでした</p>';
    }} else {{
      lists[side].innerHTML = hits.map(function (b) {{
        var other = b.i === sel[1 - side];
        return '<button type="button" class="moshi-item" data-id="' + b.i + '"'
          + (other ? " disabled" : "") + ">"
          + "<strong>" + esc(b.n) + "</strong>"
          + "<small>レーティング" + b.r + "・" + record(b)
          + (other ? "・もう一方で選択中" : "") + "</small></button>";
      }}).join("");
    }}
    lists[side].hidden = false;
  }}

  function renderResult() {{
    var a = byId[sel[0]], b = byId[sel[1]];
    var p = 1 / (1 + Math.pow(10, -(a.r - b.r) / 400));
    var pa = Math.round(p * 100), pb = 100 - pa;
    var verdict = pa > pb ? a.n + " 有利"
      : pb > pa ? b.n + " 有利" : "五分五分";
    var reasons = [];
    reasons.push("レーティングは" + a.n + a.r + "（" + record(a) + "）、"
      + b.n + b.r + "（" + record(b) + "）");
    [a, b].forEach(function (x) {{
      if (x.s >= 3) reasons.push(x.n + "は" + x.s + "連勝中");
    }});
    var past = MOSHI.pairs.filter(function (m) {{
      return (m[0] === a.i && m[1] === b.i)
        || (m[0] === b.i && m[1] === a.i);
    }});
    if (past.length) {{
      var aw = 0, bw = 0;
      past.forEach(function (m) {{
        if (m[2] === "引き分け") return;
        var winnerId = m[2] === "A" ? m[0] : m[1];
        if (winnerId === a.i) aw++; else bw++;
      }});
      var last = past[past.length - 1];
      var lastText = "引き分け";
      if (last[2] !== "引き分け") {{
        var lastWinner = (last[2] === "A" ? last[0] : last[1]) === a.i
          ? a.n : b.n;
        lastText = lastWinner + (last[4] ? "が" + last[4] + "で勝利" : "が勝利");
      }}
      reasons.push("過去の対戦は" + past.length + "回で" + a.n + aw + "勝・"
        + b.n + bw + "勝。前回（" + last[3] + "）は" + lastText);
    }} else {{
      reasons.push("過去の直接対戦はありません");
    }}
    function sideHtml(x, pct) {{
      return '<div class="ai-side' + (pct > 50 ? " ai-fav" : "") + '">'
        + '<strong class="ai-name"><a href="bulls/' + x.i + '.html">'
        + esc(x.n) + "</a></strong>"
        + '<span class="ai-record">' + record(x) + "・レーティング" + x.r
        + "</span>"
        + '<span class="ai-pct">' + pct + "<small>%</small></span></div>";
    }}
    result.innerHTML =
      '<article class="ai-card">'
      + '<p class="ai-banzuke">もし対戦させたら</p>'
      + '<div class="ai-grid">' + sideHtml(a, pa)
      + '<span class="ai-vs">VS</span>' + sideHtml(b, pb) + "</div>"
      + '<div class="ai-bar" role="img" aria-label="勝率 '
      + esc(a.n) + pa + "% " + esc(b.n) + pb + '%">'
      + '<span class="ai-bar-east" style="width:' + pa + '%"></span></div>'
      + '<p class="ai-verdict">AI予想：' + esc(verdict) + "</p>"
      + '<ul class="ai-reasons">'
      + reasons.map(function (r) {{ return "<li>" + esc(r) + "</li>"; }}).join("")
      + "</ul></article>";
  }}

  function syncInputs() {{
    inputs[0].value = byId[sel[0]].n;
    inputs[1].value = byId[sel[1]].n;
  }}

  [0, 1].forEach(function (side) {{
    inputs[side].addEventListener("focus", function () {{
      inputs[side].select();
      renderList(side);
    }});
    inputs[side].addEventListener("input", function () {{ renderList(side); }});
    lists[side].addEventListener("click", function (ev) {{
      var btn = ev.target.closest(".moshi-item");
      if (!btn || btn.disabled) return;
      sel[side] = btn.getAttribute("data-id");
      lists[side].hidden = true;
      syncInputs();
      renderResult();
    }});
  }});
  document.addEventListener("click", function (ev) {{
    [0, 1].forEach(function (side) {{
      if (!ev.target.closest(".moshi-picker")) lists[side].hidden = true;
    }});
  }});
  document.getElementById("moshi-swap").addEventListener("click", function () {{
    sel = [sel[1], sel[0]];
    syncInputs();
    renderResult();
  }});

  syncInputs();
  renderResult();
  window.__togyuLiveEloRerender = renderResult;
}})();
</script>
"""
    (DIST / "moshi-taisen.html").write_text(
        page("もし対戦させたら", body, active="paid-moshi",
             breadcrumb=["もし対戦させたら"], body_class="ai-page",
             extra_head_scripts=["billing-config.js", "paid-gate.js"],
             extra_scripts=["vote-meta.js", "live-elo.js"]),
        encoding="utf-8")


def _paid_trial_links(exclude="", plain=False):
    links = [
        ("ai-yosou.html", "AI予想"),
        ("elo-ranking.html", "ELOランキング"),
        ("moshi-taisen.html", "もし対戦させたら"),
        ("taisen-hikaku.html", "対戦カード詳細比較"),
        ("choushi-graph.html", "調子グラフ"),
        ("taikai-simulation.html", "大会シミュレーション"),
        ("aishou-data.html", "相性データ"),
        ("paid-plan.html", "有料会員案内"),
    ]
    if plain:
        # 有料コンテンツ（paid-plan）の下部リンクは「○○を見る」の「を見る」を付けず項目名だけ
        # （ゆぴ指定 2026-12-12）。サイズは .paid-hub-links で揃える。
        return ('<div class="hm-card-links paid-hub-links">'
                + "".join(f'<a class="hm-card-link" href="{href}">{label}</a>'
                          for href, label in links if href != exclude)
                + "</div>")
    return ('<div class="hm-card-links">'
            + "".join(f'<a class="hm-card-link" href="{href}">{label}を見る</a>'
                      for href, label in links if href != exclude)
            + "</div>")


def build_taisen_hikaku(bulls, matches, programs_by_date):
    """対戦カード詳細比較の試作ページ（taisen-hikaku.html）。
    年末年始4大会34試合について、2頭の通算成績・連勝・レーティング・
    対戦タイム傾向・過去の直接対戦・計量（ある試合のみ）を並べる。
    有料会員向け機能の試作で、メニューには入れず直接URLで見てもらう形
    （2026-12-12）。「平成○○年生」は牛主の年なので年齢には使わない。
    データに無い項目は「データなし」とし、推測で埋めない。"""
    entries, _pairs = _elo_entries(bulls, matches)
    entry_by_id = {e["id"]: e for e in entries}
    bull_by_id = {b["id"]: b for b in bulls}
    bull_index = _bull_name_index(bulls)

    weighin = {}
    weighin_path = DATA_DIR / "weighin.json"
    if weighin_path.exists():
        weighin = json.loads(
            weighin_path.read_text(encoding="utf-8")).get("matches", {})

    tournaments = _load_upcoming_tournaments()

    def type_label(e):
        if not e or e["avg_win_t"] is None:
            return ""
        if e["avg_win_t"] <= 180:
            return "（速攻型）"
        if e["avg_win_t"] >= 600:
            return "（持久型）"
        return ""

    def side_entry(name):
        bid = _resolve_vote_name(bull_index, name)
        if bid not in bull_by_id:
            bid = ""
        return bid, entry_by_id.get(bid) if bid else None

    def fmt(e, kind):
        if not e:
            return "戦歴データなし" if kind == "record" else "―"
        if kind == "record":
            return (f"{e['wins']}勝{e['losses']}敗{e['draws']}分"
                    f"（{e['n']}戦）")
        if kind == "win_rate":
            return (f"{e['win_rate']:.0f}%"
                    if e["win_rate"] is not None else "データなし")
        if kind == "rating":
            return f"{e['rating']:.0f}"
        if kind == "recent":
            # 直近3試合のみ。勝ち○・負け✕・引き分け△（古い順→新しい順）
            marks = {"勝": "○", "敗": "✕", "分": "△"}
            return "".join(marks.get(r, r) for r in e["recent"]) or "データなし"
        if kind == "avg_win_t":
            if e["avg_win_t"] is None:
                return "データなし"
            # 項目名に「平均タイム」とあるので、値の「平均」は省いて
            # 1行に収める（2026-12-12）。
            return f"{_fmt_secs(e['avg_win_t'])}{type_label(e)}"
        if kind == "avg_t":
            return (f"{_fmt_secs(e['avg_t'])}"
                    if e["avg_t"] is not None else "データなし")
        if kind == "long":
            if e["long_w"] + e["long_l"] == 0:
                return "10分超の試合なし"
            return f"{e['long_w']}勝{e['long_l']}敗"
        if kind == "max_t":
            return (_fmt_secs(e["max_t"])
                    if e["max_t"] is not None else "データなし")
        if kind == "opp_avg":
            return (f"{e['opp_avg']:.0f}"
                    if e["opp_avg"] is not None else "データなし")
        return "データなし"

    def better(east, west, kind):
        """優位な側（'east'/'west'/''）を返す。表示の色付け用で、
        数字が無い場合は付けない。"""
        if not east or not west:
            return ""
        key = {"win_rate": "win_rate", "rating": "rating",
               "opp_avg": "opp_avg"}.get(kind)
        if key:
            a, b = east[key], west[key]
            if a is None or b is None or a == b:
                return ""
            return "east" if a > b else "west"
        if kind == "avg_win_t":
            a, b = east["avg_win_t"], west["avg_win_t"]
            if a is None or b is None or a == b:
                return ""
            return "east" if a < b else "west"
        if kind == "long":
            a = east[kind + "_w"] - east[kind + "_l"]
            b = west[kind + "_w"] - west[kind + "_l"]
            if a == b:
                return ""
            return "east" if a > b else "west"
        return ""

    # 項目名の改行はゆぴ指定の位置だけ（2026-12-12）。ほかは
    # CSS（.cmp-card .cmp-table tbody th の nowrap）で改行させない。
    rows_spec = [
        ("通算成績", "record"),
        ("勝率", "win_rate"),
        ("レーティング", "rating"),
        ("直近3試合", "recent"),
        ("勝ち試合の<br>平均タイム", "avg_win_t"),
        ("全試合の<br>平均タイム", "avg_t"),
        ("10分超の長期戦", "long"),
        ("最長対戦タイム", "max_t"),
        ("対戦相手の<br>平均レーティング", "opp_avg"),
    ]

    options = []
    sections = []
    total = 0
    for idx, t in enumerate(tournaments):
        y, mo, d = (int(x) for x in t["date"].split("-"))
        dk = (y, mo, d)
        weekday = "月火水木金土日"[datetime.date(*dk).weekday()]
        options.append(
            f'<option value="cmp-t-{idx}">{mo}月{d}日（{weekday}）'
            f'{esc(t["title"])}</option>')
        cards = []
        for match_idx, m in enumerate(t.get("matches", [])):
            total += 1
            east_id, east = side_entry(m.get("east", ""))
            west_id, west = side_entry(m.get("west", ""))
            east_title = program_title_label(
                programs_by_date, dk, match_idx, m, "east")
            west_title = program_title_label(
                programs_by_date, dk, match_idx, m, "west")
            wi = weighin.get(m["match_key"])

            def name_html(name, bid):
                if bid:
                    return (f'<a href="bulls/{esc(bid)}.html">'
                            f'{esc(name)}</a>')
                return esc(name)

            trs = []
            for label, kind in rows_spec:
                win = better(east, west, kind)
                trs.append(
                    f'<tr><th scope="row">{label}</th>'
                    f'<td class="{"cmp-better" if win == "east" else ""}">'
                    f'{esc(fmt(east, kind))}</td>'
                    f'<td class="{"cmp-better" if win == "west" else ""}">'
                    f'{esc(fmt(west, kind))}</td></tr>')
            if wi:
                weight_win = ("east" if wi["east_kg"] > wi["west_kg"]
                              else "west" if wi["west_kg"] > wi["east_kg"]
                              else "")
                trs.append(
                    f'<tr><th scope="row">計量（{esc(wi.get("class", ""))}）</th>'
                    f'<td class="{"cmp-better" if weight_win == "east" else ""}">'
                    f'{wi["east_kg"]}kg</td>'
                    f'<td class="{"cmp-better" if weight_win == "west" else ""}">'
                    f'{wi["west_kg"]}kg</td></tr>')

            # 過去の直接対戦
            past_text = "過去の直接対戦はありません。"
            if east_id and west_id and east:
                past = [r for r in east["hist"] if r[2] == west_id]
                if past:
                    ew = sum(1 for r in past if r[1] == "勝")
                    ww = sum(1 for r in past if r[1] == "敗")
                    last = past[-1]
                    last_winner = (m["east"] if last[1] == "勝"
                                   else m["west"] if last[1] == "敗"
                                   else "引き分け")
                    past_text = (
                        f"過去の対戦は{len(past)}回で{m['east']}{ew}勝・"
                        f"{m['west']}{ww}勝。前回（{jp_date(last[0])}）は"
                        f"{last_winner}"
                        + (f"が{last[6]}で勝利"
                           if last[1] != "分" and last[6] else ""))
            elif not east or not west:
                past_text = ("戦歴データがない牛がいるため、"
                             "過去の直接対戦は確認できません。")

            cards.append(f"""
<article class="ai-card cmp-card" id="cmp-{esc(m['match_key'])}">
<p class="ai-banzuke">{esc(m.get('banzuke') or '対戦')}</p>
<div class="cmp-names">
<div class="cmp-name-side">{title_label_span(east_title)}<strong class="ai-name">{name_html(m.get('east', ''), east_id)}</strong></div>
<span class="ai-vs">VS</span>
<div class="cmp-name-side">{title_label_span(west_title)}<strong class="ai-name">{name_html(m.get('west', ''), west_id)}</strong></div>
</div>
<div class="cmp-table-wrap"><table class="cmp-table">
<thead><tr><th scope="col">項目</th><th scope="col">東方</th><th scope="col">西方</th></tr></thead>
<tbody>{''.join(trs)}</tbody>
</table></div>
<p class="cmp-past">{esc(past_text)}</p>
<div class="hm-card-links">
<a class="hm-card-link" href="{esc(program_href(dk))}">プログラムを見る</a>
<a class="hm-card-link" href="ai-yosou.html">AI予想を見る</a>
<a class="hm-card-link hm-card-vote" href="vote.html?match={esc(m['match_key'])}#vote-m-{esc(m['match_key'])}">自分の予想を投票する</a>
</div>
</article>""")
        sections.append(f"""
<section class="cmp-section" id="cmp-t-{idx}">
<h2 class="section-title">{mo}月{d}日（{weekday}）{esc(t['title'])}</h2>
{''.join(cards)}
</section>""")

    body = f"""
<section class="hero hm-hero">
<div class="hero-shade"></div>
<div class="hero-in">
<p class="hero-kicker">MATCH COMPARISON</p>
<h1 class="hero-title">対戦カード詳細比較</h1>
<p class="hero-when">大会の対戦カードを、2頭並べて比べられます</p>
</div>
</section>
<div class="ai-accuracy">
<strong>比較の見方</strong>
<p>通算成績、勝率、レーティング、直近3試合の調子（○が勝ち、✕が負け、△が引き分け）、対戦タイムの傾向、長期戦と最長対戦タイム、対戦相手の強さ（戦った当時のレーティングの平均）、過去の直接対戦を並べています。計量があるタイトルマッチだけ体重も表示します。色が付いている方が、その項目で上回っている側です。</p>
<p>※この比較は、あくまで現在把握できている戦歴のみで判断しています。沖縄など島外での試合や、移籍前後などで確認できていない戦歴は含まれていないため、実際の強さとずれる場合があります。</p>
</div>
{('<div class="cmp-picker"><label for="cmp-select">大会を選ぶ</label><select id="cmp-select"><option value="all">すべての大会</option>' + ''.join(options) + '</select></div>' + ''.join(sections)) if sections else '<div class="ai-accuracy"><p>現在、比較対象の大会はありません。次の大会のプログラムが公開されたら、ここに対戦カードの詳細比較が出ます。</p></div>'}
<p class="ai-note">※戦歴データがない牛は「戦歴データなし」と表示しています。比較は勝敗を保証するものではありません。</p>
{_paid_trial_links("taisen-hikaku.html")}
<script>
(function () {{
  var select = document.getElementById("cmp-select");
  var sections = Array.prototype.slice.call(
    document.querySelectorAll(".cmp-section"));
  select.addEventListener("change", function () {{
    sections.forEach(function (sec) {{
      sec.hidden = select.value !== "all" && sec.id !== select.value;
    }});
    window.scrollTo({{ top: 0, behavior: "smooth" }});
  }});
}})();
</script>
"""
    (DIST / "taisen-hikaku.html").write_text(
        page("対戦カード詳細比較", body, active="paid-hikaku",
             breadcrumb=["対戦カード詳細比較"],
             body_class="ai-page",
             extra_head_scripts=["billing-config.js", "paid-gate.js"],
             extra_scripts=["vote-meta.js", "live-elo.js"]),
        encoding="utf-8")


PAID_DATA_NOTE = (
    "※この数字は、あくまで現在把握できている戦歴のみで判断しています。"
    "沖縄など島外での試合や、移籍前後などで確認できていない戦歴は"
    "含まれていないため、実際の強さとずれる場合があります。")


def _picker_html(prefix, label):
    return f"""
<div class="moshi-picker trial-picker">
<label for="{prefix}-input">{label}</label>
<input type="search" id="{prefix}-input" placeholder="牛名で検索（元名でもOK）" autocomplete="off">
<div class="moshi-list" id="{prefix}-list" hidden></div>
</div>"""


def _picker_js(prefix, data_var, on_select):
    """1頭選ぶ検索ピッカーのJS（moshi-taisenと同じ操作感）。
    on_select は選択IDを受け取るJS関数名。"""
    return f"""
  var pickerInput = document.getElementById("{prefix}-input");
  var pickerList = document.getElementById("{prefix}-list");
  function norm(s) {{ return (s || "").replace(/[\\s　]+/g, ""); }}
  function esc(s) {{
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {{
      return {{"&": "&amp;", "<": "&lt;", ">": "&gt;",
               '"': "&quot;", "'": "&#39;"}}[c];
    }});
  }}
  function record(b) {{ return b.w + "勝" + b.l + "敗" + b.d + "分"; }}
  function renderPickerList() {{
    var q = norm(pickerInput.value);
    var hits = {data_var}.bulls.filter(function (b) {{
      return !q || norm(b.n + " " + b.f).indexOf(q) !== -1;
    }}).slice(0, 30);
    pickerList.innerHTML = hits.length ? hits.map(function (b) {{
      return '<button type="button" class="moshi-item" data-id="' + b.i + '">'
        + "<strong>" + esc(b.n) + "</strong>"
        + "<small>レーティング" + b.r + "・" + record(b) + "</small>"
        + (b.fm && b.fm.length
           ? "<small>" + esc(b.fm.join("・")) + "</small>" : "")
        + "</button>";
    }}).join("") : '<p class="moshi-none">見つかりませんでした</p>';
    pickerList.hidden = false;
  }}
  pickerInput.addEventListener("focus", function () {{
    pickerInput.select(); renderPickerList();
  }});
  pickerInput.addEventListener("input", renderPickerList);
  pickerList.addEventListener("click", function (ev) {{
    var btn = ev.target.closest(".moshi-item");
    if (!btn) return;
    pickerList.hidden = true;
    {on_select}(btn.getAttribute("data-id"));
  }});
  document.addEventListener("click", function (ev) {{
    if (!ev.target.closest(".trial-picker")) pickerList.hidden = true;
  }});
"""


def build_choushi_graph(bulls, matches):
    """調子グラフの試作ページ（choushi-graph.html）。牛を選ぶと、
    試合ごとのELOレーティング推移を自前のSVGで表示する（外部CDNなし）。
    戦歴ページには手を入れず、独立した試作ページにする（2026-12-12）。"""
    entries, _pairs = _elo_entries(bulls, matches)
    # 戦歴ページと同じ「次の大会を予想する」ボタン用。
    # 出場予定の牛だけに、その対戦の予想へのリンクを出す。
    # 締切を過ぎたらブラウザ側でも消えるよう締切も一緒に持たせる。
    vote_deadlines = {}
    upcoming_path = DATA_DIR / "upcoming.json"
    if upcoming_path.exists():
        upcoming = json.loads(upcoming_path.read_text(encoding="utf-8"))
        for t in upcoming.get("tournaments", []):
            deadline = t.get("deadline") or f"{t['date']}T00:00:00+09:00"
            for m in t.get("matches", []):
                vote_deadlines[m["match_key"]] = deadline
    vote_map = {bid: [mk, vote_deadlines.get(mk, "")]
                for bid, mk in _upcoming_vote_entries(bulls).items()}
    data = {"vote": vote_map, "bulls": [{
        "i": e["id"], "n": e["name"], "f": " ".join(e["former"]),
        "fm": former_groups(e["former"]),
        "r": round(e["rating"]), "w": e["wins"], "l": e["losses"],
        "d": e["draws"], "g": e["n"], "s": e["streak"],
        "recent": e["recent"],
        "pts": [[jp_date(r[0]), r[1], r[3], r[2], r[4], r[5],
                 round(r[6])] for r in e["rating_hist"]],
    } for e in entries]}
    data_json = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")

    body = f"""
<section class="hero hm-hero">
<div class="hero-shade"></div>
<div class="hero-in">
<p class="hero-kicker">FORM GRAPH</p>
<h1 class="hero-title">調子グラフ</h1>
<p class="hero-when">牛を選ぶと、レーティングの上がり下がりが見られます</p>
</div>
</section>
<div class="ai-accuracy">
<strong>グラフの見方</strong>
<p>全ての牛が1500からスタートし、試合ごとに勝てば上がり、負ければ下がります。強い相手に勝つほど大きく上がる計算で、横軸は試合の順番で、試合と試合の間隔は期間の長さを表していません。点を押すと、その試合の相手や結果が出ます。</p>
<p>過去の試合で検証したAI予想の的中率は、両牛に戦歴がある256試合で62%でした。レーティングは参考程度の強さの目安として見てください。</p>
<p>{PAID_DATA_NOTE}</p>
</div>
{_picker_html("graph", "牛を選ぶ")}
<div id="graph-result"></div>
<p class="ai-note">※戦歴データがない牛は表示できません。</p>
{_paid_trial_links("choushi-graph.html")}
<script>
var GRAPH = {data_json};
(function () {{
  var byId = {{}};
  GRAPH.bulls.forEach(function (b) {{ byId[b.i] = b; }});
  var result = document.getElementById("graph-result");
  var current = null;
  var selected = -1;
{_picker_js("graph", "GRAPH", "selectBull")}
  function marks(s) {{
    return s.split("").map(function (c) {{
      return c === "勝" ? "○" : c === "敗" ? "✕" : "△";
    }}).join("");
  }}
  function detailHtml(b, idx) {{
    if (idx < 0) {{
      return "<strong>開始時点</strong><span>レーティング1500からスタート</span>";
    }}
    var p = b.pts[idx];
    var prev = idx === 0 ? 1500 : b.pts[idx - 1][6];
    var diff = p[6] - prev;
    var diffText = (diff > 0 ? "+" : "") + diff;
    var opp = (p[3] && byId[p[3]])
      ? '<a href="choushi-graph.html?bull=' + p[3] + '">' + esc(p[2]) + "</a>"
      : esc(p[2]);
    return "<strong>" + esc(p[0]) + "　"
      + (p[1] === "勝" ? "勝ち" : p[1] === "敗" ? "負け" : "引き分け")
      + "</strong>"
      + "<span>相手：" + opp
      + (p[4] ? "・" + esc(p[4]) : "")
      + (p[5] ? "・" + esc(p[5]) : "") + "</span>"
      + "<span>試合後のレーティング " + p[6] + "（" + diffText + "）</span>";
  }}
  function svgHtml(b) {{
    var pts = [1500].concat(b.pts.map(function (p) {{ return p[6]; }}));
    var lo = Math.min.apply(null, pts), hi = Math.max.apply(null, pts);
    lo = Math.floor((lo - 30) / 50) * 50;
    hi = Math.ceil((hi + 30) / 50) * 50;
    if (hi - lo < 100) {{ hi += 50; lo -= 50; }}
    var W = 640, H = 340, L = 52, R = 18, T = 18, B = 40;
    function x(i) {{
      return pts.length === 1 ? (L + W - R) / 2
        : L + (W - L - R) * i / (pts.length - 1);
    }}
    function y(v) {{ return T + (H - T - B) * (hi - v) / (hi - lo); }}
    var step = hi - lo > 400 ? 100 : 50;
    var out = '<svg class="graph-svg" viewBox="0 0 ' + W + " " + H + '"'
      + ' role="img" aria-label="' + esc(b.n) + 'のレーティング推移グラフ">';
    for (var v = lo; v <= hi; v += step) {{
      out += '<line class="graph-grid" x1="' + L + '" x2="' + (W - R)
        + '" y1="' + y(v) + '" y2="' + y(v) + '"/>'
        + '<text class="graph-axis" x="' + (L - 8) + '" y="' + (y(v) + 4)
        + '" text-anchor="end">' + v + "</text>";
    }}
    if (lo < 1500 && hi > 1500) {{
      out += '<line class="graph-base" x1="' + L + '" x2="' + (W - R)
        + '" y1="' + y(1500) + '" y2="' + y(1500) + '"/>';
    }}
    out += '<polyline class="graph-line" points="'
      + pts.map(function (v, i) {{ return x(i) + "," + y(v); }}).join(" ")
      + '"/>';
    pts.forEach(function (v, i) {{
      var cls = i === 0 ? "graph-dot-start"
        : b.pts[i - 1][1] === "勝" ? "graph-dot-win"
        : b.pts[i - 1][1] === "敗" ? "graph-dot-lose" : "graph-dot-draw";
      if (i - 1 === selected) cls += " graph-dot-selected";
      out += '<circle class="graph-hit" data-idx="' + (i - 1) + '" cx="'
        + x(i) + '" cy="' + y(v) + '" r="17"/>'
        + '<circle class="graph-dot ' + cls + '" cx="' + x(i) + '" cy="'
        + y(v) + '" r="' + (i - 1 === selected ? 8 : 6) + '"/>';
    }});
    var first = b.pts.length ? b.pts[0][0] : "";
    var last = b.pts.length ? b.pts[b.pts.length - 1][0] : "";
    out += '<text class="graph-axis" x="' + L + '" y="' + (H - 12) + '">'
      + esc(first) + "</text>"
      + '<text class="graph-axis" x="' + (W - R) + '" y="' + (H - 12)
      + '" text-anchor="end">' + esc(last) + "</text></svg>";
    return out;
  }}
  function render() {{
    var b = current;
    var ratings = b.pts.map(function (p) {{ return p[6]; }});
    var hi = Math.max.apply(null, [1500].concat(ratings));
    var lo = Math.min.apply(null, [1500].concat(ratings));
    var rows = b.pts.map(function (p, i) {{
      var prev = i === 0 ? 1500 : b.pts[i - 1][6];
      var diff = p[6] - prev;
      var oppName = p[3]
        ? '<a class="graph-row-name" href="bulls/' + p[3] + '.html"'
          + ' style="color:inherit;text-decoration:underline;'
          + 'text-underline-offset:2px">' + esc(p[2]) + "</a>"
        : esc(p[2]);
      return '<div class="graph-row'
        + (i === selected ? " is-selected" : "") + '" data-idx="' + i
        + '" role="button" tabindex="0">'
        + '<span class="graph-row-no">' + (i + 1) + "</span>"
        + '<span class="graph-row-main"><strong>' + oppName + "に"
        + (p[1] === "勝" ? "勝ち" : p[1] === "敗" ? "負け" : "引き分け")
        + "</strong>"
        + "<small>" + esc(p[0]) + (p[4] ? "・" + esc(p[4]) : "")
        + "</small></span>"
        + '<span class="graph-row-rating">' + p[6]
        + "<small>" + (diff > 0 ? "+" : "") + diff + "</small></span></div>";
    }}).reverse().join("");
    var vote = (GRAPH.vote || {{}})[b.i];
    var voteCta = (vote && (!vote[1] || new Date() < new Date(vote[1])))
      ? '<a class="vote-cta" href="vote.html?match=' + vote[0]
        + '#vote-m-' + vote[0] + '">次の大会を予想する</a>'
      : "";
    result.innerHTML =
      '<article class="ai-card graph-card">'
      + '<p class="ai-banzuke">レーティング推移</p>'
      + '<h2 class="graph-name"><a href="bulls/' + b.i + '.html">'
      + esc(b.n) + "</a></h2>"
      + '<p class="graph-sub">'
      + (b.fm && b.fm.length ? esc(b.fm.join("・")) + "<br>" : "")
      + record(b) + "・" + b.g + "試合"
      + (b.s >= 3 ? "・" + b.s + "連勝中" : "") + "</p>"
      + '<div class="graph-stats">'
      + '<div><span>現在</span><strong>' + b.r + "</strong></div>"
      + '<div><span>最高</span><strong>' + hi + "</strong></div>"
      + '<div><span>最低</span><strong>' + lo + "</strong></div>"
      + '<div><span>直近3試合</span><strong>' + marks(b.recent)
      + "</strong></div></div>"
      + svgHtml(b)
      + '<p class="graph-legend"><span class="graph-key graph-key-win"></span>勝ち'
      + '<span class="graph-key graph-key-lose"></span>負け'
      + '<span class="graph-key graph-key-draw"></span>引き分け'
      + '<span class="graph-key graph-key-start"></span>開始（1500）</p>'
      + '<div class="graph-detail">' + detailHtml(b, selected) + "</div>"
      + '<div class="graph-rows">' + rows + "</div>"
      + voteCta
      + "</article>";
    result.querySelectorAll("[data-idx]").forEach(function (el) {{
      el.addEventListener("click", function () {{
        selected = parseInt(el.getAttribute("data-idx"), 10);
        render();
      }});
      el.addEventListener("keydown", function (ev) {{
        if (ev.key !== "Enter" && ev.key !== " ") return;
        if (ev.target.closest("a")) return;
        ev.preventDefault();
        selected = parseInt(el.getAttribute("data-idx"), 10);
        render();
      }});
    }});
    result.querySelectorAll(".graph-row-name").forEach(function (el) {{
      el.addEventListener("click", function (ev) {{ ev.stopPropagation(); }});
    }});
  }}
  function selectBull(id) {{
    current = byId[id];
    if (!current) return;
    selected = current.pts.length - 1;
    pickerInput.value = current.n;
    render();
  }}
  // ELOランキング等から ?bull=牛ID（または牛名・元名）で直接開ける
  var bullParam = new URLSearchParams(window.location.search).get("bull");
  var bullTarget = bullParam ? byId[bullParam] : null;
  if (bullParam && !bullTarget) {{
    bullTarget = GRAPH.bulls.filter(function (b) {{
      return b.n === bullParam ||
        (b.f && b.f.split(" ").indexOf(bullParam) !== -1);
    }})[0] || null;
  }}
  selectBull(bullTarget ? bullTarget.i : GRAPH.bulls[0].i);
  window.__togyuLiveEloRerender = function () {{ if (current) {{ selected = current.pts.length - 1; render(); }} }};
}})();
</script>
"""
    (DIST / "choushi-graph.html").write_text(
        page("調子グラフ", body, active="paid-choushi",
             breadcrumb=["調子グラフ"], body_class="ai-page",
             extra_head_scripts=["billing-config.js", "paid-gate.js"],
             extra_scripts=["vote-meta.js", "live-elo.js"]),
        encoding="utf-8")


def build_taikai_simulation(bulls, matches, programs_by_date=None):
    """大会シミュレーションの試作ページ（taikai-simulation.html）。
    優勝旗争奪戦について、ELO勝率（計量がある
    試合は体重差の小さい補正込み、算出方法はAI予想と同様）から勝敗確率を出し、
    ブラウザ上で1万回シミュレーションできる形にする（2026-12-12）。
    優勝旗争奪戦は各1試合で決まるため、勝敗確率＝その試合の勝率。
    引き分けは計算に入れず、勝敗が決まる前提であることを明記する。"""
    entries, _pairs = _elo_entries(bulls, matches)
    entry_by_id = {e["id"]: e for e in entries}
    bull_by_id = {b["id"]: b for b in bulls}
    bull_index = _bull_name_index(bulls)

    weighin = {}
    weighin_path = DATA_DIR / "weighin.json"
    if weighin_path.exists():
        weighin = json.loads(
            weighin_path.read_text(encoding="utf-8")).get("matches", {})
    tournaments = _load_upcoming_tournaments()

    def side(name):
        bid = _resolve_vote_name(bull_index, name)
        if bid not in bull_by_id:
            bid = ""
        e = entry_by_id.get(bid) if bid else None
        return {"name": name, "bid": bid, "entry": e,
                "rating": e["rating"] if e else 1500.0}

    def win_prob(m):
        east, west = side(m.get("east", "")), side(m.get("west", ""))
        wi = weighin.get(m["match_key"])
        weight_diff = (wi["east_kg"] - wi["west_kg"]) if wi else 0
        adj = east["rating"] - west["rating"] + weight_diff * 1.0
        return east, west, wi, 1 / (1 + 10 ** (-adj / 400))

    title_matches = []
    total_matches = 0
    fav_expected = 0.0
    for t in tournaments:
        y, mo, d = (int(x) for x in t["date"].split("-"))
        dk = (y, mo, d)
        weekday = "月火水木金土日"[datetime.date(*dk).weekday()]
        for pos, m in enumerate(t.get("matches", [])):
            total_matches += 1
            east, west, wi, p_east = win_prob(m)
            fav_expected += max(p_east, 1 - p_east)
            if "優勝旗争奪戦" in (m.get("banzuke") or ""):
                title_matches.append({
                    "date": f"{mo}月{d}日（{weekday}）", "dk": dk,
                    "banzuke": m["banzuke"], "east": east, "west": west,
                    "wi": wi, "p_east": p_east,
                    "match_key": m["match_key"], "pos": pos,
                    "east_title": program_title_label(
                        programs_by_date, dk, pos, m, "east"),
                    "west_title": program_title_label(
                        programs_by_date, dk, pos, m, "west"),
                })

    # 試合が始まる順に並べる（ゆぴ指定 2026-12-12）。
    # プログラムは下から進んでいく（下の試合が先、結びの大一番が最後）
    # ため、大会日順・各大会の中ではプログラムの並びを逆順にする。
    title_matches.sort(key=lambda tm: (tm["dk"], -tm["pos"]))

    # 本命（勝率が高い方）が負ける「番狂わせ」の確率を全通りで計算
    upset_probs = [min(tm["p_east"], 1 - tm["p_east"])
                   for tm in title_matches]
    dist = [1.0]
    for q in upset_probs:
        nxt = [0.0] * (len(dist) + 1)
        for k, prob in enumerate(dist):
            nxt[k] += prob * (1 - q)
            nxt[k + 1] += prob * q
        dist = nxt
    all_fav = dist[0] if dist else 0.0
    at_least_one = 1 - all_fav
    at_least_two = 1 - dist[0] - (dist[1] if len(dist) > 1 else 0.0)
    expected_upsets = sum(upset_probs)

    cards = []
    for idx, tm in enumerate(title_matches):
        pct_east = tm["p_east"] * 100
        pct_west = 100 - pct_east

        def side_html(s, pct, title=""):
            name_html = (f'<a href="bulls/{esc(s["bid"])}.html">'
                         f'{esc(s["name"])}</a>' if s["bid"]
                         else esc(s["name"]))
            e = s["entry"]
            record = (f"{e['wins']}勝{e['losses']}敗{e['draws']}分"
                      if e else "戦歴データなし")
            fav = " ai-fav" if pct > 50 else ""
            return f"""
<div class="ai-side{fav}">
{title_label_span(title)}
<strong class="ai-name">{name_html}</strong>
<span class="ai-record">{esc(record)}・レーティング{s['rating']:.0f}</span>
<span class="ai-pct">{pct:.1f}<small>%</small></span>
<span class="sim-count" id="sim-count-{idx}-{'east' if s is tm['east'] else 'west'}"></span>
</div>"""

        wi = tm["wi"]
        if wi:
            basis = (f"計量は{tm['east']['name']}{wi['east_kg']}kg、"
                     f"{tm['west']['name']}{wi['west_kg']}kg。"
                     "体重差も少し加味しています。")
        else:
            basis = "計量データがないため、レーティングだけで計算しています。"
        fav_name = (tm["east"] if pct_east >= pct_west
                    else tm["west"])["name"]
        cards.append(f"""
<article class="ai-card">
<p class="ai-banzuke">{esc(tm['date'])}　{esc(tm['banzuke'])}</p>
<div class="ai-grid">{side_html(tm['east'], pct_east, tm['east_title'])}<span class="ai-vs">VS</span>{side_html(tm['west'], pct_west, tm['west_title'])}</div>
<div class="ai-bar" role="img" aria-label="勝敗確率 東方{pct_east:.1f}% 西方{pct_west:.1f}%">
<span class="ai-bar-east" style="width:{pct_east:.1f}%"></span>
</div>
<p class="ai-verdict">勝敗予想：{esc(fav_name)}</p>
<ul class="ai-reasons"><li>{esc(basis)}</li></ul>
<div class="hm-card-links">
<a class="hm-card-link" href="{esc(program_href(tm['dk']))}">プログラムを見る</a>
<a class="hm-card-link hm-card-vote" href="vote.html?match={esc(tm['match_key'])}#vote-m-{esc(tm['match_key'])}">自分の予想を投票する</a>
</div>
</article>""")

    sim_data = [{"east": tm["east"]["name"], "west": tm["west"]["name"],
                 "p": tm["p_east"]} for tm in title_matches]
    sim_json = json.dumps(sim_data, ensure_ascii=False).replace("</", "<\\/")

    body = f"""
<section class="hero hm-hero">
<div class="hero-shade"></div>
<div class="hero-in">
<p class="hero-kicker">TOURNAMENT SIMULATION</p>
<h1 class="hero-title">大会シミュレーション</h1>
<p class="hero-when">{'優勝旗争奪戦' + str(len(title_matches)) + '試合の勝敗確率' if title_matches else '次の大会のプログラム公開をお待ちください'}</p>
</div>
</section>
<div class="ai-accuracy">
<strong>計算方法</strong>
<p>勝率は戦歴データ{len(matches)}試合から計算したレーティングをもとに算出しています。計量があるタイトルマッチでは、体重差も加味しています。算出方法はAI予想と同様です。</p>
<p>過去の試合で検証したAI予想の的中率は、両牛に戦歴がある256試合で62%でした。確率が高い牛でも負けることはあります。あくまで参考程度に見てください。</p>
<p>※引き分けは計算に入れておらず、勝敗が決まる前提の確率です。</p>
<p>{PAID_DATA_NOTE}</p>
</div>
{('<h2 class="section-title">優勝旗争奪戦の勝敗確率</h2>' + ''.join(cards)) if cards else '<div class="ai-accuracy"><p>現在、シミュレーション対象の優勝旗争奪戦はありません。次の大会のプログラムが公開されたら、ここに勝敗確率が出ます。</p></div>'}
{(f'<h2 class="section-title">1万回シミュレーション</h2><div class="ai-accuracy"><strong>何度も大会をやり直したら</strong><p>上の勝敗確率を使って、優勝旗争奪戦{len(title_matches)}試合を1万回くり返しシミュレーションします。各カードの下に「1万回中○回勝ち」と出ます。回すたびに数字は少し変わります。</p></div>') if cards else ''}
{('<button type="button" class="sim-run" id="sim-run">もう一度1万回シミュレーションする</button><p class="sim-status" id="sim-status" aria-live="polite"></p><h2 class="section-title">全体の見通し</h2>') if cards else ''}
{(f'''<div class="graph-stats sim-stats">
<div><span>勝率が高い方が全部勝つ確率</span><strong>{all_fav * 100:.1f}%</strong></div>
<div><span>勝率が低い方が勝つ試合が1つ以上</span><strong>{at_least_one * 100:.1f}%</strong></div>
<div><span>勝率が低い方が勝つ試合が2つ以上</span><strong>{at_least_two * 100:.1f}%</strong></div>
<div><span>勝率が低い方が勝つ見込み数</span><strong>{expected_upsets:.2f}試合</strong></div>
</div>
<div class="ai-accuracy">
<strong>全{total_matches}試合全体では</strong>
<p>全{total_matches}試合の勝率を合計すると、勝率が高い方が勝つ見込みは約{fav_expected:.1f}試合、勝率が低い方が勝つ見込みは約{total_matches - fav_expected:.1f}試合です。各試合が互いに影響しない前提で計算しています。戦歴データがない牛は基準値1500で計算しているため、その試合の確率は特に不確かです。</p>
</div>''') if cards else ''}
<p class="ai-note">※予想は的中を保証するものではありません。</p>
{_paid_trial_links("taikai-simulation.html")}
<script>
var SIM = {sim_json};
(function () {{
  var status = document.getElementById("sim-status");
  function run() {{
    var counts = SIM.map(function () {{ return [0, 0]; }});
    var upsets = 0;
    for (var n = 0; n < 10000; n++) {{
      SIM.forEach(function (m, i) {{
        var eastWin = Math.random() < m.p;
        counts[i][eastWin ? 0 : 1]++;
        var favEast = m.p >= 0.5;
        if (eastWin !== favEast) upsets++;
      }});
    }}
    counts.forEach(function (c, i) {{
      document.getElementById("sim-count-" + i + "-east").textContent =
        "1万回中" + c[0].toLocaleString("ja-JP") + "回勝ち";
      document.getElementById("sim-count-" + i + "-west").textContent =
        "1万回中" + c[1].toLocaleString("ja-JP") + "回勝ち";
    }});
    if (!status) return;
    status.textContent = "シミュレーション完了：勝率が低い方が勝つ試合は、優勝旗争奪戦" + SIM.length + "試合あたり平均"
      + (upsets / 10000).toFixed(2) + "試合でした。";
  }}
  var simBtn = document.getElementById("sim-run");
  if (simBtn) simBtn.addEventListener("click", run);
  run();
}})();
</script>
"""
    (DIST / "taikai-simulation.html").write_text(
        page("大会シミュレーション", body, active="paid-sim",
             breadcrumb=["大会シミュレーション"],
             body_class="ai-page",
             extra_head_scripts=["billing-config.js", "paid-gate.js"],
             extra_scripts=["vote-meta.js", "live-elo.js"]),
        encoding="utf-8")


def build_aishou_data(bulls, matches):
    """相性データの試作ページ（aishou-data.html）。牛を選ぶと、過去に
    対戦した相手ごとの勝敗をまとめて表示する（2026-12-12）。
    多くの相手とは1回だけの対戦なので、「得意・苦手」と断定しない
    表示にする。相手のレーティングは現在の値であることを明記する。"""
    entries, _pairs = _elo_entries(bulls, matches)
    entry_by_id = {e["id"]: e for e in entries}
    bull_by_id = {b["id"]: b for b in bulls}

    data_bulls = []
    for e in entries:
        opps = {}
        for r in e["hist"]:
            (date_key, result, opp_id, _sec, place, opp_name, time,
             pre_self, pre_opp) = r
            key = ("id:" + opp_id) if opp_id in bull_by_id else "name:" + opp_name
            opp_entry = entry_by_id.get(opp_id) if opp_id else None
            display_name = (bull_by_id[opp_id]["name"]
                            if opp_id in bull_by_id else opp_name)
            o = opps.setdefault(key, {
                "i": opp_id if opp_id in bull_by_id else "",
                "n": display_name,
                "r": round(opp_entry["rating"]) if opp_entry else None,
                "rec": (f"{opp_entry['wins']}勝{opp_entry['losses']}敗"
                        f"{opp_entry['draws']}分" if opp_entry else ""),
                "w": 0, "l": 0, "d": 0, "ms": [], "last": "",
            })
            o[{"勝": "w", "敗": "l"}.get(result, "d")] += 1
            date_sort = ("%04d-%02d-%02d" % date_key) if date_key else ""
            if date_sort > o["last"]:
                o["last"] = date_sort
            o["ms"].append([jp_date(date_key), result, time, place,
                            round(pre_self), round(pre_opp), date_sort])
        opp_list = sorted(
            opps.values(),
            key=lambda o: (-(o["w"] + o["l"] + o["d"]), o["n"]))
        data_bulls.append({
            "i": e["id"], "n": e["name"], "f": " ".join(e["former"]),
            "r": round(e["rating"]), "w": e["wins"], "l": e["losses"],
            "d": e["draws"], "g": e["n"], "s": e["streak"],
            "opps": opp_list,
        })
    data_json = json.dumps({"bulls": data_bulls},
                           ensure_ascii=False).replace("</", "<\\/")

    body = f"""
<section class="hero hm-hero">
<div class="hero-shade"></div>
<div class="hero-in">
<p class="hero-kicker">HEAD TO HEAD</p>
<h1 class="hero-title">相性データ</h1>
<p class="hero-when">牛を選ぶと、過去の対戦相手との勝敗がまとめて見られます</p>
</div>
</section>
<div class="ai-accuracy">
<strong>相性データの見方</strong>
<p>選んだ牛が過去に対戦した相手ごとに、勝ち・負け・引き分けをまとめています。各対戦には、試合前の両牛のレーティング（当時の値）を載せています。相手の現在のレーティングと通算成績もあわせて表示します。</p>
<p>{PAID_DATA_NOTE}</p>
</div>
{_picker_html("aishou", "牛を選ぶ")}
<div id="aishou-result"></div>
<p class="ai-note">※戦歴データがない牛は表示できません。相手の名前を押すと、その牛の戦歴が見られます。</p>
{_paid_trial_links("aishou-data.html")}
<script>
var AISHOU = {data_json};
(function () {{
  var byId = {{}};
  AISHOU.bulls.forEach(function (b) {{ byId[b.i] = b; }});
  var result = document.getElementById("aishou-result");
  var current = null;
  var filter = "all";
  var sortMode = "rating";
{_picker_js("aishou", "AISHOU", "selectBull")}
  function category(o) {{
    if (o.w > o.l) return "win";
    if (o.l > o.w) return "lose";
    return "even";
  }}
  function badge(o) {{
    var c = category(o);
    return c === "win" ? "勝ち" : c === "lose" ? "負け" : "引き分け";
  }}
  function summary(b) {{
    var win = 0, lose = 0, even = 0;
    var strongW = 0, strongL = 0, strongD = 0;
    var weakW = 0, weakL = 0, weakD = 0;
    b.opps.forEach(function (o) {{
      var c = category(o);
      if (c === "win") win++; else if (c === "lose") lose++; else even++;
      o.ms.forEach(function (m) {{
        if (m[5] > m[4]) {{
          if (m[1] === "勝") strongW++; else if (m[1] === "敗") strongL++;
          else strongD++;
        }} else if (m[5] < m[4]) {{
          if (m[1] === "勝") weakW++; else if (m[1] === "敗") weakL++;
          else weakD++;
        }}
      }});
    }});
    return {{ win: win, lose: lose, even: even,
      strong: strongW + "勝" + strongL + "敗" + strongD + "分",
      weak: weakW + "勝" + weakL + "敗" + weakD + "分" }};
  }}
  function render() {{
    var b = current;
    var s = summary(b);
    var filters = [["all", "すべての相手（" + b.opps.length + "頭）"],
      ["win", "勝ち（" + s.win + "頭）"],
      ["lose", "負け（" + s.lose + "頭）"],
      ["even", "引き分け（" + s.even + "頭）"]];
    var shown = b.opps.filter(function (o) {{
      return filter === "all" || category(o) === filter;
    }}).slice().sort(function (a, c) {{
      if (sortMode === "history") {{
        if (a.last !== c.last) return a.last < c.last ? 1 : -1;
      }} else {{
        var ar = a.r === null ? -Infinity : a.r;
        var cr = c.r === null ? -Infinity : c.r;
        if (ar !== cr) return cr - ar;
        if (a.last !== c.last) return a.last < c.last ? 1 : -1;
      }}
      return a.n < c.n ? -1 : a.n > c.n ? 1 : 0;
    }});
    var rows = shown.map(function (o) {{
      var name = o.i
        ? '<a href="bulls/' + o.i + '.html">' + esc(o.n) + "</a>"
        : esc(o.n);
      var meta = o.r === null
        ? "現在のレーティング：データなし"
        : "現在のレーティング" + o.r + "・通算" + o.rec;
      var ms = o.ms.slice().sort(function (a, c) {{
        return a[6] < c[6] ? 1 : a[6] > c[6] ? -1 : 0;
      }}).map(function (m) {{
        return "<li>" + esc(m[0]) + "　"
          + (m[1] === "勝" ? "勝ち" : m[1] === "敗" ? "負け" : "引き分け")
          + (m[2] ? "・" + esc(m[2]) : "")
          + (m[3] ? "・" + esc(m[3]) : "")
          + '<br><span class="aishou-elo">当時のレーティング：自分'
          + m[4] + "・相手" + m[5] + "</span></li>";
      }}).join("");
      return '<article class="aishou-row">'
        + '<div class="aishou-head"><strong class="aishou-name">' + name
        + '</strong><span class="aishou-badge aishou-badge-' + category(o)
        + '">' + badge(o) + "</span></div>"
        + '<p class="aishou-record">' + o.w + "勝" + o.l + "敗" + o.d
        + "分（" + (o.w + o.l + o.d) + "回対戦）</p>"
        + '<p class="aishou-meta">' + esc(meta) + "</p>"
        + '<ul class="aishou-matches">' + ms + "</ul></article>";
    }}).join("");
    result.innerHTML =
      '<article class="ai-card graph-card">'
      + '<p class="ai-banzuke">過去の対戦相手との勝敗</p>'
      + '<h2 class="graph-name"><a href="bulls/' + b.i + '.html">'
      + esc(b.n) + "</a></h2>"
      + '<p class="graph-sub">通算' + record(b) + "・レーティング" + b.r
      + (b.s >= 3 ? "・" + b.s + "連勝中" : "") + "</p>"
      + '<div class="graph-stats aishou-stats">'
      + '<div><span>対戦した相手</span><strong>' + b.opps.length
      + "頭</strong></div>"
      + '<div><span>勝ちの相手</span><strong>' + s.win + "頭</strong></div>"
      + '<div><span>負けの相手</span><strong>' + s.lose + "頭</strong></div>"
      + '<div><span>引き分け</span><strong>' + s.even + "頭</strong></div>"
      + "</div>"
      + '<p class="aishou-note">当時、自分よりレーティングが高かった相手とは'
      + s.strong + "、低い相手とは" + s.weak
      + "です（各試合の試合前の値で計算）。</p>"
      + '<div class="cmp-picker" style="max-width:340px;margin:0 0 12px">'
      + '<label for="aishou-sort">並び順</label>'
      + '<select id="aishou-sort">'
      + '<option value="rating"'
      + (sortMode === "rating" ? " selected" : "")
      + '>レーティングが高い順</option>'
      + '<option value="history"'
      + (sortMode === "history" ? " selected" : "")
      + '>戦歴順（新しい順）</option>'
      + "</select></div>"
      + '<div class="aishou-filters" role="group" aria-label="相手の絞り込み">'
      + filters.map(function (f) {{
          return '<button type="button" class="aishou-filter'
            + (filter === f[0] ? " is-active" : "")
            + '" data-filter="' + f[0] + '">' + esc(f[1]) + "</button>";
        }}).join("") + "</div>"
      + (rows || '<p class="aishou-empty">この条件の相手はいません。</p>')
      + "</article>";
    result.querySelectorAll("[data-filter]").forEach(function (btn) {{
      btn.addEventListener("click", function () {{
        filter = btn.getAttribute("data-filter");
        render();
      }});
    }});
    var sortSelect = result.querySelector("#aishou-sort");
    if (sortSelect) {{
      sortSelect.addEventListener("change", function () {{
        sortMode = sortSelect.value;
        render();
      }});
    }}
  }}
  function selectBull(id) {{
    current = byId[id];
    filter = "all";
    pickerInput.value = current.n;
    render();
  }}
  selectBull(AISHOU.bulls[0].i);
  window.__togyuLiveEloRerender = function () {{ if (current) render(); }};
}})();
</script>
"""
    (DIST / "aishou-data.html").write_text(
        page("相性データ", body, active="paid-aishou",
             breadcrumb=["相性データ"], body_class="ai-page",
             extra_head_scripts=["billing-config.js", "paid-gate.js"],
             extra_scripts=["vote-meta.js", "live-elo.js"]),
        encoding="utf-8")



def build_paid_plan():
    """有料会員案内ページ（paid-plan.html）。
    ゆぴ指定 2026-12-12：コンパクト版は見づらいので前の形に戻す
    （ヒーロー・料金ボックス・機能カード7枚・無料/有料比較表・
    下部リンク集）。ただし「※…準備中です」注記とリンク文言の
    「○○を見る」は入れず、広告なしの説明セクション（表示例トグル）も
    戻さない（比較表の「広告なし」行のみ）。登録誘導は残す。
    """
    features = [
        ("AI予想", "ai-yosou.html",
         "対戦カードごとに勝率％とその根拠を表示します。過去の試合で検証した的中率の実績も載せています。"),
        ("ELOランキング", "elo-ranking.html",
         "把握できている戦歴から計算したレーティングで、全牛の強さを順位付けします。"),
        ("もし対戦させたら", "moshi-taisen.html",
         "気になる2頭を選ぶと、同じ階級だった場合の勝率と根拠、過去の直接対戦を表示します。"),
        ("対戦カード詳細比較", "taisen-hikaku.html",
         "対戦する2頭の通算成績・直近3試合・平均タイム・レーティングなどを並べて比べられます。"),
        ("調子グラフ", "choushi-graph.html",
         "牛ごとに試合ごとのレーティングの上がり下がりをグラフで確認できます。"),
        ("大会シミュレーション", "taikai-simulation.html",
         "優勝旗争奪戦の勝敗確率を、1万回のシミュレーションで表示します。"),
        ("相性データ", "aishou-data.html",
         "牛ごとに、過去に対戦した相手ごとの勝敗や、格上・格下との成績を確認できます。"),
    ]
    cards = "".join(
        f'<article class="paid-feature"><h3>{esc(title)}</h3>'
        f'<p>{esc(desc)}</p>'
        f'<p><a class="hm-card-link" href="{esc(href)}">{esc(title)}</a></p>'
        f'</article>'
        for title, href, desc in features)
    compare_rows = [
        ("対戦表・結果・戦歴の閲覧", "○", "○"),
        ("勝敗予想の投票", "○（無料会員）", "○"),
    ] + [(title, "×", "○") for title, _href, _desc in features] + [
        ("広告なし", "×", "○"),
    ]
    # 「大会シミュレーション」だけ「大会／シミュレーション」と改行する
    # （ゆぴ指定 2026-12-12。他の行は変えない）
    compare = "".join(
        "<tr><th>{}</th><td>{}</td><td>{}</td></tr>".format(
            "大会<br>シミュレーション" if item == "大会シミュレーション"
            else esc(item),
            esc(free), esc(paid))
        for item, free, paid in compare_rows)
    body = f"""
<section class="hero hm-hero">
<div class="hero-shade"></div>
<div class="hero-in">
<p class="hero-kicker">PAID MEMBERSHIP</p>
<h1 class="hero-title">有料会員案内</h1>
<p class="hero-when">AI予想やELOランキングなどのデータコンテンツ</p>
</div>
</section>
<div class="ai-accuracy">
<strong>料金について</strong>
<p class="paid-price-line"><strong>月額400円</strong>で、<strong>最初の1ヶ月は無料</strong>で使えます。</p>
<p>お支払いはクレジットカード・デビットカード（Stripe）です。</p>
<p>対戦表・結果・戦歴の閲覧は無料です。勝敗予想の投票は無料会員でできます。</p>
</div>
<h2 class="section-title">有料会員の内容</h2>
<div class="paid-features">{cards}</div>
<h2 class="section-title">無料会員と有料会員の違い</h2>
<table class="paid-table">
<thead><tr><th>内容</th><th>無料</th><th>有料会員</th></tr></thead>
<tbody>{compare}</tbody>
</table>
<p class="paid-cta-wrap"><a class="hm-card-link paid-cta" href="member.html">有料会員に登録する（最初の1ヶ月無料）</a></p>
{_paid_trial_links(exclude="paid-plan.html", plain=True)}
"""
    (DIST / "paid-plan.html").write_text(
        page("有料会員案内", body, active="paid",
             breadcrumb=["有料会員案内"], body_class="ai-page"),
        encoding="utf-8")


def build_member_pages():
    """会員登録（member.html）とマイページ（mypage.html）。
    会員ランクは未会員／無料会員／有料会員（ゆぴ案 2026-12-12）。
    ランクはログイン状態と profiles.plan（free/paid）で判定する。
    有料会員の申込・決済は Stripe（assets/billing.js）。ただし
    assets/billing-config.js のフラグが false の間は「申込準備中」の
    表示のままにし、バックエンド設定が終わってから有効化する。"""
    rank_js = """
<script>
(function () {
  var sb = window.togyuSupabase;
  function setRank(user, plan) {
    var rank = !user ? "未会員" : (plan === "paid" ? "有料会員" : "無料会員");
    document.querySelectorAll("[data-member-rank]").forEach(function (el) {
      el.textContent = rank;
    });
    document.querySelectorAll("[data-rank-note]").forEach(function (el) {
      if (!user) {
        el.textContent = "無料会員と有料会員、どちらか選んで登録できます。";
      } else if (plan === "paid") {
        el.textContent = "有料会員を利用中です。";
      } else {
        el.innerHTML = "無料会員を利用中です。有料会員へのアップグレードは" +
          '<a href="member.html#upgrade">こちら</a>から';
      }
    });
    var freeBtn = document.querySelector("[data-free-btn]");
    var paidBtn = document.querySelector("[data-paid-btn]");
    var freeBadge = document.querySelector("[data-free-badge]");
    var paidBadge = document.querySelector("[data-paid-badge]");
    if (user && plan !== "paid") {
      if (freeBtn) { freeBtn.textContent = "無料会員を利用中"; freeBtn.removeAttribute("href"); }
      if (freeBadge) freeBadge.hidden = false;
      if (paidBtn) paidBtn.textContent = window.TOGYU_BILLING_ENABLED
        ? "最初の1ヶ月無料で始める" : "最初の1ヶ月無料で始める（申込準備中）";
    }
    if (user && plan === "paid") {
      if (paidBtn) paidBtn.textContent = "有料会員を利用中";
      if (paidBadge) paidBadge.hidden = false;
      if (freeBtn) {
        freeBtn.textContent = window.TOGYU_BILLING_ENABLED
          ? "無料会員に戻すにはマイページから解約" : "無料会員に戻す（準備中）";
        freeBtn.removeAttribute("href");
      }
    }
    var guest = document.querySelector("[data-mypage-guest]");
    var mine = document.querySelector("[data-mypage-mine]");
    if (guest && mine) {
      guest.hidden = !!user;
      mine.hidden = !user;
      if (user) {
        var email = document.querySelector("[data-mypage-email]");
        if (email) email.textContent = user.email;
        var since = document.querySelector("[data-mypage-since]");
        if (since && user.created_at) {
          var d = new Date(user.created_at);
          since.textContent = d.getFullYear() + "年" + (d.getMonth() + 1) +
            "月" + d.getDate() + "日";
        }
      }
    }
  }
  function load() {
    if (!sb) { setRank(null, null); return; }
    sb.auth.getSession().then(function (res) {
      var user = res.data.session ? res.data.session.user : null;
      if (!user) { setRank(null, null); return; }
      sb.from("profiles").select("plan").eq("id", user.id).single()
        .then(function (r) {
          setRank(user, r.data ? r.data.plan : "free");
        }, function () { setRank(user, "free"); });
    });
  }
  var logout = document.querySelector("[data-mypage-logout]");
  if (logout && sb) {
    logout.addEventListener("click", function () {
      sb.auth.signOut().then(function () { window.location.reload(); });
    });
  }
  load();
  if (sb) sb.auth.onAuthStateChange(function () { load(); });
})();
</script>
"""
    member_body = """
<h1>会員登録</h1>
<div class="ai-accuracy member-rank-box">
<strong>現在の会員ランク：<span data-member-rank>確認中…</span></strong>
<p data-rank-note>無料会員と有料会員、どちらか選んで登録できます。</p>
</div>
<div class="paid-features">
<article class="paid-feature">
<h3>無料会員 <span class="badge badge-soon" data-free-badge hidden>利用中</span></h3>
<p><strong>月額0円</strong></p>
<p>対戦表・結果・戦歴の閲覧に加えて、勝敗予想の投票（一人一票）ができます。</p>
<a class="hm-card-link" data-free-btn href="login.html">無料会員に登録する</a>
</article>
<article class="paid-feature" id="upgrade">
<h3>有料会員 <span class="badge badge-soon" data-paid-badge hidden>利用中</span></h3>
<p><strong>月額400円</strong>（最初の1ヶ月は無料）</p>
<p>AI予想、ELOランキング、もし対戦させたら、対戦カード詳細比較、調子グラフ、大会シミュレーション、相性データ、広告なし。</p>
<a class="hm-card-link member-plan-link" href="paid-plan.html">有料会員の内容を見る</a>
<p class="member-start-wrap"><button type="button" class="member-upgrade-btn" data-paid-btn disabled>最初の1ヶ月無料で始める（申込準備中）</button></p>
<p class="ai-note" data-billing-status hidden></p>
</article>
</div>
<p class="ai-note" data-billing-note hidden>※申込画面ではクレジットカード・デビットカードの登録が必要です。最初の30日間は無料で、無料期間中に解約すれば請求は発生しません。解約はマイページからいつでも行えます。</p>
""" + rank_js
    (DIST / "member.html").write_text(
        page("会員登録", member_body, active="member",
             breadcrumb=["会員登録"], body_class="ai-page",
             extra_head_scripts=["billing-config.js"],
             extra_scripts=["billing.js"]),
        encoding="utf-8")

    mypage_body = """
<h1>マイページ</h1>
<div class="auth-box" data-mypage-guest>
<p>マイページを見るにはログインしてください。</p>
<p><a class="button-link" href="login.html">ログイン／会員登録へ</a></p>
</div>
<div class="auth-box" data-mypage-mine hidden>
<p><span class="badge badge-soon">ログイン中</span></p>
<dl class="mypage-info">
<dt>メールアドレス</dt><dd data-mypage-email></dd>
<dt>会員ランク</dt><dd data-member-rank>確認中…</dd>
<dt>登録日</dt><dd data-mypage-since></dd>
</dl>
<p data-rank-note></p>
<div class="hm-card-links mypage-links">
<a class="hm-card-link hm-card-vote" href="vote.html">予想・投票へ</a>
<a class="hm-card-link" href="member.html">会員プランの確認・変更</a>
<a class="hm-card-link" href="paid-plan.html">有料会員の内容</a>
<button type="button" class="hm-card-link" data-billing-portal hidden>お支払い・解約の管理</button>
</div>
<p class="ai-note" data-billing-status hidden></p>
<div class="ai-accuracy" data-push-box>
<button type="button" class="push-head" data-push-toggle aria-expanded="false"><strong>通知設定</strong><span class="push-state" data-push-state>確認中</span><span class="push-chevron" aria-hidden="true">›</span></button>
<div data-push-body hidden>
<p data-push-status>確認中…</p>
<style>
.auth-box button.push-head{display:flex;align-items:center;gap:10px;width:100%;padding:2px 0;background:none;border:0;border-radius:0;color:inherit;font:inherit;text-align:left;cursor:pointer;-webkit-tap-highlight-color:transparent}
.auth-box button.push-head strong{flex:1;margin:0}
.push-state{flex:none;font-size:12px;font-weight:900;line-height:1;padding:6px 10px;border-radius:999px;background:rgba(128,128,128,.25);opacity:.85}
.push-state.is-on{background:#d63a2f;color:#fff;opacity:1}
.push-chevron{flex:none;font-size:22px;font-weight:900;line-height:1;opacity:.65;transition:transform .2s}
.auth-box button.push-head[aria-expanded="true"] .push-chevron{transform:rotate(90deg)}
html[data-theme="light"] .auth-box button.push-head{background:none;border:0;color:inherit}
.push-pref-group{font-size:12px;font-weight:800;letter-spacing:.08em;color:#ffb3ab;margin:14px 0 2px}
.push-pref-row{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:11px 0;border-top:1px solid rgba(128,128,128,.35)}
.push-pref-row b{font-size:15px}
.push-pref-row p{margin:3px 0 0;font-size:12.5px;opacity:.75;line-height:1.55}
.auth-box button.push-pref-sw{flex:none;width:56px;height:32px;border-radius:999px;border:0;background:#8a7a63;position:relative;cursor:pointer;padding:0}
.auth-box button.push-pref-sw::after{content:"";position:absolute;top:3px;left:3px;width:26px;height:26px;border-radius:50%;background:#fff;box-shadow:0 1px 3px rgba(0,0,0,.35);transition:.2s}
.auth-box button.push-pref-sw[aria-checked="true"]{background:#d63a2f}
.auth-box button.push-pref-sw[aria-checked="true"]::after{left:27px}
.auth-box button.push-pref-sw:disabled{opacity:.45;cursor:default}
html[data-theme="light"] .push-pref-group{color:#c0392b}
html[data-theme="light"] .auth-box button.push-pref-sw{background:#c9b99b;border:0}
html[data-theme="light"] .auth-box button.push-pref-sw[aria-checked="true"]{background:#d63a2f}
</style>
<div class="push-pref-row"><div><b>通知全体</b><p>オンにすると種類ごとに選べます</p></div><button type="button" class="push-pref-sw" role="switch" aria-checked="false" aria-label="通知全体" data-push-master disabled></button></div>
<div data-push-prefs hidden>
<p class="push-pref-group">大会の結果</p>
<div class="push-pref-row"><div><b>結果速報（1試合ごと）</b><p>試合の結果が入力されるたびにお知らせ</p></div><button type="button" class="push-pref-sw" role="switch" aria-checked="false" aria-label="結果速報（1試合ごと）" data-push-pref="result_each" disabled></button></div>
<div class="push-pref-row"><div><b>大会結果完成</b><p>全試合終わって結果ページが完成した時だけ</p></div><button type="button" class="push-pref-sw" role="switch" aria-checked="false" aria-label="大会結果完成" data-push-pref="result_done" disabled></button></div>
<p class="push-pref-group">新しい記事</p>
<div class="push-pref-row"><div><b>プログラム公開</b><p>大会プログラムが公開された時</p></div><button type="button" class="push-pref-sw" role="switch" aria-checked="false" aria-label="プログラム公開" data-push-pref="program" disabled></button></div>
<div class="push-pref-row"><div><b>計量結果公開</b><p>計量結果が公開された時</p></div><button type="button" class="push-pref-sw" role="switch" aria-checked="false" aria-label="計量結果公開" data-push-pref="weighin" disabled></button></div>
<div class="push-pref-row"><div><b>その他の記事公開</b><p>お知らせなど、プログラム・計量以外の記事</p></div><button type="button" class="push-pref-sw" role="switch" aria-checked="false" aria-label="その他の記事公開" data-push-pref="article" disabled></button></div>
<p class="push-pref-group">投票</p>
<div class="push-pref-row"><div><b>投票締切リマインド</b><p>締切の1時間前と10分前にお知らせ</p></div><button type="button" class="push-pref-sw" role="switch" aria-checked="false" aria-label="投票締切リマインド" data-push-pref="deadline" disabled></button></div>
<div class="push-pref-row"><div><b>投票受付開始</b><p>新しい大会の予想が始まった時</p></div><button type="button" class="push-pref-sw" role="switch" aria-checked="false" aria-label="投票受付開始" data-push-pref="vote_start" disabled></button></div>
</div>
<p><button type="button" data-push-test hidden>テスト通知を送る</button></p>
</div>
</div>
<section class="prediction-accuracy" data-prediction-accuracy hidden></section>
<p><button type="button" data-mypage-logout>ログアウト</button></p>
</div>
""" + rank_js
    (DIST / "mypage.html").write_text(
        page("マイページ", mypage_body, active="mypage",
             breadcrumb=["マイページ"], body_class="ai-page",
             extra_head_scripts=["billing-config.js"],
             extra_scripts=["billing.js", "vote-meta.js",
                            "prediction-accuracy.js", "push.js"]),
        encoding="utf-8")


def build_admin_page():
    """ゆぴ専用管理ページ（admin.html）。メニューには出さず noindex。
    Jetpack統計風に、今日の表示数を大きく、日別棒グラフ（表示数/訪問者）、
    ページ別PVはタイトル＋表示数＋割合バーで表示する。数字は Supabase の
    admin_stats() RPC が profiles.is_admin = true のログイン中ユーザーに
    だけ返す。タイトル未記録の過去分は assets/page-titles.json で補完。
    計測は assets/auth-nav.js（このページ自体は計測除外）。
    設定手順は ADMIN_SETUP.md / supabase/admin.sql。"""
    body = """
<h1>管理ページ</h1>
<style>
.admin-hero{border:1px solid rgba(128,128,128,.45);border-radius:18px;
padding:18px 16px 12px;background:rgba(128,128,128,.10);margin:14px 0;overflow:hidden}
.admin-hero-label{font-size:13px;font-weight:800;opacity:.75}
.admin-hero-num{font-size:52px;font-weight:900;line-height:1.15}
.admin-hero-sub{font-size:14px;opacity:.85;margin-bottom:8px}
.admin-chart{display:flex;align-items:stretch;gap:3px;height:150px;
margin-top:12px;overflow:hidden}
.admin-bar-col{flex:1 1 0;display:flex;flex-direction:column;align-items:center;
justify-content:flex-end;height:150px;max-height:150px;min-height:0;min-width:0;
border:none;background:none;color:inherit;font:inherit;padding:6px 0 2px;margin:0;
-webkit-appearance:none;appearance:none;
cursor:pointer;border-radius:8px;overflow:hidden;box-sizing:border-box;
-webkit-tap-highlight-color:transparent}
.admin-bar-col:active{background:rgba(128,128,128,.18)}
.admin-bar-col[aria-pressed="true"] .admin-bar-pv::after{content:"";
position:absolute;inset:0;border:2px solid #d9261c;border-radius:4px 4px 0 0;
box-sizing:border-box;pointer-events:none}
.admin-bar-col[aria-pressed="true"] .admin-bar-date{opacity:1;font-weight:900}
.admin-day{margin-top:14px}
.admin-day-head{display:flex;flex-wrap:wrap;gap:8px 16px;align-items:baseline;
margin-bottom:8px}
.admin-day-title{font-size:18px;font-weight:900}
.admin-day-num{font-size:14px;opacity:.9}
.admin-day-num b{font-size:24px;font-weight:900}
.admin-bar-wrap{position:relative;width:100%;max-width:40px;height:104px;
flex:0 0 104px;overflow:hidden}
.admin-bar-pv{position:absolute;bottom:0;left:0;width:100%;background:#ff7a5c;
border-radius:4px 4px 0 0;min-height:2px;max-height:100%}
.admin-bar-vis{position:absolute;bottom:0;left:0;width:100%;
background:#d9261c;border-radius:4px 4px 0 0;min-height:0}
.admin-bar-date{font-size:11px;line-height:14px;height:14px;opacity:.7;margin-top:4px;white-space:nowrap;flex:0 0 14px}
.admin-week-nav{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-top:10px}
.admin-week-nav button{border:1px solid rgba(128,128,128,.55);background:transparent;color:inherit;border-radius:999px;padding:6px 14px;font-weight:800;cursor:pointer}
.admin-week-nav button:disabled{opacity:.35;cursor:default}
.admin-week-range{font-size:12px;font-weight:800;opacity:.8}
.admin-legend{display:flex;gap:16px;font-size:12px;opacity:.85;margin-top:6px}
.admin-legend i{display:inline-block;width:12px;height:12px;border-radius:3px;
margin-right:5px;vertical-align:-1px}
.admin-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));
gap:10px;margin:14px 0}
.admin-card{border:1px solid rgba(128,128,128,.45);border-radius:14px;
padding:14px;background:rgba(128,128,128,.08)}
.admin-card .admin-label{font-size:13px;font-weight:800;opacity:.75}
.admin-card .admin-num{font-size:34px;font-weight:900;line-height:1.25}
.admin-card .admin-sub{font-size:12px;opacity:.75}
.admin-tabs{display:flex;flex-wrap:wrap;gap:8px;margin:10px 0}
.admin-tabs button{border:1px solid rgba(128,128,128,.55);background:transparent;
color:inherit;border-radius:999px;padding:7px 16px;font-weight:800;cursor:pointer}
.admin-tabs button[aria-pressed="true"]{background:#d9261c;border-color:#d9261c;
color:#fff}
.admin-pages{border:1px solid rgba(128,128,128,.45);border-radius:16px;
padding:6px 14px;background:rgba(128,128,128,.08);margin-bottom:12px}
.admin-page-row{padding:10px 0;border-bottom:1px solid rgba(128,128,128,.28)}
.admin-breakdown-grid{display:grid;grid-template-columns:1fr 1fr;gap:0 18px}
.admin-breakdown-grid .admin-page-row{border-bottom:none}
.admin-breakdown-grid .admin-page-row:only-child{grid-column:1/-1}
.admin-page-row:last-child{border-bottom:none}
.admin-page-top{display:flex;justify-content:space-between;gap:12px;
align-items:flex-start}
.admin-page-title{font-weight:700;overflow-wrap:anywhere}
.admin-page-title a{color:inherit;text-decoration:underline;text-underline-offset:3px}
.admin-page-breakdown{font-size:12px;opacity:.8;margin-top:3px;overflow-wrap:anywhere}
.admin-page-path{font-size:11px;opacity:.55;overflow-wrap:anywhere}
.admin-page-count{text-align:right;white-space:nowrap}
.admin-page-count b{font-size:18px}
.admin-page-count span{display:block;font-size:11px;opacity:.65}
.admin-page-bar{height:6px;border-radius:3px;background:rgba(128,128,128,.25);
margin-top:7px;overflow:hidden}
.admin-page-bar i{display:block;height:100%;background:#d9261c;border-radius:3px}
.admin-signup-bar{display:flex;height:6px;border-radius:3px;
background:rgba(128,128,128,.25);margin-top:7px;overflow:hidden}
.admin-signup-bar i{display:block;height:100%}
.admin-member-chart{display:flex;align-items:stretch;gap:2px;overflow-x:auto;
padding:6px 2px 2px;-webkit-overflow-scrolling:touch}
.admin-member-col{flex:1 0 34px;display:flex;flex-direction:column;
align-items:center;border:none;background:none;color:inherit;font:inherit;
padding:4px 0 2px;margin:0;-webkit-appearance:none;appearance:none;
cursor:pointer;border-radius:8px;-webkit-tap-highlight-color:transparent}
.admin-member-col:active{background:rgba(128,128,128,.18)}
.admin-member-col[aria-pressed="true"]{background:rgba(128,128,128,.18)}
.admin-member-col[aria-pressed="true"] .admin-bar-date{opacity:1;
font-weight:900}
.admin-member-up{width:100%;max-width:26px;height:96px;display:flex;
flex-direction:column;justify-content:flex-end}
.admin-member-up i{display:block;width:100%}
.admin-member-up i:first-child{border-radius:4px 4px 0 0}
.admin-member-axis{width:100%;max-width:30px;height:1px;
background:rgba(128,128,128,.65)}
.admin-member-down{width:100%;max-width:26px;height:48px;display:flex;
flex-direction:column;justify-content:flex-start}
.admin-member-down i{display:block;width:100%}
.admin-member-down i:last-child{border-radius:0 0 4px 4px}
.admin-member-detail{font-size:14px;font-weight:800;padding:8px 2px 4px}
.admin-member-legend{display:flex;flex-wrap:wrap;gap:6px 16px;font-size:12px;
opacity:.85;margin-top:6px}
.admin-member-legend i{display:inline-block;width:12px;height:12px;
border-radius:3px;margin-right:5px;vertical-align:-1px}
.admin-member-compare{display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));gap:8px;padding:8px 2px 4px}
.admin-member-compare-item{border:1px solid rgba(128,128,128,.35);border-radius:12px;padding:8px 10px}
.admin-member-compare-item .admin-label{font-size:12px;font-weight:800;opacity:.75}
.admin-member-compare-num{font-size:22px;font-weight:900;line-height:1.3}
.admin-member-compare-diff{font-size:12px;font-weight:800;opacity:.85}
.admin-member-events{padding:6px 2px 10px}
.admin-member-event{display:flex;align-items:center;gap:8px;
padding:5px 0;border-bottom:1px solid rgba(128,128,128,.2);font-size:14px}
.admin-member-event:last-child{border-bottom:none}
.admin-member-event i{display:inline-block;width:12px;height:12px;
border-radius:3px;flex:none}
.admin-member-event-time{font-weight:800;font-variant-numeric:tabular-nums}
.admin-more[hidden]{display:none}
.admin-more{display:block;width:100%;padding:12px;border-radius:999px;
border:1px solid rgba(128,128,128,.55);background:transparent;color:inherit;
font-weight:800;cursor:pointer;margin-bottom:20px}
</style>
<div class="auth-box" data-admin-message>
<p data-admin-status>確認中…</p>
<p data-admin-login hidden><a class="button-link" href="login.html">ログインへ</a></p>
</div>
<div data-admin-main hidden>
<p class="ai-note">30秒ごとに自動更新します。
<button type="button" data-admin-reload>今すぐ更新</button>
<span data-admin-updated></span></p>
<div class="admin-hero">
<div class="admin-hero-label"><span data-admin-hero-label>今日の表示数</span> <span data-admin-today-date></span></div>
<div class="admin-hero-num" data-admin-today-pv>-</div>
<div class="admin-hero-sub">訪問者 <b data-admin-today-visitors>-</b> 人</div>
<div class="admin-chart" data-admin-chart></div>
<div class="admin-week-nav"><button type="button" data-admin-prev-week>‹ 前の週</button><span class="admin-week-range" data-admin-week-range></span><button type="button" data-admin-next-week>次の週 ›</button></div>
<div class="admin-legend">
<span><i style="background:#ff7a5c"></i>表示数</span>
<span><i style="background:#d9261c"></i>訪問者</span>
<span>棒を押すとその日の統計が見られます</span>
</div>
<div class="admin-day" data-admin-day hidden>
<div class="admin-day-head">
<span class="admin-day-title" data-admin-day-title></span>
<span class="admin-day-num">表示数 <b data-admin-day-pv>-</b></span>
<span class="admin-day-num">訪問者 <b data-admin-day-visitors>-</b> 人</span>
</div>
<div class="admin-pages admin-breakdown-grid" data-admin-day-breakdown></div>
<h3 class="section-title">投稿とページ</h3>
<div class="admin-pages" data-admin-day-popular></div>
<button type="button" class="admin-more" data-admin-day-more hidden>さらに表示</button>
</div>
</div>
<div class="admin-grid">
<div class="admin-card"><div class="admin-label">今サイトを見てる人数</div>
<div class="admin-num" data-admin-now-visitors>-</div>
<div class="admin-sub">直近5分</div></div>
<div class="admin-card"><div class="admin-label">今ログイン中数</div>
<div class="admin-num" data-admin-now-logged-in>-</div>
<div class="admin-sub">直近5分・ログイン中</div></div>
<div class="admin-card"><div class="admin-label">会員数（合計）</div>
<div class="admin-num" data-admin-members-total>-</div>
<div class="admin-sub">本人・無料招待を除く</div></div>
<div class="admin-card"><div class="admin-label">無料会員</div>
<div class="admin-num" data-admin-members-free>-</div>
<div class="admin-sub">本人・無料招待を除く</div></div>
<div class="admin-card"><div class="admin-label">有料会員</div>
<div class="admin-num" data-admin-members-paid>-</div>
<div class="admin-sub">本人・無料招待を除く</div></div>
</div>
<p class="ai-note" data-admin-members-excluded></p>
<h2 class="section-title">会員の増減（日別）</h2>
<div class="admin-grid">
<div class="admin-card"><div class="admin-label">今日の無料登録</div>
<div class="admin-num" data-admin-signup-today-free>-</div>
<div class="admin-sub">本人・無料招待を除く</div></div>
<div class="admin-card"><div class="admin-label">今日の有料登録</div>
<div class="admin-num" data-admin-signup-today-paid>-</div>
<div class="admin-sub">本人・無料招待を除く</div></div>
<div class="admin-card"><div class="admin-label">今日の無料退会</div>
<div class="admin-num" data-admin-signup-today-free-cancel>-</div>
<div class="admin-sub">本人・無料招待を除く</div></div>
<div class="admin-card"><div class="admin-label">今日の有料退会</div>
<div class="admin-num" data-admin-signup-today-paid-cancel>-</div>
<div class="admin-sub">本人・無料招待を除く</div></div>
</div>
<div class="admin-tabs" role="group" aria-label="会員の増減の期間">
<button type="button" data-admin-signup-period="7" aria-pressed="true">7日</button>
<button type="button" data-admin-signup-period="30" aria-pressed="false">30日</button>
<button type="button" data-admin-signup-period="0" aria-pressed="false">全期間</button>
</div>
<div class="admin-pages" data-admin-signups></div>
<div class="admin-member-legend">
<span><i style="background:#3a7bd5"></i>無料登録</span>
<span><i style="background:#e08a00"></i>有料登録</span>
<span><i style="background:#8a8a8a"></i>無料退会</span>
<span><i style="background:#d9261c"></i>有料退会</span>
<span>棒を押すとその日の内訳が見られます</span>
</div>
<h2 class="section-title">訪問者の内訳</h2>
<div class="admin-tabs" role="group" aria-label="期間">
<button type="button" data-admin-period="popular_today" aria-pressed="true">今日</button>
<button type="button" data-admin-period="popular_week" aria-pressed="false">過去7日</button>
<button type="button" data-admin-period="popular_all" aria-pressed="false">全期間</button>
</div>
<div class="admin-pages admin-breakdown-grid" data-admin-breakdown></div>
<p class="ai-note">未会員・無料会員・有料会員・無料招待の表示回数と人数です。
0回の区分は表示しません。本人の閲覧は数に入りません。</p>
<h2 class="section-title">投稿とページ</h2>
<div class="admin-pages" data-admin-popular></div>
<button type="button" class="admin-more" data-admin-more hidden>さらに表示</button>
<p class="ai-note">タイトルを押すとそのページが開きます。ページ別は上位50ページまで。計測は管理ページ導入後からで、
このページ自体は数に入りません。</p>
</div>
<script>
(function () {
  var sb = window.togyuSupabase;
  var statusEl = document.querySelector("[data-admin-status]");
  var loginEl = document.querySelector("[data-admin-login]");
  var mainEl = document.querySelector("[data-admin-main]");
  var messageEl = document.querySelector("[data-admin-message]");
  var moreBtn = document.querySelector("[data-admin-more]");
  var stats = null;
  var period = "popular_today";
  var timer = null;
  var showCount = 10;
  var pageTitles = {};
  var selectedDate = null;
  var dayStats = null;
  var dayShowCount = 10;
  var weekOffset = 0;
  var dayMoreBtn = document.querySelector("[data-admin-day-more]");
  var signupStats = null;
  var signupPeriod = 7;
  var signupOffset = 0;
  var signupSelectedDate = null;
  // タイトル未記録の過去分は、ビルド時に生成した path→title 対応表で補完する
  fetch("assets/page-titles.json").then(function (r) {
    return r.ok ? r.json() : {};
  }).then(function (j) {
    pageTitles = j || {};
    if (stats) renderPopular();
    if (dayStats) renderDayPopular();
  }).catch(function () {});

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }
  function num(v) { return (v == null ? 0 : v).toLocaleString("ja-JP"); }
  function set(sel, v) {
    var el = document.querySelector(sel);
    if (el) el.textContent = v;
  }
  function dateLabel(d) {
    var p = String(d || "").split("-");
    return p.length === 3 ? (Number(p[1]) + "/" + Number(p[2])) : String(d || "");
  }
  function titleOf(r) {
    return r.title || pageTitles[r.path] ||
      pageTitles[r.path.replace(/index\.html$/, "")] ||
      (r.path.slice(-1) === "/" ? pageTitles[r.path + "index.html"] : "") ||
      r.path;
  }
  function allDays() {
    return (stats && (stats.last_56_days || stats.last_14_days ||
      stats.last_7_days)) || [];
  }
  function weekDays() {
    var days = allDays();
    var end = days.length - weekOffset * 7;
    var start = Math.max(0, end - 7);
    return days.slice(start, end);
  }
  function renderChart() {
    var all = allDays();
    var maxOffset = Math.max(0, Math.ceil(all.length / 7) - 1);
    if (weekOffset > maxOffset) weekOffset = maxOffset;
    var days = weekDays();
    var max = 1;
    days.forEach(function (d) { max = Math.max(max, d.page_views || 0); });
    document.querySelector("[data-admin-chart]").innerHTML =
      days.map(function (d) {
        var pvH = Math.round((d.page_views || 0) / max * 100);
        var visH = Math.round((d.visitors || 0) / max * 100);
        var pressed = selectedDate === d.date ? "true" : "false";
        return '<button type="button" class="admin-bar-col" data-admin-day-btn="' +
          esc(d.date) + '" aria-pressed="' + pressed + '" aria-label="' +
          esc(dateLabel(d.date)) + "の統計を見る" + '" title="' +
          esc(dateLabel(d.date)) +
          " 表示数" + num(d.page_views) + " 訪問者" + num(d.visitors) + '">' +
          '<div class="admin-bar-wrap">' +
          '<div class="admin-bar-pv" style="height:' + pvH + '%"></div>' +
          '<div class="admin-bar-vis" style="height:' + visH + '%"></div>' +
          '</div><div class="admin-bar-date">' + esc(dateLabel(d.date)) + "</div></button>";
      }).join("");
    var range = document.querySelector("[data-admin-week-range]");
    if (range) range.textContent = days.length
      ? dateLabel(days[0].date) + " 〜 " + dateLabel(days[days.length - 1].date)
      : "";
    var prev = document.querySelector("[data-admin-prev-week]");
    var next = document.querySelector("[data-admin-next-week]");
    if (prev) prev.disabled = weekOffset >= maxOffset;
    if (next) next.disabled = weekOffset <= 0;
  }
  var segmentLabels = {guest: "未会員", free: "無料会員", paid: "有料会員",
    complimentary: "無料招待"};
  var segmentColors = {guest: "#8a8a8a", free: "#3a7bd5", paid: "#d9261c",
    complimentary: "#e08a00"};
  function renderBreakdown() {
    var key = period.replace("popular_", "breakdown_");
    var rows = stats ? stats[key] : null;
    var box = document.querySelector("[data-admin-breakdown]");
    if (!box) return;
    if (!rows) {
      box.innerHTML = '<div class="admin-page-row">' +
        "内訳はSQL（admin.sql）再実行後に表示されます</div>";
      return;
    }
    rows = rows.filter(function (r) { return (r.page_views || 0) > 0; });
    if (!rows.length) {
      box.innerHTML = '<div class="admin-page-row">まだ記録がありません</div>';
      return;
    }
    var max = Math.max.apply(null, rows.map(function (r) {
      return r.page_views || 0;
    })) || 1;
    box.innerHTML = rows.map(function (r) {
      var pct = Math.max(2, Math.round((r.page_views || 0) / max * 100));
      var color = segmentColors[r.segment] || "#d9261c";
      return '<div class="admin-page-row"><div class="admin-page-top">' +
        '<div class="admin-page-title">' +
        esc(segmentLabels[r.segment] || r.segment) + "</div>" +
        '<div class="admin-page-count"><b>' + num(r.page_views) + "回</b>" +
        "<span>" + num(r.visitors) + "人</span></div></div>" +
        '<div class="admin-page-bar"><i style="width:' + pct +
        "%;background:" + color + '"></i></div></div>';
    }).join("");
  }
  function renderPopular() {
    var rows = (stats && stats[period]) || [];
    var box = document.querySelector("[data-admin-popular]");
    if (!rows.length) {
      box.innerHTML = '<div class="admin-page-row">まだ記録がありません</div>';
      moreBtn.hidden = true;
      return;
    }
    var max = rows[0].page_views || 1;
    box.innerHTML = rows.slice(0, showCount).map(function (r) {
      var pct = Math.max(2, Math.round((r.page_views || 0) / max * 100));
      var href = r.path.charAt(0) === "/" ? r.path : "/" + r.path;
      var parts = [];
      [["guest", "未会員"], ["free", "無料会員"], ["paid", "有料会員"],
       ["complimentary", "無料招待"]]
        .forEach(function (seg) {
          var pv = r[seg[0] + "_page_views"];
          if (pv) parts.push(seg[1] + " " + num(pv) + "回・" +
            num(r[seg[0] + "_visitors"]) + "人");
        });
      var breakdown = parts.length
        ? '<div class="admin-page-breakdown">（' + esc(parts.join("／")) +
          "）</div>"
        : "";
      return '<div class="admin-page-row"><div class="admin-page-top">' +
        '<div><div class="admin-page-title"><a href="' + esc(href) +
        '" target="_blank" rel="noopener">' + esc(titleOf(r)) + "</a></div>" +
        '<div class="admin-page-path">' + esc(r.path) + "</div>" +
        breakdown + "</div>" +
        '<div class="admin-page-count"><b>' + num(r.page_views) + "</b>" +
        "<span>訪問者 " + num(r.visitors) + "</span></div></div>" +
        '<div class="admin-page-bar"><i style="width:' + pct + '%"></i></div>' +
        "</div>";
    }).join("");
    moreBtn.hidden = rows.length <= showCount;
  }
  function heroLabel(d) {
    var today = stats && stats.today && stats.today.date;
    if (!d || d === today) return "今日の表示数";
    var p = String(today || "").split("-");
    if (p.length === 3) {
      var y = new Date(Number(p[0]), Number(p[1]) - 1, Number(p[2]) - 1);
      var ys = y.getFullYear() + "-" +
        ("0" + (y.getMonth() + 1)).slice(-2) + "-" +
        ("0" + y.getDate()).slice(-2);
      if (d === ys) return "昨日の表示数";
    }
    var q = String(d).split("-");
    return q.length === 3
      ? (Number(q[1]) + "月" + Number(q[2]) + "日の表示数")
      : "表示数";
  }
  function renderHero() {
    if (!stats) return;
    if (!selectedDate) {
      set("[data-admin-hero-label]", "今日の表示数");
      set("[data-admin-today-date]",
          stats.today && stats.today.date
            ? "（" + dateLabel(stats.today.date) + "）" : "");
      set("[data-admin-today-pv]", num(stats.today && stats.today.page_views));
      set("[data-admin-today-visitors]",
          num(stats.today && stats.today.visitors));
      return;
    }
    var days = allDays();
    var day = null;
    days.forEach(function (d) { if (d.date === selectedDate) day = d; });
    var pv = dayStats ? dayStats.page_views : (day && day.page_views);
    var vis = dayStats ? dayStats.visitors : (day && day.visitors);
    set("[data-admin-hero-label]", heroLabel(selectedDate));
    set("[data-admin-today-date]", "（" + dateLabel(selectedDate) + "）");
    set("[data-admin-today-pv]", pv == null ? "-" : num(pv));
    set("[data-admin-today-visitors]", vis == null ? "-" : num(vis));
  }
  function fullDateLabel(d) {
    var p = String(d || "").split("-");
    return p.length === 3
      ? (p[0] + "年" + Number(p[1]) + "月" + Number(p[2]) + "日")
      : String(d || "");
  }
  function renderDayBreakdown() {
    var box = document.querySelector("[data-admin-day-breakdown]");
    if (!box) return;
    var rows = ((dayStats && dayStats.breakdown) || [])
      .filter(function (r) { return (r.page_views || 0) > 0; });
    if (!rows.length) {
      box.innerHTML = '<div class="admin-page-row">この日の記録はありません</div>';
      return;
    }
    var max = Math.max.apply(null, rows.map(function (r) {
      return r.page_views || 0;
    })) || 1;
    box.innerHTML = rows.map(function (r) {
      var pct = Math.max(2, Math.round((r.page_views || 0) / max * 100));
      var color = segmentColors[r.segment] || "#d9261c";
      return '<div class="admin-page-row"><div class="admin-page-top">' +
        '<div class="admin-page-title">' +
        esc(segmentLabels[r.segment] || r.segment) + "</div>" +
        '<div class="admin-page-count"><b>' + num(r.page_views) + "回</b>" +
        "<span>" + num(r.visitors) + "人</span></div></div>" +
        '<div class="admin-page-bar"><i style="width:' + pct +
        "%;background:" + color + '"></i></div></div>';
    }).join("");
  }
  function renderDayPopular() {
    var box = document.querySelector("[data-admin-day-popular]");
    if (!box) return;
    var rows = (dayStats && dayStats.popular) || [];
    if (!rows.length) {
      box.innerHTML = '<div class="admin-page-row">この日の記録はありません</div>';
      if (dayMoreBtn) dayMoreBtn.hidden = true;
      return;
    }
    var max = rows[0].page_views || 1;
    box.innerHTML = rows.slice(0, dayShowCount).map(function (r) {
      var pct = Math.max(2, Math.round((r.page_views || 0) / max * 100));
      var href = r.path.charAt(0) === "/" ? r.path : "/" + r.path;
      var parts = [];
      [["guest", "未会員"], ["free", "無料会員"], ["paid", "有料会員"],
       ["complimentary", "無料招待"]]
        .forEach(function (seg) {
          var pv = r[seg[0] + "_page_views"];
          if (pv) parts.push(seg[1] + " " + num(pv) + "回・" +
            num(r[seg[0] + "_visitors"]) + "人");
        });
      var breakdown = parts.length
        ? '<div class="admin-page-breakdown">（' + esc(parts.join("／")) +
          "）</div>"
        : "";
      return '<div class="admin-page-row"><div class="admin-page-top">' +
        '<div><div class="admin-page-title"><a href="' + esc(href) +
        '" target="_blank" rel="noopener">' + esc(titleOf(r)) + "</a></div>" +
        '<div class="admin-page-path">' + esc(r.path) + "</div>" +
        breakdown + "</div>" +
        '<div class="admin-page-count"><b>' + num(r.page_views) + "</b>" +
        "<span>訪問者 " + num(r.visitors) + "</span></div></div>" +
        '<div class="admin-page-bar"><i style="width:' + pct + '%"></i></div>' +
        "</div>";
    }).join("");
    if (dayMoreBtn) dayMoreBtn.hidden = rows.length <= dayShowCount;
  }
  function renderDay() {
    var box = document.querySelector("[data-admin-day]");
    if (!box) return;
    if (!selectedDate) { box.hidden = true; return; }
    box.hidden = false;
    set("[data-admin-day-title]", fullDateLabel(selectedDate) + "の統計");
    set("[data-admin-day-pv]", num(dayStats && dayStats.page_views));
    set("[data-admin-day-visitors]", num(dayStats && dayStats.visitors));
    renderHero();
    renderDayBreakdown();
    renderDayPopular();
  }
  function selectDay(date) {
    if (selectedDate === date) {
      selectedDate = null;
      dayStats = null;
      renderChart();
      renderHero();
      renderDay();
      return;
    }
    selectedDate = date;
    dayStats = null;
    dayShowCount = 10;
    renderChart();
    renderHero();
    var box = document.querySelector("[data-admin-day]");
    if (box) box.hidden = false;
    set("[data-admin-day-title]", fullDateLabel(date) + "の統計");
    set("[data-admin-day-pv]", "-");
    set("[data-admin-day-visitors]", "-");
    var bd = document.querySelector("[data-admin-day-breakdown]");
    if (bd) bd.innerHTML = '<div class="admin-page-row">読み込み中…</div>';
    var pop = document.querySelector("[data-admin-day-popular]");
    if (pop) pop.innerHTML = "";
    if (dayMoreBtn) dayMoreBtn.hidden = true;
    if (!sb) return;
    sb.rpc("admin_day_stats", {p_date: date}).then(function (r) {
      if (selectedDate !== date) return;
      if (r.error || !r.data) {
        dayStats = null;
        if (bd) bd.innerHTML = '<div class="admin-page-row">' +
          "その日の統計はSQL（admin.sql）再実行後に表示されます</div>";
        return;
      }
      dayStats = r.data;
      renderDay();
    }, function () {
      if (selectedDate !== date) return;
      if (bd) bd.innerHTML = '<div class="admin-page-row">' +
        "読み込めませんでした。もう一度棒を押してください</div>";
    });
  }
  function renderSignups(signups) {
    var box = document.querySelector("[data-admin-signups]");
    if (!box) return;
    if (signups) signupStats = signups;
    if (!signupStats) {
      set("[data-admin-signup-today-free]", "-");
      set("[data-admin-signup-today-paid]", "-");
      set("[data-admin-signup-today-free-cancel]", "-");
      set("[data-admin-signup-today-paid-cancel]", "-");
      box.innerHTML = '<div class="admin-page-row">' +
        "会員の増減はSQL（退会数-20261227.sql）実行後に表示されます</div>";
      return;
    }
    var today = signupStats.today || {};
    var hasCancel = today.free_cancel != null || today.paid_cancel != null;
    set("[data-admin-signup-today-free]", num(today.free));
    set("[data-admin-signup-today-paid]", num(today.paid));
    set("[data-admin-signup-today-free-cancel]",
        hasCancel ? num(today.free_cancel) : "-");
    set("[data-admin-signup-today-paid-cancel]",
        hasCancel ? num(today.paid_cancel) : "-");
    var allRows = (signupStats.days || signupStats.last_7_days || []).slice();
    if (signupPeriod !== 7 && !signupStats.days) {
      box.innerHTML = '<div class="admin-page-row">' +
        "30日・全期間はSQL（退会数-20261227.sql）実行後に表示されます</div>";
      return;
    }
    if (!allRows.length) {
      box.innerHTML = '<div class="admin-page-row">まだ記録がありません</div>';
      return;
    }
    var rows = allRows, prevRows = [];
    if (signupPeriod > 0) {
      var endIdx = allRows.length - signupOffset * signupPeriod;
      if (endIdx < 1) { signupOffset = 0; endIdx = allRows.length; }
      rows = allRows.slice(Math.max(0, endIdx - signupPeriod), endIdx);
      prevRows = allRows.slice(Math.max(0, endIdx - signupPeriod * 2),
                               Math.max(0, endIdx - signupPeriod));
    }
    if (!signupSelectedDate ||
        !rows.some(function (r) { return r.date === signupSelectedDate; })) {
      signupSelectedDate = rows[rows.length - 1].date;
    }
    function totals(list) {
      var t = {free: 0, paid: 0, free_cancel: 0, paid_cancel: 0};
      list.forEach(function (r) {
        t.free += r.free || 0; t.paid += r.paid || 0;
        t.free_cancel += r.free_cancel || 0;
        t.paid_cancel += r.paid_cancel || 0;
      });
      return t;
    }
    var curTotals = totals(rows), prevTotals = totals(prevRows);
    var prevLabel = signupPeriod === 7 ? "前の週" :
      (signupPeriod === 30 ? "前の30日" : "");
    var compareHtml = '<div class="admin-member-compare">' +
      [["free", "無料登録"], ["paid", "有料登録"],
       ["free_cancel", "無料退会"], ["paid_cancel", "有料退会"]]
      .map(function (k) {
        var diff = "";
        if (signupPeriod > 0 && prevRows.length === signupPeriod) {
          var d = curTotals[k[0]] - prevTotals[k[0]];
          diff = '<div class="admin-member-compare-diff">' + prevLabel +
            " " + num(prevTotals[k[0]]) + "人（" +
            (d > 0 ? "+" : "") + d + "）</div>";
        } else if (signupPeriod > 0) {
          diff = '<div class="admin-member-compare-diff">' + prevLabel +
            "はSQL（時刻表示-20261229.sql）実行後に表示されます</div>";
        }
        return '<div class="admin-member-compare-item">' +
          '<div class="admin-label">' +
          (signupPeriod > 0 ? "この" + signupPeriod + "日 " : "全期間 ") +
          k[1] + '</div><div class="admin-member-compare-num">' +
          num(curTotals[k[0]]) + "人</div>" + diff + "</div>";
      }).join("") + "</div>";
    var navHtml = "";
    if (signupPeriod > 0) {
      var maxOffset = signupPeriod === 7 ? 52 : 12;
      navHtml = '<div class="admin-week-nav">' +
        '<button type="button" data-admin-signup-prev' +
        (signupOffset >= maxOffset ? " disabled" : "") + ">‹ " +
        (signupPeriod === 7 ? "前の週" : "前の30日") + "</button>" +
        '<span class="admin-week-range">' +
        esc(dateLabel(rows[0].date)) + " 〜 " +
        esc(dateLabel(rows[rows.length - 1].date)) + "</span>" +
        '<button type="button" data-admin-signup-next' +
        (signupOffset <= 0 ? " disabled" : "") + ">" +
        (signupPeriod === 7 ? "次の週" : "次の30日") + " ›</button></div>";
    }
    var maxUp = 1, maxDown = 1;
    rows.forEach(function (r) {
      maxUp = Math.max(maxUp, (r.free || 0) + (r.paid || 0));
      maxDown = Math.max(maxDown,
        (r.free_cancel || 0) + (r.paid_cancel || 0));
    });
    var sel = null;
    rows.forEach(function (r) {
      if (r.date === signupSelectedDate) sel = r;
    });
    function seg(v, max, h, color) {
      var px = v ? Math.max(3, Math.round(v / max * h)) : 0;
      return '<i style="height:' + px + "px;background:" + color + '"></i>';
    }
    var eventKinds = {free: ["無料登録", "#3a7bd5"],
      paid: ["有料登録", "#e08a00"], free_cancel: ["無料退会", "#8a8a8a"],
      paid_cancel: ["有料退会", "#d9261c"]};
    var eventsHtml;
    if (Array.isArray(sel.events)) {
      eventsHtml = '<div class="admin-member-events">' +
        (sel.events.length ? sel.events.map(function (ev) {
          var k = eventKinds[ev.kind] || [ev.kind, "#8a8a8a"];
          return '<div class="admin-member-event">' +
            '<span class="admin-member-event-time">' + esc(ev.time) +
            '</span><i style="background:' + k[1] + '"></i><span>' +
            esc(k[0]) + "</span></div>";
        }).join("") :
          '<div class="admin-member-event">この日の登録・退会はありません</div>') +
        "</div>";
    } else {
      eventsHtml = '<div class="admin-page-row">' +
        "時刻はSQL（時刻表示-20261229.sql）実行後に表示されます</div>";
    }
    box.innerHTML =
      '<div class="admin-member-detail">' +
      esc(dateLabel(sel.date)) +
      (today.date === sel.date ? "（今日）" : "") +
      "　無料登録 " + num(sel.free) + "人／有料登録 " + num(sel.paid) +
      "人／無料退会 " + num(sel.free_cancel) +
      "人／有料退会 " + num(sel.paid_cancel) + "人</div>" +
      compareHtml + navHtml +
      '<div class="admin-member-chart" data-admin-member-chart>' +
      rows.map(function (r) {
        var pressed = r.date === signupSelectedDate ? "true" : "false";
        return '<button type="button" class="admin-member-col" ' +
          'data-admin-member-btn="' + esc(r.date) +
          '" aria-pressed="' + pressed + '" aria-label="' +
          esc(dateLabel(r.date)) + "の内訳を見る" + '" title="' +
          esc(dateLabel(r.date)) + " 無料登録" + num(r.free) +
          " 有料登録" + num(r.paid) + " 無料退会" + num(r.free_cancel) +
          " 有料退会" + num(r.paid_cancel) + '">' +
          '<span class="admin-member-up">' +
          seg(r.paid || 0, maxUp, 96, "#e08a00") +
          seg(r.free || 0, maxUp, 96, "#3a7bd5") + "</span>" +
          '<span class="admin-member-axis"></span>' +
          '<span class="admin-member-down">' +
          seg(r.free_cancel || 0, maxDown, 48, "#8a8a8a") +
          seg(r.paid_cancel || 0, maxDown, 48, "#d9261c") + "</span>" +
          '<span class="admin-bar-date">' + esc(dateLabel(r.date)) +
          "</span></button>";
      }).join("") + "</div>" + eventsHtml +
      (hasCancel ? "" :
        '<div class="admin-page-row">' +
        "退会数はSQL（退会数-20261227.sql）実行後に表示されます</div>");
    var chart = box.querySelector("[data-admin-member-chart]");
    if (chart) chart.scrollLeft = chart.scrollWidth;
  }
  function loadSignups() {
    if (!sb) return;
    var periodAtLoad = signupPeriod;
    var offsetAtLoad = signupOffset;
    var fetchDays = periodAtLoad > 0
      ? periodAtLoad * (offsetAtLoad + 2) : 0;
    sb.rpc("admin_signup_stats", {p_days: fetchDays}).then(function (sr) {
      if (periodAtLoad !== signupPeriod ||
          offsetAtLoad !== signupOffset) return;
      if (!sr.error && sr.data) { renderSignups(sr.data); return; }
      // SQL未実行（引数なし旧RPCのみ）の場合は従来の7日表示に落とす
      sb.rpc("admin_signup_stats").then(function (fr) {
        if (periodAtLoad !== signupPeriod ||
            offsetAtLoad !== signupOffset) return;
        renderSignups(!fr.error && fr.data ? fr.data : null);
      }, function () { renderSignups(null); });
    }, function () { renderSignups(null); });
  }
  function render() {
    if (!stats) return;
    set("[data-admin-now-visitors]", num(stats.now && stats.now.visitors));
    set("[data-admin-now-logged-in]", num(stats.now && stats.now.logged_in));
    renderHero();
    set("[data-admin-members-total]", num(stats.members && stats.members.total));
    set("[data-admin-members-free]", num(stats.members && stats.members.free));
    set("[data-admin-members-paid]", num(stats.members && stats.members.paid));
    set("[data-admin-members-excluded]",
        stats.members && stats.members.excluded != null
          ? "会員数は本人と無料招待を除いています（除外 " +
            num(stats.members.excluded) + " アカウント）"
          : "");
    renderChart();
    renderBreakdown();
    renderPopular();
    var t = new Date();
    set("[data-admin-updated]", "（" + t.getHours() + ":" +
        ("0" + t.getMinutes()).slice(-2) + ":" +
        ("0" + t.getSeconds()).slice(-2) + " 更新）");
  }
  function showMessage(text, showLogin) {
    mainEl.hidden = true;
    messageEl.hidden = false;
    statusEl.textContent = text;
    loginEl.hidden = !showLogin;
  }
  function load() {
    if (!sb) { showMessage("読み込めませんでした。再読み込みしてください。", false); return; }
    sb.auth.getSession().then(function (res) {
      var user = res.data.session ? res.data.session.user : null;
      if (!user) {
        showMessage("管理ページを見るにはログインしてください。", true);
        return null;
      }
      return sb.rpc("admin_stats");
    }).then(function (r) {
      if (!r) return;
      if (r.error || !r.data) {
        showMessage("このアカウントでは管理ページを見られません。" +
          "管理者として登録されていないか、設定がまだ完了していません。", false);
        return;
      }
      stats = r.data;
      messageEl.hidden = true;
      mainEl.hidden = false;
      render();
      loadSignups();
      if (selectedDate && sb) {
        var d = selectedDate;
        sb.rpc("admin_day_stats", {p_date: d}).then(function (dr) {
          if (selectedDate === d && !dr.error && dr.data) {
            dayStats = dr.data;
            renderDay();
          }
        }, function () {});
      }
      if (!timer) timer = window.setInterval(load, 30000);
    }, function () {
      showMessage("読み込めませんでした。再読み込みしてください。", false);
    });
  }
  document.querySelectorAll("[data-admin-period]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      period = btn.getAttribute("data-admin-period");
      showCount = 10;
      document.querySelectorAll("[data-admin-period]").forEach(function (b) {
        b.setAttribute("aria-pressed", b === btn ? "true" : "false");
      });
      renderBreakdown();
      renderPopular();
    });
  });
  moreBtn.addEventListener("click", function () {
    showCount += 20;
    renderPopular();
  });
  if (dayMoreBtn) dayMoreBtn.addEventListener("click", function () {
    dayShowCount += 20;
    renderDayPopular();
  });
  document.querySelectorAll("[data-admin-signup-period]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      signupPeriod = Number(btn.getAttribute("data-admin-signup-period"));
      signupOffset = 0;
      signupSelectedDate = null;
      document.querySelectorAll("[data-admin-signup-period]").forEach(function (b) {
        b.setAttribute("aria-pressed", b === btn ? "true" : "false");
      });
      loadSignups();
    });
  });
  var signupsEl = document.querySelector("[data-admin-signups]");
  if (signupsEl) signupsEl.addEventListener("click", function (e) {
    if (!e.target.closest) return;
    if (e.target.closest("[data-admin-signup-prev]")) {
      signupOffset += 1;
      signupSelectedDate = null;
      loadSignups();
      return;
    }
    if (e.target.closest("[data-admin-signup-next]")) {
      if (signupOffset > 0) signupOffset -= 1;
      signupSelectedDate = null;
      loadSignups();
      return;
    }
    var btn = e.target.closest("[data-admin-member-btn]");
    if (btn) {
      signupSelectedDate = btn.getAttribute("data-admin-member-btn");
      renderSignups(null);
    }
  });
  var chartEl = document.querySelector("[data-admin-chart]");
  if (chartEl) chartEl.addEventListener("click", function (e) {
    var btn = e.target.closest
      ? e.target.closest("[data-admin-day-btn]") : null;
    if (btn) selectDay(btn.getAttribute("data-admin-day-btn"));
  });
  var prevWeekBtn = document.querySelector("[data-admin-prev-week]");
  if (prevWeekBtn) prevWeekBtn.addEventListener("click", function () {
    weekOffset += 1; renderChart();
  });
  var nextWeekBtn = document.querySelector("[data-admin-next-week]");
  if (nextWeekBtn) nextWeekBtn.addEventListener("click", function () {
    if (weekOffset > 0) weekOffset -= 1;
    renderChart();
  });
  var reloadBtn = document.querySelector("[data-admin-reload]");
  if (reloadBtn) reloadBtn.addEventListener("click", load);
  load();
  if (sb) sb.auth.onAuthStateChange(function () { load(); });
})();
</script>
"""
    (DIST / "admin.html").write_text(
        page("管理ページ", body, active="admin",
             breadcrumb=["管理ページ"], body_class="ai-page",
             noindex=True),
        encoding="utf-8")


def build_tokushoho():
    """特定商取引法に基づく表記（B案：請求があれば遅滞なく開示）。
    ゆぴ決定 2026-12-12。開示請求はフォームから自動送信する方式を予定し、
    実名・住所・電話番号はサイトやリポジトリには載せず、サーバー側の
    秘密設定（Supabase Secrets）にのみ保存し、Edge Function
    send-tokushoho-disclosure が開示メールを自動送信する。"""
    rows = [
        ("販売業者", "徳之島闘牛サイト運営者"),
        ("所在地・電話番号",
         "請求があれば、表示事項を記載した電子メールを遅滞なく提供します。"
         "下の開示請求フォームからご請求ください。"),
        ("問い合わせ先", "下の開示請求フォームからご請求ください。"),
        ("販売価格", "有料会員 月額400円（税込）。最初の1ヶ月（30日間）は無料です。"),
        ("商品代金以外の必要料金", "インターネット接続料金等は利用者の負担となります。"),
        ("支払方法", "クレジットカード・デビットカード（Stripe）"),
        ("支払時期",
         "申込後30日間は無料です。無料期間終了後は、毎月の更新日に自動で決済されます。"),
        ("提供時期", "申込完了後ただちに利用できます。"),
        ("継続契約・解約",
         "解約手続きをするまで毎月自動更新されます。解約はマイページからいつでも行え、"
         "次回更新日までに手続きすれば次回以降の請求は発生しません。"
         "無料期間中に解約した場合、請求は発生しません。"),
        ("返金",
         "デジタルコンテンツの性質上、決済後の返金は行いません。"
         "月の途中で解約した場合の日割り返金も行いません"
         "（解約後も次回更新日までは利用できます）。"),
    ]
    body = "<h1>特定商取引法に基づく表記</h1>" + "".join(
        f'<h2 class="section-title">{esc(k)}</h2><p class="lead">{esc(v)}</p>'
        for k, v in rows) + """
<h2 class="section-title">開示請求フォーム</h2>
<p class="lead">所在地・電話番号等の表示事項は、メールアドレスを入力して請求いただくと、電子メールで遅滞なく提供します。</p>
<form class="auth-box" id="tokushoho-form">
<p><label for="tokushoho-email">メールアドレス</label><br>
<input type="email" id="tokushoho-email" autocomplete="email" required placeholder="example@example.com"></p>
<p class="tokushoho-honeypot" aria-hidden="true"><label>ウェブサイト<input type="text" id="tokushoho-website" tabindex="-1" autocomplete="off"></label></p>
<p><button type="submit" class="primary" id="tokushoho-submit">表示事項の開示を請求する</button></p>
<p class="auth-message" id="tokushoho-status" aria-live="polite" hidden></p>
</form>
"""
    out = DIST / "tokushoho"
    out.mkdir(parents=True, exist_ok=True)
    (out / "index.html").write_text(
        page("特定商取引法に基づく表記", body, depth=1,
             breadcrumb=["特定商取引法に基づく表記"],
             extra_scripts=["tokushoho.js"]), encoding="utf-8")


def build_terms():
    """利用規約。有料会員の料金・解約・返金は特商法ページの表記と一致させる。
    運営者の実名・住所・電話番号はここにも書かない（開示請求方式）。"""
    sections = [
        ("第1条（適用）",
         "本規約は、徳之島闘牛サイト（togyu.net。以下「当サイト」）が提供する"
         "サービスの利用条件を定めるものです。当サイトを利用する方（以下「利用者」）は、"
         "本規約に同意したものとみなします。"),
        ("第2条（サービス内容）",
         "当サイトは、徳之島闘牛大会の対戦表・結果・各牛の戦歴等の情報提供、"
         "勝敗予想の投票、および有料会員向けのデータコンテンツ"
         "（AI予想、ELOランキング、もし対戦させたら、対戦カード詳細比較、"
         "調子グラフ、大会シミュレーション、相性データ等）を提供します。"
         "対戦表・結果・戦歴等の閲覧は、会員登録なしで自由に行えます。"),
        ("第3条（会員登録）",
         "勝敗予想の投票と有料コンテンツの利用には会員登録が必要です。"
         "会員には無料会員と有料会員があります。登録の際は、正確なメールアドレスを"
         "入力してください。登録情報に変更があった場合は、速やかに更新してください。"
         "運営者は、虚偽の情報による登録や本規約に違反する登録を、"
         "拒否または取り消すことがあります。"),
        ("第4条（有料会員）",
         "有料会員の料金は月額400円（税込）です。申込後最初の1ヶ月（30日間）は"
         "無料で利用でき、無料期間中もクレジットカード・デビットカードの登録が必要です。"
         "無料期間の終了後は、解約手続きをするまで毎月自動更新され、"
         "毎月の更新日に登録されたクレジットカード・デビットカードへ自動で決済されます。"
         "決済はStripeを通じて行われ、当サイトがカード情報を保持することはありません。"),
        ("第4条の2（解約・返金）",
         "解約はマイページからいつでも行えます。解約した場合、契約は現在の"
         "請求期間の終了時に終了し、それまでは有料コンテンツを利用できます。"
         "次回更新日までに解約すれば、次回以降の請求は発生しません。"
         "無料期間中に解約した場合、請求は発生しません。"
         "デジタルコンテンツの性質上、決済後の返金および月の途中で解約した場合の"
         "日割り返金は行いません。決済が確認できない場合、運営者は有料コンテンツの"
         "提供を停止することがあります。"),
        ("第5条（勝敗予想の投票）",
         "投票はログインした会員のみ、一人一票まで行えます。投票の締切は"
         "各大会日の対戦開始時間とし、締切までは投票の変更・取り消しができます。"
         "締切前は、支持率は投票済みの方にのみ表示し、投票数は表示しません。"
         "締切後は、支持率と投票数をすべての方に公開します。"
         "投票は娯楽・参考のためのものであり、金銭の授受を伴うものではありません。"),
        ("第6条（有料コンテンツ・AI予想について）",
         "AI予想、ELOランキング、大会シミュレーション等の有料コンテンツは、"
         "過去の戦歴等のデータに基づく参考情報です。的中や正確性を保証するものでは"
         "ありません。掲載される勝率・確率等は、把握できている戦歴の範囲で"
         "計算したもので、未確認の戦歴は含まれていません。"
         "これらの情報を利用した判断は、利用者自身の責任で行ってください。"),
        ("第7条（禁止事項）",
         "利用者は、以下の行為を行ってはなりません。"
         "（1）不正な投票、複数アカウントの作成等、投票結果を操作する行為、"
         "（2）アカウントの貸与・譲渡・共有、"
         "（3）当サイトのコンテンツ（戦歴データ、AI予想等の有料コンテンツを含む）の"
         "無断転載・再配布・販売、"
         "（4）当サイトの運営を妨害する行為、不正アクセス、"
         "（5）法令または公序良俗に反する行為、"
         "（6）その他、運営者が不適切と判断する行為。"
         "違反が確認された場合、運営者は事前の通知なくアカウントの停止・削除等の"
         "措置を行うことがあります。"),
        ("第8条（アカウントの管理）",
         "利用者は、自己の責任でアカウントとパスワードを管理してください。"
         "アカウントの不正使用により生じた損害について、運営者は責任を負いません。"),
        ("第9条（サービスの変更・停止）",
         "運営者は、事前の通知なく、当サイトの内容の変更、追加、停止または終了を"
         "行うことがあります。システムの保守、障害、その他やむを得ない事由により、"
         "サービスを一時的に停止することがあります。"),
        ("第10条（免責）",
         "当サイトに掲載する対戦表・結果・戦歴等の情報は、正確な掲載に努めますが、"
         "その完全性・正確性を保証するものではありません。大会の日程・対戦カード等は"
         "変更されることがあります。当サイトの利用により利用者に生じた損害について、"
         "運営者の故意または重過失による場合を除き、運営者は責任を負いません。"),
        ("第10条の2（広告について）",
         "当サイトでは、Amazonアソシエイトを利用しています。"
         "Amazonのアソシエイトとして、当サイトは適格販売により収入を得ています。"
         "有料会員の方には広告を表示しません。"),
        ("第11条（規約の変更）",
         "運営者は、必要に応じて本規約を変更することがあります。変更後の規約は、"
         "当サイトに掲載した時点から効力を生じます。変更後に当サイトを利用した"
         "場合、利用者は変更後の規約に同意したものとみなします。"),
        ("第12条（準拠法・管轄）",
         "本規約は日本法に準拠します。当サイトに関して紛争が生じた場合、"
         "運営者の所在地を管轄する裁判所を第一審の専属的合意管轄裁判所とします。"),
    ]
    body = "<h1>利用規約</h1>" + "".join(
        f'<h2 class="section-title">{esc(k)}</h2><p class="lead">{esc(v)}</p>'
        for k, v in sections) + """
<p class="lead">制定日：2026年12月12日</p>
"""
    out = DIST / "terms"
    out.mkdir(parents=True, exist_ok=True)
    (out / "index.html").write_text(
        page("利用規約", body, depth=1,
             breadcrumb=["利用規約"]), encoding="utf-8")


def build_privacy():
    """プライバシーポリシー。現行サイト https://togyu.net/privacy-policy/ から
    移行（広告に関する記述は、ゆぴ指定で今は書かない）。URLも現行と同じ形。"""
    body = """
<h1>プライバシーポリシー</h1>
<h2 class="section-title">個人情報の利用目的</h2>
<p class="lead">当ブログでは、お問い合わせや記事へのコメントの際、名前やメールアドレス等の個人情報を入力いただく場合がございます。</p>
<p class="lead">取得した個人情報は、お問い合わせに対する回答や必要な情報を電子メールなどでご連絡する場合に利用させていただくものであり、これらの目的以外では利用いたしません。</p>
<h2 class="section-title">アクセス解析について</h2>
<p class="lead">当サイトでは、閲覧状況の把握のために自前のアクセス計測を行っています。ページの表示時に、閲覧したページと、ブラウザに保存されるランダムな訪問者IDを記録します。訪問者IDは同じ端末・同じブラウザでの再訪問を同一の訪問者として数えるためのもので、氏名やメールアドレス等の個人情報とは紐づけておらず、個人を特定するものではありません。ブラウザの履歴やサイトデータを削除すると訪問者IDも削除されます。</p>
<h2 class="section-title">コメントについて</h2>
<p class="lead">当ブログへのコメントを残す際に、IP アドレスを収集しています。</p>
<p class="lead">これはブログの標準機能としてサポートされている機能で、スパムや荒らしへの対応以外にこのIPアドレスを使用することはありません。</p>
<p class="lead">なお、全てのコメントは管理人が事前にその内容を確認し、承認した上での掲載となります。あらかじめご了承ください。</p>
<h2 class="section-title">会員登録・認証について</h2>
<p class="lead">当サイトの会員登録の際、メールアドレスを取得します。取得したメールアドレスは、会員認証、勝敗予想の投票、有料会員の管理、および必要な連絡のために利用します。パスワードは認証基盤側で安全に管理され、運営者が平文で保持することはありません。</p>
<p class="lead">会員登録の確認メールやパスワード再設定メール等の認証メールは、メール送信サービス「Resend」を通じて送信されます。</p>
<h2 class="section-title">決済について</h2>
<p class="lead">有料会員の決済は、決済サービス「Stripe」を通じて処理されます。カード情報はStripeが管理し、当サイトがカード情報を取得・保持することはありません。当サイトでは、契約状態の管理に必要な範囲で、Stripeの顧客IDや契約状況等の情報を保持します。</p>
<h2 class="section-title">投票データについて</h2>
<p class="lead">勝敗予想の投票内容は、アカウントに紐づけて保持します。投票結果の公開は、締切前は支持率を投票済みの方にのみ表示し、締切後に支持率と投票数を公開する形で行い、個人が特定される形で公開することはありません。</p>
<h2 class="section-title">通知について</h2>
<p class="lead">投票締切リマインド通知をオンにした方については、通知の送信に必要な端末の購読情報（通知先を識別する情報）を保持し、締切リマインドの送信にのみ利用します。マイページからいつでもオフにできます。</p>
<h2 class="section-title">開示請求フォームについて</h2>
<p class="lead">特定商取引法に基づく表示事項の開示請求フォームで入力いただいたメールアドレスは、開示事項を記載したメールの送信と、不正利用防止のための送信回数の記録にのみ利用します。</p>
<h2 class="section-title">第三者提供・委託について</h2>
<p class="lead">取得した個人情報は、法令に基づく場合を除き、本人の同意なく第三者に提供することはありません。ただし、サービス運営に必要な範囲で、会員認証・データベース（Supabase）、サイト公開（GitHub Pages）、認証メール送信（Resend）、決済（Stripe）等の外部サービスを利用しており、これらのサービスに必要な情報が送信されることがあります。</p>
<h2 class="section-title">個人情報の開示・訂正・削除について</h2>
<p class="lead">本人からの個人情報の開示・訂正・削除等の請求があった場合は、本人確認のうえ、合理的な範囲で速やかに対応します。</p>
<h2 class="section-title">広告について</h2>
<p class="lead">当サイトでは、Amazonアソシエイトを利用しています。広告配信事業者は、利用者の興味に応じた広告を表示するために Cookie を使用することがあります。Cookie を無効にする方法や広告配信事業者のプライバシーポリシーについては、各事業者のサイトをご確認ください。有料会員の方には広告を表示しません。Amazonのアソシエイトとして、当サイトは適格販売により収入を得ています。</p>
"""
    out = DIST / "privacy-policy"
    out.mkdir(parents=True, exist_ok=True)
    (out / "index.html").write_text(
        page("プライバシーポリシー", body, depth=1,
             breadcrumb=["プライバシーポリシー"]), encoding="utf-8")


def build_page_titles():
    """dist/assets/page-titles.json（path→title）を生成する。

    管理ページのページ別PVで、タイトル未記録の過去分（計測に
    document.title 保存を入れる前の記録）も記事タイトルで表示するための
    補完用対応表。全HTMLページの <title> から末尾の
    「| 徳之島闘牛サイト」を除いて収録する。"""
    titles = {}
    for path in sorted(DIST.rglob("*.html")):
        m = re.search(r"<title>(.*?)</title>",
                      path.read_text(encoding="utf-8"), re.S)
        if not m:
            continue
        title = html.unescape(m.group(1)).strip()
        title = re.sub(r"\s*\|\s*徳之島闘牛サイト\s*$", "", title)
        rel = path.relative_to(DIST).as_posix()
        if rel == "index.html":
            titles["/"] = title
            titles["/index.html"] = title
        elif rel.endswith("/index.html"):
            titles["/" + rel[:-len("index.html")]] = title
            titles["/" + rel] = title
        else:
            titles["/" + rel] = title
    out = DIST / "assets" / "page-titles.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(titles, ensure_ascii=False,
                              separators=(",", ":"), sort_keys=True),
                   encoding="utf-8")
    print(f"page titles: {len(titles)}")


# ---------------------------------------------------------------- メイン
def main():
    bulls = load_bulls()
    matches = load_matches()
    tournaments = load_tournaments()

    DATA_DIR.mkdir(exist_ok=True)
    (DATA_DIR / "bulls.json").write_text(
        json.dumps(bulls, ensure_ascii=False, indent=1), encoding="utf-8")
    (DATA_DIR / "matches.json").write_text(
        json.dumps(matches, ensure_ascii=False, indent=1), encoding="utf-8")

    # iPhoneホーム画面用アイコン image.png は、バイナリpush不可のため
    # ゆぴがGitHubのdist/へ直接アップロードしたもの。ローカルにコピーが
    # ある場合はdist作り直しで消さずに引き継ぐ（無くてもリポジトリ側の
    # ファイルはsnapshot pushで削除されない）。
    touch_icon = DIST / "image.png"
    touch_icon_bytes = touch_icon.read_bytes() if touch_icon.exists() else None
    hero_existing = DIST / "image.jpeg"
    hero_existing_bytes = (hero_existing.read_bytes()
                           if hero_existing.exists() else None)
    if DIST.exists():
        shutil.rmtree(DIST)
    DIST.mkdir(parents=True)
    if touch_icon_bytes is not None:
        (DIST / "image.png").write_bytes(touch_icon_bytes)
    # 背景写真 image.jpeg は2026-12-14のドメイン切り替え時に旧WordPress
    # 参照が切れて消えたため、原本を source-assets/ に控えてある。
    # dist作り直しでも必ず戻す（GitHub側のdist/image.jpegが公開版）。
    hero_photo = ROOT / "source-assets" / "image.jpeg"
    if hero_photo.exists():
        shutil.copy(hero_photo, DIST / "image.jpeg")
    elif hero_existing_bytes is not None:
        # source-assets/ はリポジトリに無いため、CIビルドでは既存distの
        # 背景写真を引き継ぐ（消すとホーム背景が無くなる）
        (DIST / "image.jpeg").write_bytes(hero_existing_bytes)
    shutil.copy(ROOT / "style.css", DIST / "style.css")
    # サイトアイコン（闘牛イラスト。バイナリpush不可のためSVG＋data URI埋め込み）
    shutil.copy(ROOT / "favicon.svg", DIST / "favicon.svg")
    # ホーム画面追加（PWA）用マニフェスト
    shutil.copy(ROOT / "manifest.webmanifest", DIST / "manifest.webmanifest")
    # Web Push（投票締切リマインド通知）用 Service Worker。ルート直下必須
    shutil.copy(ROOT / "sw.js", DIST / "sw.js")
    # モックアップ類は公開版では無効化し、トップへのリダイレクトに置き換える
    # （snapshot pushではリポジトリの旧ファイルを削除できないため上書き方式。
    #   元テンプレートは templates/ に残る）
    for _name in ("mockup.html", "renewal-mockup.html", "home-mockup.html"):
        (DIST / _name).write_text(
            '<!DOCTYPE html>\n<html lang="ja"><head><meta charset="utf-8">'
            '<meta name="robots" content="noindex">'
            '<meta http-equiv="refresh" content="0; url=./">'
            '<link rel="canonical" href="./">'
            '<title>徳之島闘牛サイト</title></head>'
            '<body><p><a href="./">トップページ</a>へ移動します。</p></body></html>\n',
            encoding="utf-8")
    # 旧WordPressカテゴリURL等（Googleサイトリンクに残っているもの）を
    # 新サイト内の該当ページへ転送する。旧サイトへは飛ばさない。
    _redirects = {
        "category/プログラム": "/programitiran/",
        "category/結果": "/programitiran/",
        "category/予想ページ": "/vote.html",
        "category/歴代チャンピオン": "/rekidai.html",
        "category/計量結果": "/keiryoitiran/",
        "category/program": "/programitiran/",
        "category/result": "/programitiran/",
        "program": "/programitiran/",
        "result": "/programitiran/",
    }
    for _path, _dest in _redirects.items():
        _dir = DIST / _path
        _dir.mkdir(parents=True, exist_ok=True)
        (_dir / "index.html").write_text(
            '<!DOCTYPE html>\n<html lang="ja"><head><meta charset="utf-8">'
            '<meta name="robots" content="noindex">'
            f'<meta http-equiv="refresh" content="0; url={_dest}">'
            f'<link rel="canonical" href="https://togyu.net{_dest}">'
            '<title>徳之島闘牛サイト</title></head>'
            f'<body><p><a href="{_dest}">こちら</a>へ移動します。</p></body></html>\n',
            encoding="utf-8")
    shutil.copytree(ROOT / "assets", DIST / "assets")
    (DIST / "data").mkdir()
    shutil.copy(DATA_DIR / "bulls.json", DIST / "data" / "bulls.json")
    shutil.copy(DATA_DIR / "matches.json", DIST / "data" / "matches.json")

    programs, prog_stats, prog_unmatched = load_programs(bulls)
    (DATA_DIR / "programs.json").write_text(
        json.dumps(programs, ensure_ascii=False, indent=1), encoding="utf-8")

    programs_by_date = {}
    for prog in programs:
        if prog.get("date") and len(prog["date"]) == 8:
            dk = (int(prog["date"][:4]), int(prog["date"][4:6]), int(prog["date"][6:8]))
            programs_by_date[dk] = prog
    build_push_meta(build_vote_meta(bulls, matches))
    by_date = build_result_pages(matches, tournaments, programs_by_date)
    program_dates = build_program_pages(programs, by_date, tournaments)
    # 本体ホームはホーム強化モックアップ構成（ゆぴ確認・反映指示 2026-12-12）。
    # モックアップページは公開準備でリダイレクト化済み（上記）。
    build_home_page(bulls, matches, tournaments, by_date, program_dates,
                    programs_by_date)
    build_bull_pages(bulls, matches, programs)
    build_search()
    build_tournaments(tournaments, by_date, program_dates)
    build_weighin_pages(tournaments, by_date, program_dates)
    build_vote_login(matches, bulls, programs_by_date)
    build_ai_yosou(bulls, matches, programs_by_date)
    build_elo_ranking(bulls, matches)
    build_moshi_taisen(bulls, matches)
    build_taisen_hikaku(bulls, matches, programs_by_date)
    build_choushi_graph(bulls, matches)
    build_taikai_simulation(bulls, matches, programs_by_date)
    build_aishou_data(bulls, matches)
    build_paid_plan()
    build_member_pages()
    build_admin_page()
    build_rekidai(program_dates)
    build_tokushoho()
    build_terms()
    build_privacy()
    build_page_titles()

    print(f"bulls: {len(bulls)} / matches: {len(matches)} / tournaments: {len(tournaments)}"
          f" / result pages: {len(by_date)} / program pages: {len(program_dates)}")
    matched = sum(v for k, v in prog_stats.items()
                  if k not in ("unmatched", "ambiguous", "empty"))
    print(f"program cells matched: {matched} / unmatched: {len(prog_unmatched)}"
          f" {dict(prog_stats)}")
    print(f"output: {DIST}")


if __name__ == "__main__":
    main()
