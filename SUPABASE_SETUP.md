# Supabase開設の手順（ゆぴ用・10分くらい）

新サイトのログイン・投票に使うSupabaseのプロジェクトを作る手順。
GitHubアカウント（togyunoshima）でログインできるので、新規登録は不要。

## 手順

1. https://supabase.com を開いて **Sign in** → **Continue with GitHub** でログイン
2. **New project** を押す
   - Organization：そのまま（初めてなら作られる）
   - Name：`togyu-net`
   - Database Password：適当なパスワードを決めてメモする（あとで使わないけど控えておく）
   - Region：**Northeast Asia (Tokyo)** を選ぶ
   - **Create new project** → 2分くらい待つ
3. 左メニューの **SQL Editor** → **New query** を開く
4. このリポジトリの `supabase/schema.sql` の中身を全部コピーして貼り付け、**Run** を押す
   - エラーが出なければOK
5. 左メニューの **Table Editor** で `profiles` と `votes` の2つができているか確認
6. 左メニューの **Settings → API Keys** を開く
   - **Project URL**（`https://〜.supabase.co`）と **publishable key**（`sb_publishable_〜`。旧名 anon public）をコピーして、yamに送る
   - ⚠️ **secret key（`sb_secret_〜`。旧名 service_role）は送らないこと**（管理者用の秘密の鍵なので）

## 認証メールの戻り先設定（プレビュー公開後・要1回）

新規登録の確認メールは、Supabase側の設定がないと初期値の
`http://localhost:3000` に戻ってしまう。プレビューで登録テストをする前に：

1. Supabaseでプロジェクト `togyu-net` を開く
2. **Authentication → URL Configuration** を開く
3. **Site URL** を `https://togyunoshima.github.io/togyu.net/` に変更して保存
4. **Redirect URLs** に `https://togyunoshima.github.io/togyu.net/login.html` を追加して保存

コード側（login.html）は確認メールの戻り先に現在の `login.html` を指定済み。
本番ドメイン（togyu.net）へ切り替える時は、Site URLとRedirect URLsを
`https://togyu.net/` と `https://togyu.net/login.html` に差し替えること。

## 料金

無料プランでOK（投票96〜109票/回くらいの規模なら十分）。

## このあと

URLとpublishable keyをもらえたら、yamが login.html / vote.html に接続して、
ログイン・投票が実際に動くところまで仕上げる。
