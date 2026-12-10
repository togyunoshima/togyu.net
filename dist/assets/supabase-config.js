// Supabase 接続設定（共通）
// publishable key は公開用キー。アクセス制御は Supabase 側の RLS ポリシーで行う。
// secret key は絶対にここに書かないこと。
window.TOGYU_SUPABASE_URL = "https://odmponmmemzoupersgup.supabase.co";
window.TOGYU_SUPABASE_PUBLISHABLE_KEY = "sb_publishable_bEl-Daw9uezYsu4gLw1HDQ_e4b45fAi";

window.togyuSupabase = window.supabase.createClient(
  window.TOGYU_SUPABASE_URL,
  window.TOGYU_SUPABASE_PUBLISHABLE_KEY
);
