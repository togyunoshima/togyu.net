#!/usr/bin/env python3
"""年末年始4大会の結果をスプレッドシートから自動反映する（GitHub Actions用）。

ゆぴ指定（2026-12-23）: スプシへ入力された分ごとに、戦歴・ELO含め
全部即時更新する。見れる大会は1試合ずつ、見れない大会は後から
まとめて入力されるので、部分入力・訂正・完了のどれでも同じ結果に
なるよう、毎回「基準データ（automation/base-*）＋スプシの現在値」
から全て再導出する（追記型ではないので二重計上しない）。

- 入力済み（勝敗＋タイム両方）の試合だけ戦歴へ入る。片方だけの行は
  入力途中として待つ（エラーにしない）。
- 牛名不一致・不正な勝敗/タイム・牛ID照合不可はエラーで全体を止め、
  何も書き込まない（ワークフロー側でコミットもしない）。
- 大会の全試合が入ったら upcoming→vote_archive 移動＋歴代王者追加。
  途中経過では移動しない（投票ページは締切で自動的に過去分扱い、
  AI予想は締切を過ぎた大会を除くため再予想は起きない）。
- 結果投稿行は最初の1試合が入った時点で追加する（速報の結果ページと
  対戦表一覧の「結果」リンクを出すため）。

入力はスプシ側 Apps Script が編集のたびに送る repository_dispatch の
client_payload（勝敗・タイムだけの小さなJSON）。シートのリンク共有も
シートIDの secret も不要。牛名・会場は基準データ側で照合するので、
payload の牛名を信用しない。

使い方（CI）:
  TOGYU_PAYLOAD_JSON='{"v":1,"r":{...}}' \
    python3 tools/auto_update.py --site-dir . \
      --master-out /tmp/togyu-master-derived
  その後 TOGYU_MASTER_DIR=/tmp/togyu-master-derived python3 build.py

検証用: --payload-json <ファイル> / --sheet-json <値JSON>
（apply_results.py と同じ形式）/ --force（稼働窓チェックを飛ばす）。
"""
import argparse
import csv
import datetime
import io
import json
import os
import pathlib
import re
import shutil
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import apply_results as ar  # noqa: E402

JST = datetime.timezone(datetime.timedelta(hours=9))
TOURNAMENTS = {  # 大会日 -> スプシのタブ名
    "2026-12-30": "12/30",
    "2027-01-01": "1/1",
    "2027-01-02": "1/2",
    "2027-01-03": "1/3",
}
# 稼働窓: 初日の未明から、最終大会の翌々日未明まで。
# 見れない大会は後からまとめて入力されるため夜〜翌朝も拾う。
WINDOW_START = datetime.datetime(2026, 12, 30, 0, 0, tzinfo=JST)
WINDOW_END = datetime.datetime(2027, 1, 5, 0, 0, tzinfo=JST)
# 取り消し試合（相手牛の足負傷、ゆぴ連絡 2027-01-01）。
# スプシではタイム欄に「取り消し」と入れ、勝敗欄は空でよい
# （勝敗欄に「取り消し」と入っていても同じ扱い）。
# 戦歴・ELO・的中率には数えず、大会完了判定では解決済みとして数える。
CANCELLED_MATCH_KEYS = {"20270101-02"}


def is_cancelled_row(match, row):
    if match.get("match_key") in CANCELLED_MATCH_KEYS:
        return True
    return (row.get("time", "").strip() in ("取り消し", "中止")
            or row.get("winner_jp", "").strip() in ("取り消し", "中止"))


def normalize_time(time_text):
    """対戦タイム表記を「○分○○秒」へ寄せる。不正なら None。

    スプシで「2:10」と打つと時刻値に変換され表示が「2:10:00」に
    なることがあるため、時:分:秒 形も受ける（0:02:10 と 2:10:00 の
    どちらも2分10秒として扱う）。
    """
    t = time_text.strip().replace("：", ":").replace(" ", "")
    if t == "不戦勝" or ar.TIME_RE.match(t):
        return t
    m = re.match(r"^(\d+):(\d{1,2})$", t)
    if m:
        return f"{int(m.group(1))}分{int(m.group(2)):02d}秒"
    m = re.match(r"^(\d+):(\d{1,2}):(\d{1,2})$", t)
    if m:
        a, b, c = (int(x) for x in m.groups())
        if a == 0:
            return f"{b}分{c:02d}秒"
        if c == 0:
            return f"{a}分{b:02d}秒"
    return None


