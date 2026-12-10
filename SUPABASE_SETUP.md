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

## 料金

無料プランでOK（投票96〜109票/回くらいの規模なら十分）。

## このあと

URLとpublishable keyをもらえたら、yamが login.html / vote.html に接続して、
ログイン・投票が実際に動くところまで仕上げる。
