# 新サイトのプレビュー公開 手順書（スマホ用）

新サイトを `https://togyunoshima.github.io/togyu.net/` で先に見れるようにする手順だよ。
今のサイト（togyu.net）には一切影響しないし、入れ替えでもないから安心してね。
ドメインの切替は、新サイトが整ってゆぴがGOを出してから別にやるよ。

> 先に、ローカルで整えた分（結果ページ・ログイン・投票など）のpushが必要だよ。
> それはyamが承認をもらってやるから、この手順はpushが終わってから始めてね。

## 手順1：公開用のファイルを1つ足す

1. スマホのブラウザで https://github.com/togyunoshima/togyu.net を開く（ログイン済みの状態で）
2. ファイル一覧の上にある **Add file** → **Create new file** を押す
3. ファイル名の欄に、そのままこれを入力する

   ```
   .github/workflows/deploy-pages.yml
   ```

   ※ `/` を打つたびにフォルダが自動で分かれていくけど、それで合ってるよ。
   最後に残る名前が `deploy-pages.yml` になっていればOK。

4. 下の大きな入力欄に、この中身を全部コピーして貼り付ける

   ```yaml
   # togyu.net を GitHub Pages に公開する
   # main/master への push で dist/ の中身が公開される。
   # 公開前に GitHub 側で Settings > Pages > Build and deployment を
   # "GitHub Actions" に切り替えておくこと。
   # 注意: build.py は ~/workspace/togyu-master のCSVを読むため CI では動かない。
   # dist/ はローカルで build.py を実行して生成し、コミットして push する運用。
   name: Deploy to GitHub Pages

   on:
     push:
       branches: [main, master]
     workflow_dispatch:

   permissions:
     contents: read
     pages: write
     id-token: write

   concurrency:
     group: pages
     cancel-in-progress: false

   jobs:
     deploy:
       environment:
         name: github-pages
         url: ${{ steps.deployment.outputs.page_url }}
       runs-on: ubuntu-latest
       steps:
         - name: Checkout
           uses: actions/checkout@v4
         - name: Setup Pages
           uses: actions/configure-pages@v5
         - name: Upload artifact
           uses: actions/upload-pages-artifact@v3
           with:
             path: dist
         - name: Deploy to GitHub Pages
           id: deployment
           uses: actions/deploy-pages@v4
   ```

   ※ 貼り付けたあと、行頭の空白（インデント）が崩れていないかだけ見てね。
   特に `on:` の下の `push:` や `jobs:` の下の行は、少し右にずれているのが正しい形だよ。

5. **Commit changes** を押す（説明文は空のままでOK、そのまま確定してね）

## 手順2：公開の設定を切り替える

1. リポジトリの上のタブから **Settings** を開く
   （スマホだとタブが横に隠れていることがあるから、横スクロールしてみてね）
2. 左側のメニューから **Pages** を開く（スマホだと下の方に並んでいるよ）
3. **Build and deployment** の **Source** を **GitHub Actions** に切り替える

## 手順3：公開できたか確認する

1. 上のタブの **Actions** を開く
2. 「Deploy to GitHub Pages」という実行が、緑のチェック ✅ になっていれば公開完了
   - 黄色い丸の間は作業中だから、1〜2分待って画面を更新してね
   - 赤い ✖ になっていたら、その行を押して **Re-run jobs** でやり直せるよ
     （手順2の設定より先に動いて失敗していることが多いから、やり直せば通るはず）
   - 実行自体が見当たらないときは、Actions の左側で
     「Deploy to GitHub Pages」を選んで **Run workflow** を押せば手動で公開できるよ
3. https://togyunoshima.github.io/togyu.net/ を開いて、新サイトが見えたら成功！

## つまずきやすいところ

- ファイル名は `.github/workflows/deploy-pages.yml` を一字も変えずにそのまま。
  先頭の `.`（ドット）を忘れやすいから注意してね
- 貼り付けは「全部」コピーすること。途中で切れると公開に失敗するよ
- Commit changes のあとにブランチを選ぶ画面が出たら、`main` のままでOK
- プレビューURLは反映まで数分かかることがあるよ。見えなくても少し待って更新してみてね
- このプレビューは誰でも見れるアドレスだけど、今の togyu.net とは別物だよ。
  検索やお客さんへの案内は今まで通り今のサイトのままで大丈夫
