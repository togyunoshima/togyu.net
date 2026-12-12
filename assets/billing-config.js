// 有料会員決済（Stripe）の有効化フラグ
//
// false の間は今まで通り「申込準備中」の表示のままで、有料ページも
// 誰でも見られる。Supabase / Stripe 側の設定（billing.sql、Edge Functions、
// Secrets、Webhook、Customer Portal）が全部終わってから true にして
// プレビューへ反映すること。手順はテスト決済セットアップガイド参照。
window.TOGYU_BILLING_ENABLED = true;
