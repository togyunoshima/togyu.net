// Supabase 接続設定（共通）
// publishable key は公開用キー。アクセス制御は Supabase 側の RLS ポリシーで行う。
// secret key は絶対にここに書かないこと。
window.TOGYU_SUPABASE_URL = "https://odmponmmemzoupersgup.supabase.co";
window.TOGYU_SUPABASE_PUBLISHABLE_KEY = "sb_publishable_bEl-Daw9uezYsu4gLw1HDQ_e4b45fAi";

// ログイン状態をブラウザに保存して、次に開いた時もログインしたままにする。
// storageKey は既定のまま（変更すると全員一度ログアウトになるため）。
window.togyuSupabase = window.supabase.createClient(
  window.TOGYU_SUPABASE_URL,
  window.TOGYU_SUPABASE_PUBLISHABLE_KEY,
  {
    auth: {
      persistSession: true,
      autoRefreshToken: true,
      detectSessionInUrl: true,
      storage: window.localStorage
    }
  }
);

// タブに戻ってきた時にセッションの自動更新を再開する（iOSで止まりやすい対策）
document.addEventListener("visibilitychange", function () {
  if (!window.togyuSupabase) return;
  if (document.visibilityState === "visible") {
    window.togyuSupabase.auth.startAutoRefresh();
  } else {
    window.togyuSupabase.auth.stopAutoRefresh();
  }
});
