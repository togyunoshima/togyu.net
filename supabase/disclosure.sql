-- togyu.net 特商法・開示請求フォーム用スキーマ追加
-- Supabase ダッシュボードの SQL Editor に貼って実行する。再実行しても安全。
--
-- 内容:
--   tokushoho_disclosure_requests テーブル
--   （開示請求メールの送信記録。Edge Function
--     send-tokushoho-disclosure がレート制限の判定に使う）
--
-- あわせて Supabase Secrets に以下を設定すること（値はチャット等に書かない）:
--   TOKUSHOHO_NAME / TOKUSHOHO_ADDRESS / TOKUSHOHO_PHONE
--   RESEND_API_KEY（任意で DISCLOSURE_FROM）

create table if not exists public.tokushoho_disclosure_requests (
  id uuid primary key default gen_random_uuid(),
  email text not null,
  -- IPアドレスそのものは保存せず、SHA-256 ハッシュだけを残す
  ip_hash text,
  created_at timestamptz not null default now()
);

create index if not exists tokushoho_disclosure_requests_email_idx
  on public.tokushoho_disclosure_requests (email, created_at desc);

create index if not exists tokushoho_disclosure_requests_ip_idx
  on public.tokushoho_disclosure_requests (ip_hash, created_at desc)
  where ip_hash is not null;

alter table public.tokushoho_disclosure_requests enable row level security;
-- ポリシーは作らない = anon / authenticated からは一切読めない・書けない。
-- Edge Function の service role だけがアクセスできる。
revoke all on public.tokushoho_disclosure_requests from anon, authenticated;

-- Edge Function（service role）が読み書きできるようにする。
-- 新しいAPIキー方式では service_role へのテーブル権限が自動で付かない場合がある。
grant select, insert, delete on public.tokushoho_disclosure_requests to service_role;
