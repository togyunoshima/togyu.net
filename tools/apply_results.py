#!/usr/bin/env python3
"""結果入力（Googleスプレッドシート／Excel）を togyu.net の元データへ変換する。

大会当日の運用:
  1. ゆぴが結果入力スプレッドシート（tools/result_sheet.json）の
     「勝敗」「対戦タイム」だけ入れて「入れたよ」と言う
     （Excel版も予備として同じ変換に使える）
  2. このスクリプトを dry-run（既定）で実行し、確認表示を見る
  3. 問題なければ --apply で元データを更新する
  4. build.py でビルドして実物確認 → ゆぴ確認 → 公開（公開は別手順）

更新するもの:
  - togyu-master/senreki-data/matches_unified.csv へ試合行を追加
    （既存データの約束事どおり、勝者は常にA側。西勝ちでもA=勝者。
      引き分けだけ勝者欄が「引き分け」。不戦勝はタイム欄が「不戦勝」）
  - 新規デビュー牛を togyu-master/togyu-bull-master.csv へ追加
    （IDは下の NEW_BULLS 設定 9001〜9013。事前登録はしない）
  - togyu-master/export/posts_inventory.csv へ結果投稿行を追加
  - data/upcoming.json から data/vote_archive.json へ大会を移動
    （移さないとAI予想等が終わった大会を再予想してしまう）
  - タイトル戦（全島一・中量級・軽量級・ミニ軽量級の争奪戦/決定戦）は
    data/rekidai/*.txt へ歴代王者1行を追加（防衛はNo.なし、交代は採番。
    全島一は従来どおりNo.なし。成人杯は対象外）

戦歴表記は入力表ではなく upcoming.json の牛名を正とする
（投票ページの結果表示が名前照合のため）。入力表の牛名が食い違う場合は
既知の旧表記（NAME_CORRECTIONS）以外はエラーで止まる。

二重実行防止: 既に archive へ移っている大会、同じ日付・同じ牛の組の
試合行、同じ結果URLの投稿行、同じ日付の歴代王者行がある場合は
何も書かずにエラーで止まる。

使い方:
  python3 tools/apply_results.py --google-sheet --sheet-date 2026-12-30  # dry-run
  python3 tools/apply_results.py --google-sheet --sheet-date 2026-12-30 --apply
  python3 tools/apply_results.py <結果Excel> [<結果Excel> ...]          # Excel予備
  python3 tools/apply_results.py --sheet-json <値JSON> --sheet-date 2026-12-30
      # yamがconnectorで読み取った値をJSONに落とした場合の入口（検証用）

隔離検証用に --site-dir / --master-dir で対象を差し替えられる。
"""
import argparse
import csv
import datetime
import io
import json
import pathlib
import re
import shutil
import subprocess
import sys


HOME = pathlib.Path.home()
DEFAULT_SITE = pathlib.Path(__file__).resolve().parent.parent
DEFAULT_MASTER = HOME / "workspace" / "togyu-master"
JST = datetime.timezone(datetime.timedelta(hours=9))

# 新規デビュー牛13頭のID採番（2026-12-22リハーサル案を固定）。
# 既存IDは旧WordPress投稿ID（最大8435、テスト8510は除外）なので9000番台を使う。
# マスタ本体への登録は大会当日、結果が来てから（空ページを事前に作らない）。
NEW_BULLS = [
    ("9001", "HOPE KIZAMI"),
    ("9002", "靁 Raihou 宝"),          # 全体が牛名。「宝」だけにしない
    ("9004", "友心トガイ"),
    ("9005", "天海地"),
    ("9006", "楓佳トガイ彪雅"),
    ("9007", "かずゆきホワイトドラゴン"),  # 全体が牛名、スペースなし
    ("9008", "心四兄弟"),
    ("9009", "北天バンビ"),
    ("9010", "戦勝白虎"),              # 「戦闘白虎」は入力ミス（ゆぴ訂正済み）
    ("9011", "昇力号"),
    ("9012", "闘天山"),                # デビュー扱い
    ("9013", "黒砲"),
]

