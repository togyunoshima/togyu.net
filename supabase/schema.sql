-- togyu.net 新サイト Supabase スキーマ（骨組み）
-- 認証は Supabase Auth を利用する前提。会員情報は profiles に保持する。
-- Supabase開設後に SQL Editor でこのファイルを実行する。

-- 会員プロフィール（Supabase Auth のユーザーと1対1）
create table public.profiles (
  id uuid primary key references auth.users (id) on delete cascade,
  display_name text,
  plan text not null default 'free' check (plan in ('free', 'paid')),
  created_at timestamptz not null default now()
);

-- 予想投票（一人一票）
-- match_key は対戦を一意に表す文字列（例: '20261230-03' = 大会日付-対戦No）
-- choice は 'east' / 'west'（東方／西方）
create table public.votes (
  id bigint generated always as identity primary key,
  user_id uuid not null references auth.users (id) on delete cascade,
  match_key text not null,
  choice text not null check (choice in ('east', 'west')),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (user_id, match_key)  -- 一人一票（再投票は upsert で choice を更新）
);

create index votes_match_key_idx on public.votes (match_key);

-- Row Level Security
alter table public.profiles enable row level security;
alter table public.votes enable row level security;

-- profiles: 本人は自分の行を参照・更新可
create policy "profiles are viewable by owner"
  on public.profiles for select using (auth.uid() = id);
create policy "profiles are updatable by owner"
  on public.profiles for update using (auth.uid() = id);

-- votes: 集計は全員が参照可（票数の表示用）、登録・更新・削除は本人のみ
create policy "vote counts are public"
  on public.votes for select using (true);
create policy "users can insert their own vote"
  on public.votes for insert with check (auth.uid() = user_id);
create policy "users can update their own vote"
  on public.votes for update using (auth.uid() = user_id);
create policy "users can delete their own vote"
  on public.votes for delete using (auth.uid() = user_id);

-- 新規登録時に profiles を自動作成するトリガー
create or replace function public.handle_new_user()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
begin
  insert into public.profiles (id) values (new.id);
  return new;
end;
$$;

create trigger on_auth_user_created
  after insert on auth.users
  for each row execute function public.handle_new_user();

-- Data API 用の権限（プロジェクト作成時に自動付与をオフにしたため明示する）
grant select on public.votes to anon, authenticated;
grant insert, update, delete on public.votes to authenticated;
grant usage, select on sequence public.votes_id_seq to authenticated;
grant select, update on public.profiles to authenticated;
