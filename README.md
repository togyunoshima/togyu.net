# togyu.net 新サイト（GitHub Pages向け静的サイト）

徳之島闘牛サイトの移行先の骨組み。閲覧はログイン不要、投票とAI予想だけログイン必須（Supabase想定）。

## 構成

```
togyu-site/
├── build.py            ビルドスクリプト（データ変換＋HTML生成）
├── templates/          検索・投票・ログイン各ページの本文テンプレート
├── style.css           全ページ共通スタイル（スマホ対応）
├── data/               ビルドで生成されるJSON（検索・将来のJS用）
│   ├── bulls.json        牛マスタ（396頭、テスト投稿を除く395頭）
│   └── matches.json      統合済み試合データ（750件）
├── dist/               生成された静的サイト（GitHub Pagesに置く中身）
│   ├── index.html        トップ
│   ├── bulls/<投稿ID>.html  牛ごとの戦歴ページ
│   ├── search.html       牛名検索（現在名＋元名で検索可）
│   ├── tournaments.html  対戦表・結果の一覧（現行サイトへリンク）
│   ├── vote.html         予想・投票（骨組みのみ）
│   ├── login.html        ログイン／会員登録（骨組みのみ）
│   ├── style.css
│   └── data/             bulls.json / matches.json のコピー
└── supabase/
    └── schema.sql        会員・投票用スキーマ（profiles / votes、RLS付き）
```

## データソース

`~/workspace/togyu-master/` の確定版CSVを読みます：

- `togyu-bull-master.csv`（牛マスタ）
- `senreki-data/matches_unified.csv`（統合済み試合データ）
- `export/posts_inventory.csv`（プログラム・結果等の投稿一覧）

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
- 会員区分は `profiles.plan`（`free` / `paid`）で管理し、将来の有料会員・ELO予想に拡張する
- 検索は現在名＋元名の両方にヒットさせる（現行WP検索の「改名した牛が表示されない」弱点の改善）

## 残作業

1. **Supabase開設**（ユーザー作業）：GitHubアカウントでログインしてプロジェクト作成 → `supabase/schema.sql` を実行 → URLとanon keyを取得
2. **ログイン／投票の実装**：login.html・vote.html に Supabase JS クライアントを接続
3. **GitHubへpush**：リポジトリ `togyunoshima/togyu.net` をリセットし、本構成をpush、GitHub Pages を有効化
4. **ドメイン切替**：togyu.net を GitHub Pages に向け替え（現行URLの引き継ぎ確認を含む）
5. 大会プログラム／結果ページ自体の静的化（現状 tournaments.html は現行サイトへのリンク集）
6. AI予想（ELO）は有料会員フェーズで別途