def sheets_from_payload(payload, base_upcoming):
    """dispatch payload（勝敗・タイムだけ）から大会シート相当を作る。

    payload 形式: {"v": 1, "r": {"2026-12-30": [["東の勝ち","2:10"],
    ["", ""], ...], ...}}（配列は No. 順）。牛名は基準 upcoming から
    取るので、payload 側の改変では牛名を差し替えられない。
    """
    if not isinstance(payload, dict) or payload.get("v") != 1:
        raise SystemExit("エラー: payload の形式が違います（v=1 が必要）")
    results = payload.get("r")
    if not isinstance(results, dict):
        raise SystemExit("エラー: payload に r（結果）がありません")
    unknown = set(results) - set(TOURNAMENTS)
    if unknown:
        raise SystemExit(f"エラー: payload に未知の大会日があります: {sorted(unknown)}")
    sheets = []
    for t in sorted(base_upcoming["tournaments"], key=lambda x: x["date"]):
        date_str = t["date"]
        pairs = results.get(date_str) or []
        if len(pairs) > len(t["matches"]):
            raise SystemExit(
                f"エラー: {date_str} の payload が試合数より多い"
                f"（{len(pairs)} > {len(t['matches'])}）")
        rows = {}
        for idx, match in enumerate(t["matches"]):
            pair = pairs[idx] if idx < len(pairs) else ["", ""]
            if (not isinstance(pair, list) or len(pair) != 2
                    or not all(isinstance(x, str) for x in pair)):
                raise SystemExit(
                    f"エラー: {date_str} No.{idx + 1} の payload が"
                    f" [勝敗, タイム] の文字列ペアではありません: {pair!r}")
            rows[match.get("no", idx + 1)] = {
                "banzuke": match.get("banzuke", ""),
                "east": match["east"], "west": match["west"],
                "winner_jp": pair[0].strip(), "time": pair[1].strip(),
            }
        sheets.append({"path": pathlib.Path(f"payload:{date_str}"),
                       "source": f"dispatch payload {date_str}",
                       "date": date_str, "info": {}, "rows": rows})
    return sheets