# 入力側に残っていた旧表記 -> upcoming.json の正しい表記
NAME_CORRECTIONS = {
    "戦闘白虎": "戦勝白虎",
    "かずゆき ホワイトドラゴン": "かずゆきホワイトドラゴン",
}

# upcoming表記 -> 投稿ID（改名・表記違いでマスタ現在名と一致しない牛）
NAME_ID_OVERRIDES = {
    "成人記念ライト": "918",    # 成人記念ライト（元 らいとパンダ。ゆぴ確認 2027-01-01）
    "二代目 友心花形": "1034",   # 現在名 二代目 友人花形（改名の可能性）
    "進撃 赤荒嵐": "2986",       # 現在名 赤荒嵐（元 RED BULL）
    "TYSON": "1409",             # 現在名 Tyson
}

# 番付の階級 -> 歴代王者テキスト（ミニ軽量級を軽量級より先に判定する）
TITLE_CLASSES = [
    ("ミニ軽量級", "minirekidai.txt"),
    ("軽量級", "keiryokyurekidai.txt"),
    ("中量級", "tyuryokyurekidai.txt"),
    ("全島一", "zentoitirekidai.txt"),
]

WINNER_JP = {"東の勝ち": "east", "西の勝ち": "west", "引き分け": "draw"}
TIME_RE = re.compile(r"^\d+分\d{2}秒$")


def era_date(date_str):
    y, mo, d = (int(x) for x in date_str.split("-"))
    if y >= 2019:
        return f"令和{y - 2018}年{mo}月{d}日"
    if y >= 1989:
        return f"平成{y - 1988}年{mo}月{d}日"
    return f"昭和{y - 1925}年{mo}月{d}日"


def read_csv_rows(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        return reader.fieldnames, list(reader)


def append_csv_text(path, fieldnames, rows):
    """既存ファイルの末尾へ行を足した全文を返す（書き込みは呼び出し側）。"""
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fieldnames)
    for row in rows:
        writer.writerow(row)
    existing = path.read_bytes()
    if existing and not existing.endswith(b"\n"):
        existing += b"\r\n"
    return existing + buf.getvalue().encode("utf-8")


def read_excel(path):
    """結果Excelから大会情報と対戦行を読む。"""
    import openpyxl  # Excel予備入口だけが使う（自動更新CIでは不要）
    wb = openpyxl.load_workbook(path, data_only=True)
    if "入力用" not in wb.sheetnames:
        raise SystemExit(f"エラー: {path.name} に「入力用」シートがありません")
    ws = wb["入力用"]
    info = {}
    header_row = None
    headers = {}
    for row in ws.iter_rows(values_only=False):
        values = [c.value for c in row]
        if values and values[0] in ("大会名", "日付", "場所"):
            info[values[0]] = next((v for v in values[1:] if v), "")
        if values and values[0] == "No.":
            header_row = row[0].row
            headers = {str(v).strip(): i for i, v in enumerate(values) if v}
            break
    if header_row is None:
        raise SystemExit(f"エラー: {path.name} に対戦表の見出し行（No.）がありません")
    for col in ("番付", "東・牛名", "西・牛名", "勝敗", "対戦タイム"):
        if col not in headers:
            raise SystemExit(f"エラー: {path.name} に「{col}」列がありません")
    rows = {}
    for row in ws.iter_rows(min_row=header_row + 1, values_only=True):
        no = row[0]
        if isinstance(no, float) and no.is_integer():
            no = int(no)
        if not isinstance(no, int):
            continue
        rows[no] = {
            "banzuke": (row[headers["番付"]] or ""),
            "east": str(row[headers["東・牛名"]] or "").strip(),
            "west": str(row[headers["西・牛名"]] or "").strip(),
            "winner_jp": str(row[headers["勝敗"]] or "").strip(),
            "time": str(row[headers["対戦タイム"]] or "").strip(),
        }
    # 大会日: ファイル名先頭8桁を優先し、無ければ日付欄（令和○年○月○日）
    date_str = None
    m = re.match(r"(\d{4})(\d{2})(\d{2})", path.name)
    if m:
        date_str = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    else:
        m = re.search(r"(令和|平成|昭和)(元|\d+)年(\d+)月(\d+)日",
                      str(info.get("日付", "")))
        if m:
            base = {"令和": 2018, "平成": 1988, "昭和": 1925}[m.group(1)]
            y = base + (1 if m.group(2) == "元" else int(m.group(2)))
            date_str = f"{y:04d}-{int(m.group(3)):02d}-{int(m.group(4)):02d}"
    if not date_str:
        raise SystemExit(f"エラー: {path.name} の大会日が分かりません"
                         "（ファイル名先頭に YYYYMMDD を付けてください）")
    return {"path": path, "source": path.name, "date": date_str,
            "info": info, "rows": rows}



