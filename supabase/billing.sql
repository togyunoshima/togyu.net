-- togyu.net 有料会員（Stripe）用スキーマ追加
-- Supabase ダッシュボードの SQL Editor に貼って実行する。再実行しても安全。
--
-- 内容:
--   1. profiles に Stripe 関連の列を追加
--   2. stripe_events テーブル（Webhook の冪等性用）
--   3. 一般ユーザーが自分で plan を paid に変えられないよう列権限を絞る

-- ---------------------------------------------------------------- 1. profiles 追加列
alter table public.profiles
  add column if not exists stripe_customer_id text,
  add column if not exists stripe_subscription_id text,
  add column if not exists subscription_status text,
  add column if not exists current_period_end timestamptz,
  add column if not exists cancel_at_period_end boolean not null default false;

-- 1つの Stripe Customer は1ユーザーだけに紐づく
create unique index if not exists profiles_stripe_customer_id_key
  on public.profiles (stripe_customer_id)
  where stripe_customer_id is not null;

create index if not exists profiles_stripe_subscription_id_idx
  on public.profiles (stripe_subscription_id)
  where stripe_subscription_id is not null;

-- ---------------------------------------------------------------- 2. stripe_events
-- Webhook イベントIDを記録して、同じイベントの再送を無視するために使う。
create table if not exists public.stripe_events (
  id text primary key,
  type text not null,
  created_at timestamptz not null default now()
);

alter table public.stripe_events enable row level security;
-- ポリシーは作らない = anon / authenticated からは一切読めない・書けない。
-- Edge Function の service role だけがアクセスできる。
revoke all on public.stripe_events from anon, authenticated;

-- ---------------------------------------------------------------- 3. plan の自己変更を防ぐ
-- これまでは authenticated に profiles 全列の update 権限があり、
-- 自分の plan を 'paid' に書き換えられてしまった。
-- display_name だけ更新可能にし、plan や Stripe 関連列は
-- Edge Function（service role）だけが変更できるようにする。
revoke update on public.profiles from authenticated;
revoke update on public.profiles from anon;
grant update (display_name) on public.profiles to authenticated;

-- select は今まで通り（RLS で自分の行だけ見える）
grant select on public.profiles to authenticated;

-- Edge Function（service role）が profiles / stripe_events を読み書きできるようにする。
-- 新しいAPIキー方式では service_role へのテーブル権限が自動で付かない場合がある。
grant select, insert, update on public.profiles to service_role;
grant select, insert, update, delete on public.stripe_events to service_role;
