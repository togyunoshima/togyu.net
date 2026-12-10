#!/usr/bin/env python3
# togyu.net 新サイト 静的ビルドスクリプト
# データソース: ~/workspace/togyu-master/ の確定版CSV
# 出力: data/*.json と dist/ 以下の静的HTML一式
# 使い方: python3 build.py
import csv
import html
import json
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = Path.home() / "workspace" / "togyu-master"
DATA_DIR = ROOT / "data"
DIST = ROOT / "dist"

# テスト投稿（戦歴ページではないため除外）
EXCLUDE_BULL_IDS = {"8510"}

ERA = {"令和": 2018, "平成": 1988, "昭和": 1925}


def parse_jp_date(s):
    # '令和8年9月19日' -> (2026, 9, 19)。日がない場合は day=0。パース不可は None。
    if not s:
        return None
    m = re.match(r"(令和|平成|昭和)(\d+)年(\d+)月(?:(\d+)日)?", s.strip())
    if not m:
        return None
    era, y, mo, d = m.groups()
    return (ERA[era] + int(y), int(mo), int(d) if d else 0)


def esc(s):
    return html.escape(str(s or ""), quote=True)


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
                "old_url": row["戦歴ページURL"].strip(),
            })
    return bulls


def load_matches():
    matches = []
    path = SRC / "senreki-data" / "matches_unified.csv"
    with open(path, encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            matches.append({
                "date": row["日時"].strip(),
                "date_key": parse_jp_date(row["日時"]),
                "place": row["場所"].strip(),
                "a_id": row["牛A投稿ID"].strip(),
                "a_name": row["牛A表記"].strip(),
                "b_id": row["牛B投稿ID"].strip(),
                "b_name": row["牛B表記"].strip(),
                "winner": row["勝者"].strip(),
                "time": row["対戦タイム"].strip(),
                "note": row["備考"].strip(),
            })
    return matches


def load_tournaments():
    # posts_inventory からプログラム/結果の投稿を日時順に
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
            items.append({
                "title": row["タイトル"].strip(),
                "url": row["URL"].strip(),
                "kind": kind,
                "date_key": date_key,
                "published": row["公開日"].strip(),
            })
    items.sort(key=lambda x: x["date_key"] or (0, 0, 0), reverse=True)
    return items


# ---------------------------------------------------------------- HTML部品
def page(title, body, depth=0):
    prefix = "../" * depth
    return f"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)} | 徳之島闘牛サイト</title>
<link rel="stylesheet" href="{prefix}style.css">
</head>
<body>
<header>
  <div class="site-title"><a href="{prefix}index.html">徳之島闘牛サイト</a></div>
  <nav>
    <a href="{prefix}index.html">トップ</a>
    <a href="{prefix}tournaments.html">対戦表・結果</a>
    <a href="{prefix}search.html">戦歴検索</a>
    <a href="{prefix}vote.html">予想・投票</a>
    <a href="{prefix}login.html">ログイン</a>
  </nav>
</header>
<main>
{body}
</main>
<footer><p>徳之島闘牛サイト（新サイト構築中）</p></footer>
</body>
</html>
"""


def bull_link(bid, name, depth=1):
    if bid:
        prefix = "../" * depth
        return f'<a href="{prefix}bulls/{esc(bid)}.html">{esc(name)}</a>'
    return esc(name)


# ---------------------------------------------------------------- ページ生成
def build_index(matches, tournaments):
    results = [t for t in tournaments if t["kind"] == "結果"][:5]
    rows = "\n".join(
        f'<li><a href="{esc(t["url"])}">{esc(t["title"])}</a></li>' for t in results
    )
    dates = sorted({m["date"] for m in matches if m["date_key"]},
                   key=lambda d: parse_jp_date(d), reverse=True)[:5]
    recent = "\n".join(
        f"<li>{esc(d)}（{sum(1 for m in matches if m['date'] == d)}試合）</li>"
        for d in dates)
    body = f"""
<h1>徳之島闘牛サイト</h1>
<p>徳之島の闘牛大会の対戦表・結果と、各牛の戦歴を掲載しています。閲覧は自由です（ログイン不要）。</p>
<section>
<h2>メニュー</h2>
<ul>
  <li><a href="tournaments.html">対戦表・結果の一覧</a></li>
  <li><a href="search.html">牛の戦歴を検索する</a>（改名した牛も元の名前で検索できます）</li>
  <li><a href="vote.html">予想・投票</a>（投票にはログインが必要です）</li>
</ul>
</section>
<section>
<h2>最新の結果</h2>
<ul>
{rows}
</ul>
</section>
<section>
<h2>最近の大会（戦歴データより）</h2>
<ul>
{recent}
</ul>
</section>
"""
    (DIST / "index.html").write_text(page("トップ", body), encoding="utf-8")


def build_bull_pages(bulls, matches):
    out = DIST / "bulls"
    out.mkdir(parents=True, exist_ok=True)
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
        for m, side in mine:
            if m["winner"] == "引き分け":
                result = "引き分け"
                draw += 1
            elif (m["winner"] == "A") == (side == "A"):
                result = "勝ち"
                win += 1
            else:
                result = "負け"
                lose += 1
            if side == "A":
                opp = bull_link(m["b_id"], m["b_name"])
            else:
                opp = bull_link(m["a_id"], m["a_name"])
            trs.append(
                f"<tr><td>{esc(m['date'])}</td><td>{esc(m['place'])}</td>"
                f"<td>{opp}</td><td>{result}</td><td>{esc(m['time'])}</td></tr>"
            )
        former_html = ""
        if b["former"]:
            former_html = f"<p>元名：{esc(' / '.join(b['former']))}</p>"
        body = f"""
<h1>{esc(b['name'])}</h1>
{former_html}
<p>戦績：{win}勝 {lose}敗 {draw}分（全{len(mine)}試合）</p>
<table>
<thead><tr><th>日時</th><th>場所</th><th>相手</th><th>勝敗</th><th>対戦タイム</th></tr></thead>
<tbody>
{chr(10).join(trs)}
</tbody>
</table>
<p><a href="../search.html">戦歴検索に戻る</a></p>
"""
        (out / f"{b['id']}.html").write_text(
            page(b["name"] + " の戦歴", body, depth=1), encoding="utf-8")


def read_template(name):
    return (ROOT / "templates" / name).read_text(encoding="utf-8")


def build_search():
    body = read_template("search_body.html")
    (DIST / "search.html").write_text(page("戦歴検索", body), encoding="utf-8")


def build_tournaments(tournaments):
    trs = []
    for t in tournaments:
        dk = t["date_key"]
        date_str = f"{dk[0]}年{dk[1]}月{dk[2]}日" if dk else ""
        trs.append(
            f'<tr><td>{esc(date_str)}</td><td>{esc(t["kind"])}</td>'
            f'<td><a href="{esc(t["url"])}">{esc(t["title"])}</a></td></tr>'
        )
    body = f"""
<h1>対戦表・結果の一覧</h1>
<p>リンク先は現行サイト（togyu.net）のページです。新サイトへの移行に合わせて順次置き換えます。</p>
<table>
<thead><tr><th>開催日</th><th>種別</th><th>大会名</th></tr></thead>
<tbody>
{chr(10).join(trs)}
</tbody>
</table>
"""
    (DIST / "tournaments.html").write_text(page("対戦表・結果", body), encoding="utf-8")


def build_vote_login():
    vote_body = read_template("vote_body.html")
    (DIST / "vote.html").write_text(page("予想・投票", vote_body), encoding="utf-8")
    login_body = read_template("login_body.html")
    (DIST / "login.html").write_text(page("ログイン", login_body), encoding="utf-8")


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

    if DIST.exists():
        shutil.rmtree(DIST)
    DIST.mkdir(parents=True)
    shutil.copy(ROOT / "style.css", DIST / "style.css")
    (DIST / "data").mkdir()
    shutil.copy(DATA_DIR / "bulls.json", DIST / "data" / "bulls.json")
    shutil.copy(DATA_DIR / "matches.json", DIST / "data" / "matches.json")

    build_index(matches, tournaments)
    build_bull_pages(bulls, matches)
    build_search()
    build_tournaments(tournaments)
    build_vote_login()

    print(f"bulls: {len(bulls)} / matches: {len(matches)} / tournaments: {len(tournaments)}")
    print(f"output: {DIST}")


if __name__ == "__main__":
    main()