SHEET_CONFIG = pathlib.Path(__file__).resolve().parent / "result_sheet.json"
GWS_CLI = "/opt/hatch/bin/hatch_gws_cli"


def read_sheet_values(values, date_str, source):
    """スプレッドシートの値（2次元配列）から大会情報と対戦行を読む。

    タブ構成: 1行目タイトル、大会名：/日付：/場所：を含む情報行、
    見出し行（No. から始まる）、対戦行。列順は見出し名で判定するので
    勝敗・対戦タイムが左側にあってもよい。
    """
    info = {}
    header_idx = None
    headers = {}
    for i, row in enumerate(values):
        cells = [str(v).strip() if v is not None else "" for v in row]
        for cell in cells:
            for label in ("大会名", "日付", "場所"):
                if cell.startswith(label + "：") and label not in info:
                    # 「日付：令和8年12月30日（2026-12-30）　開始時間：…　場所：…」
                    # のような複合行から各項目を取り出す
                    m = re.search(label + r"：([^　]+)", cell)
                    if m:
                        info[label] = m.group(1).strip()
        if cells and cells[0] == "No.":
            header_idx = i
            headers = {v: j for j, v in enumerate(cells) if v}
            break
    if header_idx is None:
        raise SystemExit(f"エラー: {source} に対戦表の見出し行（No.）がありません")
    for col in ("番付", "東・牛名", "西・牛名", "勝敗", "対戦タイム"):
        if col not in headers:
            raise SystemExit(f"エラー: {source} に「{col}」列がありません")

    def cell(row, col):
        j = headers[col]
        return str(row[j]).strip() if j < len(row) and row[j] is not None else ""

    rows = {}
    for row in values[header_idx + 1:]:
        if not row:
            continue
        no_raw = str(row[0]).strip() if row[0] is not None else ""
        if not no_raw.isdigit():
            continue
        if not cell(row, "東・牛名") or not cell(row, "西・牛名"):
            continue
        rows[int(no_raw)] = {
            "banzuke": cell(row, "番付"),
            "east": cell(row, "東・牛名"),
            "west": cell(row, "西・牛名"),
            "winner_jp": cell(row, "勝敗"),
            "time": cell(row, "対戦タイム"),
        }
    if not date_str:
        m = re.search(r"(\d{4}-\d{2}-\d{2})", info.get("日付", ""))
        date_str = m.group(1) if m else None
    if not date_str:
        raise SystemExit(f"エラー: {source} の大会日が分かりません"
                         "（--sheet-date YYYY-MM-DD で指定してください）")
    return {"path": pathlib.Path(source), "source": source,
            "date": date_str, "info": info, "rows": rows}


