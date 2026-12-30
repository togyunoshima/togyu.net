-- togyu.net Web Push（投票締切リマインド通知）用SQL
-- Supabase ダッシュボードの SQL Editor で全体を貼って実行する。再実行しても安全。
--
-- あわせて必要な設定（このSQLとは別）:
--   Supabase Secrets に VAPID_PRIVATE_KEY を登録する（値は別ファイルで渡す）。
--   Edge Function send-push-reminders は GitHub 連携で自動デプロイされる。
--
-- 送信タイミング: 投票締切の1時間前と10分前（ゆぴ指定 2026-12-15）。
-- pg_cron で5分ごとに Edge Function を呼び、関数側で「今送るべきか」を判定し、
-- push_send_log で二重送信を防ぐ。

-- 購読情報（端末ごと。1人が複数端末でオンにできる）
create table if not exists public.push_subscriptions (
  id bigint generated always as identity primary key,
  user_id uuid not null references auth.users (id) on delete cascade,
  endpoint text not null unique,
  p256dh text not null,
  auth text not null,
  user_agent text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index if not exists push_subscriptions_user_idx
  on public.push_subscriptions (user_id);

alter table public.push_subscriptions enable row level security;

drop policy if exists "push subscriptions are viewable by owner"
  on public.push_subscriptions;
create policy "push subscriptions are viewable by owner"
  on public.push_subscriptions for select using (auth.uid() = user_id);

drop policy if exists "users can insert their own push subscription"
  on public.push_subscriptions;
create policy "users can insert their own push subscription"
  on public.push_subscriptions for insert with check (auth.uid() = user_id);

drop policy if exists "users can update their own push subscription"
  on public.push_subscriptions;
create policy "users can update their own push subscription"
  on public.push_subscriptions for update
  using (auth.uid() = user_id) with check (auth.uid() = user_id);

drop policy if exists "users can delete their own push subscription"
  on public.push_subscriptions;
create policy "users can delete their own push subscription"
  on public.push_subscriptions for delete using (auth.uid() = user_id);

grant select, insert, update, delete on public.push_subscriptions to authenticated;
grant usage, select on sequence public.push_subscriptions_id_seq to authenticated;
-- Edge Function（service role）が購読情報を読んで送るため
grant select, insert, update, delete on public.push_subscriptions to service_role;

-- 送信済み記録（二重送信防止。Edge Function が service role で書く）
create table if not exists public.push_send_log (
  deadline timestamptz not null,
  kind text not null check (kind in ('before_60m', 'before_10m')),
  sent_at timestamptz not null default now(),
  primary key (deadline, kind)
);

alter table public.push_send_log enable row level security;
-- 一般ユーザー向けポリシーは作らない（service role だけが読み書きする）
grant select, insert, update, delete on public.push_send_log to service_role;

-- Edge Function が締切と投票状況を読むため（service role への明示 grant が必要）
grant select on public.vote_deadlines to service_role;
grant select on public.votes to service_role;

-- 5分ごとに Edge Function を呼ぶスケジュール
create extension if not exists pg_cron;
create extension if not exists pg_net;

do $$
begin
  if exists (select 1 from cron.job where jobname = 'togyu-push-reminders') then
    perform cron.unschedule('togyu-push-reminders');
  end if;
end
$$;

select cron.schedule(
  'togyu-push-reminders',
  '*/5 * * * *',
  $$
  select net.http_post(
    url := 'https://odmponmmemzoupersgup.supabase.co/functions/v1/send-push-reminders',
    headers := '{"Content-Type": "application/json"}'::jsonb,
    body := '{"mode": "check"}'::jsonb
  );
  $$
);

-- ----------------------------------------------------------------
-- 通知設定（種類ごとに選べる通知、2026-12-30）
-- 正本は supabase/push_notifications.sql。既存購読者は投票締切
-- リマインドだけオンのまま、新しい種類はオフから始める。
-- 結果系は live_results トリガー、記事系・投票受付開始は上の
-- pg_cron（5分ごと mode:"check"）で新規分だけ送る。