def convert_partial(conv, sheet):
    """1大会分を部分入力可で変換する。戻り値: (入力済み試合数, 全試合数)。"""
    date_str = sheet["date"]
    date8 = date_str.replace("-", "")
    targets = [t for t in conv.upcoming["tournaments"] if t["date"] == date_str]
    if not targets:
        conv.errors.append(f"{date_str} の大会が基準 upcoming.json にありません")
        return 0, 0
    t = targets[0]
    venue = str(sheet["info"].get("場所") or "").strip()
    if not venue:
        prog = conv.programs_by_date.get(date8) or {}
        for meta in prog.get("meta", []):
            if meta.startswith("場") and "：" in meta:
                venue = meta.split("：", 1)[1].strip()
    if not venue:
        conv.errors.append(f"{date_str} の会場が分かりません")
        return 0, len(t["matches"])
    era = ar.era_date(date_str)
    filled = []
    cancelled = []
    for idx, match in enumerate(t["matches"]):
        no = match.get("no", idx + 1)
        row = sheet["rows"].get(no)
        if row is None:
            conv.errors.append(f"{match['match_key']} No.{no} が入力表にありません")
            continue
        for side in ("east", "west"):
            xl = ar.NAME_CORRECTIONS.get(row[side], row[side])
            if xl != match[side]:
                conv.errors.append(
                    f"{match['match_key']} {side} 牛名不一致: "
                    f"入力={row[side]!r} upcoming={match[side]!r}")
        if is_cancelled_row(match, row):
            match["cancelled"] = True
            cancelled.append(match)
            conv.plan.append(f"  No.{no} {match['east']} vs {match['west']}"
                             " → 取り消し（戦歴・ELO・的中率に数えない）")
            continue
        if not row["winner_jp"] and not row["time"]:
            continue  # 未入力（まだ試合前/入力前）
        if not row["winner_jp"] or not row["time"]:
            conv.plan.append(f"  No.{no} 入力途中のため待機"
                             f"（勝敗={row['winner_jp']!r} タイム={row['time']!r}）")
            continue
        winner = ar.WINNER_JP.get(row["winner_jp"])
        if winner is None:
            conv.errors.append(
                f"{match['match_key']} 勝敗が不明: {row['winner_jp']!r}")
            continue
        time_text = normalize_time(row["time"])
        if time_text is None:
            conv.errors.append(
                f"{match['match_key']} タイム表記が不正: {row['time']!r}"
                "（例: 3分24秒 / 不戦勝）")
            continue
        east_id = conv.resolve_id(match["east"], date8, idx, "east")
        west_id = conv.resolve_id(match["west"], date8, idx, "west")
        for side, bid in (("east", east_id), ("west", west_id)):
            if not bid:
                conv.errors.append(
                    f"{match['match_key']} {side} {match[side]!r} の牛IDが"
                    "照合できません")
        if not east_id or not west_id:
            continue
        east, west = (east_id, match["east"]), (west_id, match["west"])
        if winner == "east":
            a, b, w = east, west, "A"
        elif winner == "west":
            a, b, w = west, east, "A"  # 勝者は常にA側（既存の約束事）
        else:
            a, b, w = east, west, "引き分け"
        conv.new_match_rows.append({
            "日時": era, "場所": venue,
            "牛A投稿ID": a[0], "牛A表記": a[1],
            "牛B投稿ID": b[0], "牛B表記": b[1],
            "勝者": w, "対戦タイム": time_text, "備考": "",
        })
        filled.append((match, winner, time_text))
        conv.plan.append(f"  No.{no} {match['east']} vs {match['west']}"
                         f" → {row['winner_jp']} / {time_text}")

    if not filled and not cancelled:
        conv.plan.append(f"■ {date_str} 入力なし")
        return 0, len(t["matches"])

    # 新規牛マスタ（入力済み試合に出る分だけ。空ページを先に作らない）
    have_ids = {r["投稿ID"].strip()
                for r in conv.master_rows + conv.new_master_rows}
    needed = {m[s] for m, _w, _tm in filled for s in ("east", "west")}
    for bid, name in ar.NEW_BULLS:
        if name in needed and bid not in have_ids:
            conv.new_master_rows.append({
                "投稿ID": bid, "戦歴タイトル（フル）": name, "現在名": name,
                "元名リスト": "", "戦歴ページURL": "",
                "備考": f"{date_str}大会で新規登録（IDは9000番台採番）",
            })
            conv.plan.append(f"  新規牛マスタ追加: {bid} {name}")

    # 結果投稿行（最初の入力時点で追加）
    result_url = f"https://togyu.net/{date8}result/"
    if not any(r["URL"].strip() == result_url
               for r in conv.posts_rows + conv.new_post_rows):
        y, mo, _d = date_str.split("-")
        conv.new_post_rows.append({
            "タイトル": t["title"] + "(結果)",
            "URL": result_url,
            "公開日": date_str,
            "カテゴリー": f"結果 / {y}年闘牛大会 / {y}年{int(mo)}月場所",
            "備考": "",
        })
        conv.plan.append(f"  投稿一覧へ結果行追加: {result_url}")

    resolved = len(filled) + len(cancelled)
    complete = resolved == len(t["matches"])
    conv.plan.append(f"■ {date_str} {resolved}/{len(t['matches'])}試合入力済み"
                     + ("（完了）" if complete else "（途中経過）"))
    if complete:
        for match, winner, time_text in filled:
            rekidai = conv.rekidai_line(t, match, winner, time_text, venue)
            if rekidai:
                conv.plan.append(f"  歴代王者 {rekidai[0]} へ追加: {rekidai[1]}")
        conv.upcoming["tournaments"] = [
            x for x in conv.upcoming["tournaments"] if x["date"] != date_str]
        conv.archive["tournaments"].append(t)
        conv.archive["tournaments"].sort(key=lambda x: x["date"])
        conv.plan.append("  upcoming.json → vote_archive.json へ移動")
    return resolved, len(t["matches"])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site-dir", default=".")
    parser.add_argument("--master-out", required=True,
                        help="再導出したマスタ一式の出力先（build.pyのSRC）")
    parser.add_argument("--sheet-json", default=None,
                        help="検証用: 読み取り済み値JSONから読む")
    parser.add_argument("--force", action="store_true",
                        help="稼働窓チェックを飛ばす（検証用）")
    parser.add_argument("--payload-json", default=None,
                        help="dispatch payload JSONファイル（検証用。"
                             "通常は環境変数 TOGYU_PAYLOAD_JSON）")
    args = parser.parse_args(argv)

    # payload を先に読む（接続テスト用 payload は窓外でも成功で終わる）
    payload = None
    if args.payload_json:
        payload = json.loads(
            pathlib.Path(args.payload_json).read_text(encoding="utf-8"))
    elif os.environ.get("TOGYU_PAYLOAD_JSON", "").strip():
        try:
            payload = json.loads(os.environ["TOGYU_PAYLOAD_JSON"])
        except json.JSONDecodeError as e:
            print(f"エラー: TOGYU_PAYLOAD_JSON がJSONではありません: {e}",
                  file=sys.stderr)
            return 1
    if isinstance(payload, dict) and payload.get("test"):
        print("接続テスト payload を受け取りました（何も書き込みません）")
        return 0

    now = datetime.datetime.now(JST)
    if not args.force and not (WINDOW_START <= now < WINDOW_END):
        print(f"稼働窓外のため何もしない（now={now.isoformat()}）")
        return 0

    site = pathlib.Path(args.site_dir).resolve()
    base_master = site / "automation" / "base-master"
    base_data = site / "automation" / "base-data"
    master_out = pathlib.Path(args.master_out).resolve()

    # 入力を先に全部読む（読めなければ何も書き換えない）
    if args.sheet_json:
        sheets = ar.read_sheet_json(args.sheet_json, sorted(TOURNAMENTS))
    elif payload is not None:
        base_upcoming = json.loads(
            (base_data / "upcoming.json").read_text(encoding="utf-8"))
        sheets = sheets_from_payload(payload, base_upcoming)
    else:
        print("エラー: payload がありません"
              "（TOGYU_PAYLOAD_JSON か --payload-json が必要）",
              file=sys.stderr)
        return 1

    # 基準データから作業用コピーを作る（再導出の土台）
    if master_out.exists():
        shutil.rmtree(master_out)
    shutil.copytree(base_master, master_out)
    for name in ("upcoming.json", "vote_archive.json"):
        shutil.copy2(base_data / name, site / "data" / name)
    for txt in (base_data / "rekidai").glob("*.txt"):
        shutil.copy2(txt, site / "data" / "rekidai" / txt.name)

    conv = ar.Converter(site, master_out)
    total_filled = total_matches = 0
    for sheet in sorted(sheets, key=lambda s: s["date"]):
        f, n = convert_partial(conv, sheet)
        total_filled += f
        total_matches += n
    print("\n".join(conv.plan))
    print(f"入力済み合計: {total_filled}/{total_matches}試合")
    if conv.errors:
        print("\nエラー（何も書き込んでいません）:", file=sys.stderr)
        for error in conv.errors:
            print(f"  - {error}", file=sys.stderr)
        return 1
    conv.prepare_writes()
    for path, content in conv.writes.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    # ワークフローが完了判定・自己停止に使う
    state = {"filled": total_filled, "total": total_matches,
             "complete": total_filled == total_matches and total_matches > 0}
    (site / "automation" / ".state.json").write_text(
        json.dumps(state), encoding="utf-8")
    print("再導出完了:", state)
    return 0


if __name__ == "__main__":
    sys.exit(main())