def fetch_google_sheet(date_str, spreadsheet_id=None, tab=None):
    """connector CLIで結果入力シートの1タブを読み取る。"""
    config = {}
    if SHEET_CONFIG.exists():
        config = json.loads(SHEET_CONFIG.read_text(encoding="utf-8"))
    sid = spreadsheet_id or config.get("spreadsheet_id")
    if not sid:
        raise SystemExit("エラー: スプレッドシートIDがありません"
                         f"（{SHEET_CONFIG} か --sheet-id で指定）")
    tab = tab or (config.get("tabs") or {}).get(date_str)
    if not tab:
        raise SystemExit(f"エラー: {date_str} に対応するタブが設定にありません"
                         f"（設定: {config.get('tabs')}）")
    proc = subprocess.run(
        [GWS_CLI, "sheets", "spreadsheets", "values", "get",
         "--params", json.dumps({"spreadsheetId": sid,
                                 "range": f"'{tab}'!A1:N40"})],
        capture_output=True, text=True)
    if proc.returncode != 0:
        raise SystemExit(f"エラー: スプレッドシート読み取り失敗\n"
                         f"{proc.stdout}\n{proc.stderr}")
    data = json.loads(proc.stdout)
    values = data.get("values") or (data.get("valueRange") or {}).get("values")
    if values is None:
        raise SystemExit(f"エラー: スプレッドシートの値が取れません: {proc.stdout[:500]}")
    return read_sheet_values(values, date_str,
                             f"Googleスプレッドシート「{tab}」タブ")


def read_sheet_json(path, dates):
    """connectorで読み取った値を落としたJSONから読む（検証・予備入口）。

    形式: {"2026-12-30": [[...], ...]} / {"tabs": {...}} /
          {"values": [[...]]}（--sheet-date 1件と併用）
    """
    data = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    if isinstance(data, dict) and "tabs" in data:
        data = data["tabs"]
    if isinstance(data, dict) and "values" in data:
        if len(dates) != 1:
            raise SystemExit("エラー: values形式のJSONには --sheet-date が1件必要です")
        return [read_sheet_values(data["values"], dates[0], f"{path}（値JSON）")]
    wanted = dates or sorted(data.keys())
    out = []
    for date_str in wanted:
        if date_str not in data:
            raise SystemExit(f"エラー: {path} に {date_str} の値がありません"
                             f"（あるのは {sorted(data.keys())}）")
        out.append(read_sheet_values(data[date_str], date_str,
                                     f"{path}（{date_str}）"))
    return out


