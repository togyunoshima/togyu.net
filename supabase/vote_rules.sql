-- togyu.net 投票結果の公開ルール（追加SQL）
-- Supabase ダッシュボードの SQL Editor で実行する。再実行しても安全。
--
-- 公開ルール：
--   締切前の支持率（％）… 投票済みの人だけ見られる
--   締切前の東西の内訳   … 誰も見られない
--   合計の投票人数       … ログインの有無にかかわらず全員見られる
--                          （ゆぴ希望 2026-12-15。合計のみで内訳は出さない）
--   締切後の支持率・投票数 … 全員見られる
--   管理者（profiles.is_admin）の投票 … 合計人数・支持率・東西内訳の
--     集計には入れない（ゆぴ希望 2026-12-30。既存の投票分も集計側で除外。
--     本人の投票行自体は残るので、予想的中率には今まで通り反映される）
-- 締切は各大会の対戦開始時間（JST）。変更したいときは vote_deadlines を
-- update し、あわせてサイト側 data/upcoming.json の deadline も直すこと。

-- 対戦ごとの投票締切
create table if not exists public.vote_deadlines (
  match_key text primary key,
  deadline timestamptz not null
);

alter table public.vote_deadlines enable row level security;

drop policy if exists "vote deadlines are public" on public.vote_deadlines;
create policy "vote deadlines are public"
  on public.vote_deadlines for select using (true);

grant select on public.vote_deadlines to anon, authenticated;

-- 年末年始4大会34試合の締切（各大会の対戦開始時間 JST）
insert into public.vote_deadlines (match_key, deadline) values
  ('20261230-01', '2026-12-30T13:00:00+09:00'),
  ('20261230-02', '2026-12-30T13:00:00+09:00'),
  ('20261230-03', '2026-12-30T13:00:00+09:00'),
  ('20261230-04', '2026-12-30T13:00:00+09:00'),
  ('20261230-05', '2026-12-30T13:00:00+09:00'),
  ('20261230-06', '2026-12-30T13:00:00+09:00'),
  ('20261230-07', '2026-12-30T13:00:00+09:00'),
  ('20261230-08', '2026-12-30T13:00:00+09:00'),
  ('20270101-01', '2027-01-01T13:00:00+09:00'),
  ('20270101-02', '2027-01-01T13:00:00+09:00'),
  ('20270101-03', '2027-01-01T13:00:00+09:00'),
  ('20270101-04', '2027-01-01T13:00:00+09:00'),
  ('20270101-05', '2027-01-01T13:00:00+09:00'),
  ('20270101-06', '2027-01-01T13:00:00+09:00'),
  ('20270101-07', '2027-01-01T13:00:00+09:00'),
  ('20270101-08', '2027-01-01T13:00:00+09:00'),
  ('20270101-09', '2027-01-01T13:00:00+09:00'),
  ('20270102-01', '2027-01-02T09:30:00+09:00'),
  ('20270102-02', '2027-01-02T09:30:00+09:00'),
  ('20270102-03', '2027-01-02T09:30:00+09:00'),
  ('20270102-04', '2027-01-02T09:30:00+09:00'),
  ('20270102-05', '2027-01-02T09:30:00+09:00'),
  ('20270102-06', '2027-01-02T09:30:00+09:00'),
  ('20270102-07', '2027-01-02T09:30:00+09:00'),
  ('20270102-08', '2027-01-02T09:30:00+09:00'),
  ('20270103-01', '2027-01-03T13:00:00+09:00'),
  ('20270103-02', '2027-01-03T13:00:00+09:00'),
  ('20270103-03', '2027-01-03T13:00:00+09:00'),
  ('20270103-04', '2027-01-03T13:00:00+09:00'),
  ('20270103-05', '2027-01-03T13:00:00+09:00'),
  ('20270103-06', '2027-01-03T13:00:00+09:00'),
  ('20270103-07', '2027-01-03T13:00:00+09:00'),
  ('20270103-08', '2027-01-03T13:00:00+09:00'),
  ('20270103-09', '2027-01-03T13:00:00+09:00')
on conflict (match_key) do update set deadline = excluded.deadline;

