# togyu.net 新サイト（GitHub Pages向け静的サイト）

徳之島闘牛サイトの移行先の骨組み。閲覧はログイン不要、投票とAI予想だけログイン必須（Supabase想定）。

## 構成

```
togyu-site/
├── build.py            ビルドスクリプト（データ変換＋HTML生成）
├── templates/          検索・投票・ログイン各ページの本文テンプレート
├── style.css           全ページ共通スタイル（スマホ対応）
├── assets/             共通JS（supabase-config.js＝接続設定、auth-nav.js＝ナビのログイン状態）
├── data/               ビルドで生成されるJSON（検索・将来のJS用）
│   ├── bulls.json        牛マスタ（396頭、テスト投稿を除く395頭）
│   ├── matches.json      統合済み試合データ（750件）
│   └── upcoming.json     投票対象の大会・対戦（手動更新。現在は年末年始4大会34試合）
├── dist/               生成された静的サイト（GitHub Pagesに置く中身）
│   ├── index.html        トップ
│   ├── bulls/<投稿ID>.html  牛ごとの戦歴ページ
│   ├── search.html       牛名検索（現在名＋元名で検索可）
│   ├── tournaments.html  対戦表・結果の一覧（年別・種別フィルタ付き）
│   ├── <YYYYMMDD>result/index.html   結果個別ページ（現行サイトと同じURL形式、191ページ）
│   ├── <YYYYMMDD>program/index.html  プログラム個別ページ（同上、59ページ）
│   ├── vote.html         予想・投票（Supabase接続済み。一人一票・締切まで変更可、公開ルール付き）
│   ├── login.html        ログイン／会員登録（Supabase Auth）
│   ├── style.css
│   └── data/             bulls.json / matches.json のコピー
└── supabase/
    ├── schema.sql        会員・投票用スキーマ（profiles / votes、RLS付き）
    └── vote_rules.sql    投票結果の公開ルール（締切テーブル＋集計RPC。SQL Editorで実行）
```

## データソース

`~/workspace/togyu-master/` の確定版CSVを読みます：

- `togyu-bull-master.csv`（牛マスタ）
- `senreki-data/matches_unified.csv`（統合済み試合データ）
- `export/posts_inventory.csv`（プログラム・結果等の投稿一覧）
- `export/programs/programs.json`（現行サイトのプログラム59件・453試合の書き出し。セル全文＋年末年始4大会の戦績表記。照合結果は同フォルダの `match-report.json`）

## ビルド方法

```bash
cd ~/workspace/togyu-site
python3 build.py
```

`data/` と `dist/` が再生成されます。プレビューはHTTPサーバー経由で（検索が `fetch` でJSONを読むため `file://` では動きません）：

```bash
cd dist && python3 -m http.server 8000
# http://localhost:8000 を開く
```

## 方針メモ

- 閲覧（戦歴・結果・プログラム・検索）はログイン不要
- 投票とAI予想はログイン必須。投票は `votes` テーブルの `unique (user_id, match_key)` で一人一票を保証
- 投票結果の公開ルール：締切（各大会の対戦開始時間 JST、`data/upcoming.json` の `deadline` と DB の `vote_deadlines` で管理）前の支持率は投票済みの人だけ、投票数は締切後に全員へ公開。集計は `vote_stats()` RPC 経由で、DB側でも強制する（`supabase/vote_rules.sql` の実行が必要。未実行の間は統計非表示でフォールバック）
- 会員区分は `profiles.plan`（`free` / `paid`）で管理し、将来の有料会員・ELO予想に拡張する
- 検索は現在名＋元名の両方にヒットさせる（現行WP検索の「改名した牛が表示されない」弱点の改善）

## 残作業

1. ~~Supabase開設~~ 済（2026-12-10、プロジェクト「togyu-net」、スキーマ実行済み）
2. ~~ログイン／投票の実装~~ 済（2026-12-10、supabase-js＋publishable key。投票対象は `data/upcoming.json` で差し替え）
3. **GitHubへpush**：骨組みはpush済み（2026-12-10、コミット 049fc34）。その後のローカル変更は承認を取ってからpushする。`.github/workflows/deploy-pages.yml` はアプリ権限の都合でpush対象から外す運用（手動追加が必要）
4. **ドメイン切替**：togyu.net を GitHub Pages に向け替え（現行URLの引き継ぎ確認を含む）。現行サイトとはまだ入れ替えず、新サイトが整ってから公開する
5. ~~大会プログラム（対戦表）個別ページの静的化~~ 済（2026-12-11、59大会453試合。チャンピオン赤・チャレンジャー青、戦績表記から戦歴ページへリンク。牛照合は906セル中855セル、未照合51セルはデビュー・沖縄等の牛が中心でリンクなし）。2026年1月〜10月の17大会分の戦績表記【○勝○敗】161件も2026-12-11に現行ページから再取得して `programs.json` に補完済み（ローカルビルド確認済み、プレビューへのpushは承認待ち）
6. AI予想（ELO）は有料会員フェーズで別途

- 外観・構成は現行サイト（WordPress）にまるまる寄せる：写真ヘッダー＋ロゴバナー（画像は現行サイトのURL参照。pushがテキストのみのためバイナリは置かない）、ナビはホーム／対戦表／戦歴検索／予想ページ／徳之島闘牛歴代王者、明朝系フォント＋透かし写真背景、タイトル左の赤バー、パンくず。プログラム・結果は日時・場所・主催・入場料＋対戦表（地区=黒／東方=赤／番付=黒／西方=白、中央揃え、前付け・牛名・戦績/牛主の3行、結果は○印と対戦タイム付き、優勝旗返納行は表内）。対戦表はスマホ幅で横スクロールなしに収める