class Converter:
    def __init__(self, site_dir, master_dir, published_date=None, venue=None):
        self.site = pathlib.Path(site_dir)
        self.master = pathlib.Path(master_dir)
        self.published_date = published_date
        self.venue_override = venue
        self.errors = []
        self.warnings = []
        self.plan = []          # 確認表示用の行
        self.writes = {}        # path -> bytes（apply時にまとめて書く）

        self.upcoming_path = self.site / "data" / "upcoming.json"
        self.archive_path = self.site / "data" / "vote_archive.json"
        self.upcoming = json.loads(self.upcoming_path.read_text(encoding="utf-8"))
        self.archive = (json.loads(self.archive_path.read_text(encoding="utf-8"))
                        if self.archive_path.exists() else {"tournaments": []})

        self.master_path = self.master / "togyu-bull-master.csv"
        self.master_fields, self.master_rows = read_csv_rows(self.master_path)
        self.matches_path = self.master / "senreki-data" / "matches_unified.csv"
        self.matches_fields, self.matches_rows = read_csv_rows(self.matches_path)
        self.posts_path = self.master / "export" / "posts_inventory.csv"
        self.posts_fields, self.posts_rows = read_csv_rows(self.posts_path)

        programs_path = self.site / "data" / "programs.json"
        self.programs_by_date = {}
        if programs_path.exists():
            for prog in json.loads(programs_path.read_text(encoding="utf-8")):
                if prog.get("date"):
                    self.programs_by_date[prog["date"]] = prog

        self.new_master_rows = []
        self.new_match_rows = []
        self.new_post_rows = []
        self.rekidai_writes = {}   # filename -> new text

    # ---------------------------------------------------------- 牛ID照合
    def resolve_id(self, name, date8, match_idx, side):
        new_by_name = {n: bid for bid, n in NEW_BULLS}
        if name in new_by_name:
            return new_by_name[name]
        if name in NAME_ID_OVERRIDES:
            return NAME_ID_OVERRIDES[name]
        prog = self.programs_by_date.get(date8)
        if prog and match_idx < len(prog.get("matches", [])):
            cell = prog["matches"][match_idx].get(side) or {}
            # プログラム照合IDは、セルの牛名が upcoming 名と合う時だけ信用する
            # （デビュー牛の誤照合を拾わないため。NEW_BULLS は上で先に判定済み）
            cell_name = (cell.get("name") or "").strip()
            if cell.get("bull_id") and cell_name == name:
                return str(cell["bull_id"])
        by_name = {}
        for r in self.master_rows + self.new_master_rows:
            by_name.setdefault(r["現在名"].strip(), []).append(r["投稿ID"].strip())
        if len(by_name.get(name, [])) == 1:
            return by_name[name][0]
        former_hits = []
        for r in self.master_rows:
            formers = [p.strip() for p in
                       re.split(r"\s*/\s*", r.get("元名リスト") or "") if p.strip()]
            stripped = [re.sub(r"^元沖縄\s*|^元八重山\s*|^元\s*", "", f)
                        for f in formers]
            if name in formers or name in stripped:
                former_hits.append(r["投稿ID"].strip())
        if len(former_hits) == 1:
            return former_hits[0]
        return None

    # ---------------------------------------------------------- 歴代王者
    def rekidai_line(self, tournament, match, winner, time_text, venue):
        banzuke = match.get("banzuke") or ""
        # 対象は4階級（ミニ軽量級・軽量級・中量級・全島一）の
        # 優勝旗争奪戦／決定戦だけ。成人杯はチャンピオンの概念が
        # ないため対象外（ゆぴ指定 2027-01-01）
        if "成人杯" in banzuke:
            return None
        if "争奪戦" not in banzuke and "決定戦" not in banzuke:
            return None
        fname = next((f for klass, f in TITLE_CLASSES if klass in banzuke), None)
        if not fname:
            return None
        path = self.site / "data" / "rekidai" / fname
        text = self.rekidai_writes.get(fname)
        if text is None:
            text = path.read_text(encoding="utf-8")
        lines = text.splitlines()
        data_lines = [ln for ln in lines
                      if "|" in ln and not ln.startswith(("#", ">", "!"))]
        era = era_date(tournament["date"])
        if any(era in ln for ln in data_lines):
            self.errors.append(
                f"歴代王者 {fname} に {era} の行が既にあります（二重実行防止）")
            return None
        # 東がチャンピオン、西がチャレンジャー（現行ルール）。
        # チャレンジャー勝利（交代）と決定戦の勝者は新王者として採番し、
        # チャンピオン防衛はNo.なし。採番のない階級（全島一）はそのまま。
        numbers = [int(ln.split("|")[0]) for ln in data_lines
                   if ln.split("|")[0].strip().isdigit()]
        new_no = str(max(numbers) + 1) if numbers else ""
        if winner == "west":
            champ, opp, no = match["west"], match["east"], new_no
        elif winner == "east":
            champ, opp = match["east"], match["west"]
            no = new_no if "決定戦" in banzuke else ""
        else:  # 引き分けはチャンピオン防衛扱い、タイム欄は従来表記
            champ, opp, no = match["east"], match["west"], ""
            time_text = "引き分け"
        # 備考欄は既存の書き方に合わせ、元名を
        # 「名前(元 ○○,元沖縄 ○○)」の形で入れる。交代時は新チャンピオン、
        # 防衛時は挑戦者の元名を載せる（ゆぴ指定 2027-01-01・2027-01-02。
        # 例：防衛戦の56赤棟蛇(元 一天張)。対象に元名が無ければ相手側を見る）
        note = ""
        for target in ([champ, opp] if no else [opp, champ]):
            for r in self.master_rows + self.new_master_rows:
                if r["現在名"].strip() == target:
                    formers = [p.strip() for p in
                               re.split(r"\s*/\s*", r.get("元名リスト") or "")
                               if p.strip()]
                    if formers:
                        note = f"{target}({','.join(formers)})"
                    break
            if note:
                break
        line = f"{no}|{champ}|{opp}|{time_text}|{era}|{venue}|{note}"
        for i, ln in enumerate(lines):
            if "|" in ln and not ln.startswith(("#", ">", "!")):
                lines.insert(i, line)
                break
        else:
            lines.append(line)
        self.rekidai_writes[fname] = "\n".join(lines) + "\n"
        return fname, line

    # ---------------------------------------------------------- 1大会分
    def convert(self, excel):
        date_str = excel["date"]
        date8 = date_str.replace("-", "")
        targets = [t for t in self.upcoming["tournaments"]
                   if t["date"] == date_str]
        if not targets:
            if any(t["date"] == date_str for t in self.archive["tournaments"]):
                self.errors.append(
                    f"{date_str} は既に vote_archive へ移っています"
                    "（二重実行防止のため何も書きません）")
            else:
                self.errors.append(
                    f"{date_str} の大会が upcoming.json にありません"
                    f"（あるのは {[t['date'] for t in self.upcoming['tournaments']]}）")
            return
        t = targets[0]
        venue = (self.venue_override
                 or str(excel["info"].get("場所") or "").strip())
        if not venue:
            prog = self.programs_by_date.get(date8) or {}
            for meta in prog.get("meta", []):
                m = re.match(r"場\s*所：(.+)", meta)
                if m:
                    venue = m.group(1).strip()
        if not venue:
            self.errors.append(f"{date_str} の会場が分かりません（--venue で指定）")
            return
        era = era_date(date_str)
        self.plan.append(f"\n■ {date_str} {t['title']}（{venue}）"
                         f" 入力: {excel.get('source', excel['path'].name)}")

        existing_pairs = {
            frozenset((r["牛A投稿ID"].strip(), r["牛B投稿ID"].strip()))
            for r in self.matches_rows + self.new_match_rows
            if r["日時"].strip() == era and r["牛A投稿ID"].strip()
            and r["牛B投稿ID"].strip()}

        for idx, match in enumerate(t["matches"]):
            no = match.get("no", idx + 1)
            row = excel["rows"].get(no)
            if row is None:
                self.errors.append(f"{match['match_key']} No.{no} が入力表にありません")
                continue
            for side in ("east", "west"):
                xl = NAME_CORRECTIONS.get(row[side], row[side])
                if xl != match[side]:
                    self.errors.append(
                        f"{match['match_key']} {side} 牛名不一致: "
                        f"入力={row[side]!r} upcoming={match[side]!r}")
            winner = WINNER_JP.get(row["winner_jp"])
            if winner is None:
                self.errors.append(
                    f"{match['match_key']} 勝敗が未入力/不明: {row['winner_jp']!r}"
                    "（東の勝ち／西の勝ち／引き分け）")
                continue
            time_text = row["time"]
            if not time_text:
                self.errors.append(f"{match['match_key']} 対戦タイムが未入力です")
                continue
            if time_text != "不戦勝" and not TIME_RE.match(time_text):
                self.warnings.append(
                    f"{match['match_key']} タイム表記が通常と違います: {time_text!r}"
                    "（例: 3分24秒 / 不戦勝）")
            east_id = self.resolve_id(match["east"], date8, idx, "east")
            west_id = self.resolve_id(match["west"], date8, idx, "west")
            for side, bid in (("east", east_id), ("west", west_id)):
                if not bid:
                    self.errors.append(
                        f"{match['match_key']} {side} {match[side]!r} の牛IDが"
                        "照合できません（新規牛なら NEW_BULLS へ追加が必要）")
            if not east_id or not west_id:
                continue
            if frozenset((east_id, west_id)) in existing_pairs:
                self.errors.append(
                    f"{match['match_key']} は戦歴CSVに同じ日付・同じ組の行が"
                    "既にあります（二重実行防止）")
                continue
            east = (east_id, match["east"])
            west = (west_id, match["west"])
            if winner == "east":
                a, b, w = east, west, "A"
            elif winner == "west":
                a, b, w = west, east, "A"   # 勝者は常にA側（既存の約束事）
            else:
                a, b, w = east, west, "引き分け"
            self.new_match_rows.append({
                "日時": era, "場所": venue,
                "牛A投稿ID": a[0], "牛A表記": a[1],
                "牛B投稿ID": b[0], "牛B表記": b[1],
                "勝者": w, "対戦タイム": time_text, "備考": "",
            })
            winner_label = {"east": f"東 {match['east']}",
                            "west": f"西 {match['west']}",
                            "draw": "引き分け"}[winner]
            self.plan.append(
                f"  No.{no} {match.get('banzuke', '')} "
                f"{match['east']}({east_id}) vs {match['west']}({west_id})"
                f" → {winner_label} / {time_text}")
            rekidai = self.rekidai_line(t, match, winner, time_text, venue)
            if rekidai:
                self.plan.append(f"    歴代王者 {rekidai[0]} へ追加: {rekidai[1]}")

        # 新規牛マスタ（この大会に出る分だけ）
        have_ids = {r["投稿ID"].strip()
                    for r in self.master_rows + self.new_master_rows}
        needed = {m[s] for m in t["matches"] for s in ("east", "west")}
        for bid, name in NEW_BULLS:
            if name in needed and bid not in have_ids:
                self.new_master_rows.append({
                    "投稿ID": bid, "戦歴タイトル（フル）": name, "現在名": name,
                    "元名リスト": "", "戦歴ページURL": "",
                    "備考": f"{date_str}大会で新規登録（IDは9000番台採番）",
                })
                self.plan.append(f"  新規牛マスタ追加: {bid} {name}")

        # 投稿一覧へ結果行
        result_url = f"https://togyu.net/{date8}result/"
        if any(r["URL"].strip() == result_url
               for r in self.posts_rows + self.new_post_rows):
            self.errors.append(
                f"投稿一覧に {result_url} が既にあります（二重実行防止）")
        else:
            y, mo, _d = date_str.split("-")
            self.new_post_rows.append({
                "タイトル": t["title"] + "(結果)",
                "URL": result_url,
                "公開日": self.published_date or date_str,
                "カテゴリー": f"結果 / {y}年闘牛大会 / {y}年{int(mo)}月場所",
                "備考": "",
            })
            self.plan.append(f"  投稿一覧へ結果行追加: {result_url}")

        # upcoming -> archive（メモリ上。書き込みは apply 時）
        self.upcoming["tournaments"] = [
            x for x in self.upcoming["tournaments"] if x["date"] != date_str]
        self.archive["tournaments"].append(t)
        self.archive["tournaments"].sort(key=lambda x: x["date"])
        self.plan.append("  upcoming.json → vote_archive.json へ移動")

    # ---------------------------------------------------------- 書き込み
    def prepare_writes(self):
        if self.new_master_rows:
            self.writes[self.master_path] = append_csv_text(
                self.master_path, self.master_fields, self.new_master_rows)
        if self.new_match_rows:
            self.writes[self.matches_path] = append_csv_text(
                self.matches_path, self.matches_fields, self.new_match_rows)
        if self.new_post_rows:
            self.writes[self.posts_path] = append_csv_text(
                self.posts_path, self.posts_fields, self.new_post_rows)
        self.writes[self.upcoming_path] = (
            json.dumps(self.upcoming, ensure_ascii=False, indent=1) + "\n"
        ).encode("utf-8")
        self.writes[self.archive_path] = (
            json.dumps(self.archive, ensure_ascii=False, indent=1) + "\n"
        ).encode("utf-8")
        for fname, text in self.rekidai_writes.items():
            self.writes[self.site / "data" / "rekidai" / fname] = \
                text.encode("utf-8")

    def apply(self):
        self.prepare_writes()
        stamp = datetime.datetime.now(JST).strftime("%Y%m%d%H%M%S")
        backup_dir = self.site / "tools" / ".backups" / stamp
        for path, content in self.writes.items():
            if path.exists():
                rel = path.name
                # 同名ファイルの衝突を避けるため親フォルダ名も付ける
                rel = f"{path.parent.name}__{path.name}"
                backup_dir.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, backup_dir / rel)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        return backup_dir


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="結果入力（スプレッドシート／Excel）を togyu.net 元データへ"
                    "変換（既定はdry-run）")
    parser.add_argument("excels", nargs="*", help="結果Excel（予備、複数可）")
    parser.add_argument("--google-sheet", action="store_true",
                        help="結果入力スプレッドシートをconnectorで読み取る")
    parser.add_argument("--sheet-date", action="append", default=[],
                        metavar="YYYY-MM-DD",
                        help="読み取る大会日（複数指定可。--google-sheetで省略時は設定の全大会）")
    parser.add_argument("--sheet-id", default=None,
                        help="スプレッドシートIDの上書き（既定は result_sheet.json）")
    parser.add_argument("--sheet-json", default=None,
                        help="読み取り済みの値を落としたJSONから変換する")
    parser.add_argument("--apply", action="store_true",
                        help="実際に元データを更新する（付けないと確認表示のみ）")
    parser.add_argument("--site-dir", default=str(DEFAULT_SITE))
    parser.add_argument("--master-dir", default=str(DEFAULT_MASTER))
    parser.add_argument("--published-date", default=None,
                        help="結果投稿の公開日 YYYY-MM-DD（既定は大会日）")
    parser.add_argument("--venue", default=None, help="会場名の上書き")
    args = parser.parse_args(argv)

    excels = [read_excel(pathlib.Path(p)) for p in args.excels]
    if args.google_sheet:
        dates = args.sheet_date
        if not dates:
            config = (json.loads(SHEET_CONFIG.read_text(encoding="utf-8"))
                      if SHEET_CONFIG.exists() else {})
            dates = sorted((config.get("tabs") or {}).keys())
        excels += [fetch_google_sheet(d, spreadsheet_id=args.sheet_id)
                   for d in dates]
    if args.sheet_json:
        excels += read_sheet_json(args.sheet_json, args.sheet_date)
    if not excels:
        parser.error("入力がありません（--google-sheet / --sheet-json / 結果Excel）")
    excels.sort(key=lambda e: e["date"])
    conv = Converter(args.site_dir, args.master_dir,
                     published_date=args.published_date, venue=args.venue)
    for excel in excels:
        conv.convert(excel)

    print("\n".join(conv.plan))
    print(f"\n追加予定: 戦歴 {len(conv.new_match_rows)}試合 / "
          f"新規牛 {len(conv.new_master_rows)}頭 / "
          f"結果投稿 {len(conv.new_post_rows)}件 / "
          f"歴代王者 {len(conv.rekidai_writes)}ファイル")
    for warning in conv.warnings:
        print(f"警告: {warning}")
    if conv.errors:
        print("\nエラー（何も書き込んでいません）:")
        for error in conv.errors:
            print(f"  - {error}")
        return 1
    if not args.apply:
        print("\ndry-run のため書き込んでいません。"
              "問題なければ --apply を付けて再実行してください。")
        return 0
    backup_dir = conv.apply()
    print(f"\n更新しました。変更前バックアップ: {backup_dir}")
    print("次: build.py でビルドして実物確認 → ゆぴ確認 → 公開")
    return 0


if __name__ == "__main__":
    sys.exit(main())