-- votes の参照は本人の行のみ（APIを直接叩いて数える抜け道を塞ぐ）
-- 集計は下の vote_stats() 経由でのみ公開ルールに従って返す
drop policy if exists "vote counts are public" on public.votes;
drop policy if exists "users can view their own vote" on public.votes;
create policy "users can view their own vote"
  on public.votes for select using (auth.uid() = user_id);

-- 公開ルールに従った集計を返すRPC
--   締切後         … east_count / west_count / total / east_pct を返す
--   締切前・投票済み … east_pct のみ返す（件数は null）
--   締切前・未投票   … 行自体を返さない
create or replace function public.vote_stats()
returns table (
  match_key text,
  east_count bigint,
  west_count bigint,
  total bigint,
  east_pct numeric
)
language sql
security definer
set search_path = public
stable
as $$
  select
    d.match_key,
    case when now() >= d.deadline then coalesce(c.east, 0) end,
    case when now() >= d.deadline then coalesce(c.west, 0) end,
    case when now() >= d.deadline
      then coalesce(c.east, 0) + coalesce(c.west, 0) end,
    case
      when coalesce(c.east, 0) + coalesce(c.west, 0) > 0
        then round(coalesce(c.east, 0)::numeric * 100
                   / (coalesce(c.east, 0) + coalesce(c.west, 0)), 1)
    end
  from public.vote_deadlines d
  left join (
    select v.match_key,
           count(*) filter (where v.choice = 'east') as east,
           count(*) filter (where v.choice = 'west') as west
    from public.votes v
    left join public.profiles pr on pr.id = v.user_id
    where not coalesce(pr.is_admin, false)
    group by v.match_key
  ) c on c.match_key = d.match_key
  where now() >= d.deadline
     or exists (
          select 1 from public.votes v
          where v.match_key = d.match_key and v.user_id = auth.uid()
        );
$$;

revoke execute on function public.vote_stats() from public;
grant execute on function public.vote_stats() to anon, authenticated;

-- 合計の投票人数だけを返すRPC（ゆぴ希望 2026-12-15）
-- トップページの注目の対戦と予想ページで、ログインの有無にかかわらず
-- 「現在○人が投票中」と表示するためのもの。東西の内訳・支持率は返さない。
create or replace function public.vote_totals()
returns table (
  match_key text,
  total bigint
)
language sql
security definer
set search_path = public
stable
as $$
  select
    d.match_key,
    coalesce(c.total, 0)
  from public.vote_deadlines d
  left join (
    select v.match_key, count(*) as total
    from public.votes v
    left join public.profiles pr on pr.id = v.user_id
    where not coalesce(pr.is_admin, false)
    group by v.match_key
  ) c on c.match_key = d.match_key;
$$;

revoke execute on function public.vote_totals() from public;
grant execute on function public.vote_totals() to anon, authenticated;

-- 投票締切をDB側でも止める（2026-12-23追加。単体ファイル:
-- ~/workspace/your_files/togyu-sql-20261223/投票締切DB対策-20261223.sql）
-- 締切後の投票・変更・取り消しをポリシーで拒否する。再実行しても安全。
drop policy if exists "users can insert their own vote" on public.votes;
create policy "users can insert their own vote"
  on public.votes for insert
  with check (
    auth.uid() = user_id
    and exists (
      select 1 from public.vote_deadlines d
      where d.match_key = votes.match_key
        and now() < d.deadline
    )
  );

drop policy if exists "users can update their own vote" on public.votes;
create policy "users can update their own vote"
  on public.votes for update
  using (
    auth.uid() = user_id
    and exists (
      select 1 from public.vote_deadlines d
      where d.match_key = votes.match_key
        and now() < d.deadline
    )
  )
  with check (
    auth.uid() = user_id
    and exists (
      select 1 from public.vote_deadlines d
      where d.match_key = votes.match_key
        and now() < d.deadline
    )
  );

drop policy if exists "users can delete their own vote" on public.votes;
create policy "users can delete their own vote"
  on public.votes for delete
  using (
    auth.uid() = user_id
    and exists (
      select 1 from public.vote_deadlines d
      where d.match_key = votes.match_key
        and now() < d.deadline
    )
  );
