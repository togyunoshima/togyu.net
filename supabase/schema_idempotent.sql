-- togyu.net Supabase スキーマ（再実行しても安全な版）
-- 1回目の実行で途中までできていても、これを流せば全部揃う。

create table if not exists public.profiles (
  id uuid primary key references auth.users (id) on delete cascade,
  display_name text,
  plan text not null default 'free' check (plan in ('free', 'paid')),
  created_at timestamptz not null default now()
);

create table if not exists public.votes (
  id bigint generated always as identity primary key,
  user_id uuid not null references auth.users (id) on delete cascade,
  match_key text not null,
  choice text not null check (choice in ('east', 'west')),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (user_id, match_key)
);

create index if not exists votes_match_key_idx on public.votes (match_key);

alter table public.profiles enable row level security;
alter table public.votes enable row level security;

drop policy if exists "profiles are viewable by owner" on public.profiles;
create policy "profiles are viewable by owner"
  on public.profiles for select using (auth.uid() = id);
drop policy if exists "profiles are updatable by owner" on public.profiles;
create policy "profiles are updatable by owner"
  on public.profiles for update using (auth.uid() = id);

drop policy if exists "vote counts are public" on public.votes;
create policy "vote counts are public"
  on public.votes for select using (true);
drop policy if exists "users can insert their own vote" on public.votes;
create policy "users can insert their own vote"
  on public.votes for insert with check (auth.uid() = user_id);
drop policy if exists "users can update their own vote" on public.votes;
create policy "users can update their own vote"
  on public.votes for update using (auth.uid() = user_id);
drop policy if exists "users can delete their own vote" on public.votes;
create policy "users can delete their own vote"
  on public.votes for delete using (auth.uid() = user_id);

create or replace function public.handle_new_user()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
begin
  insert into public.profiles (id) values (new.id)
  on conflict (id) do nothing;
  return new;
end;
$$;

drop trigger if exists on_auth_user_created on auth.users;
create trigger on_auth_user_created
  after insert on auth.users
  for each row execute function public.handle_new_user();

grant select on public.votes to anon, authenticated;
grant insert, update, delete on public.votes to authenticated;
grant usage, select on sequence public.votes_id_seq to authenticated;
grant select, update on public.profiles to authenticated;
