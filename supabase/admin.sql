-- togyu.net 管理ページ（ゆぴ専用）セットアップ
-- Supabase ダッシュボード → SQL Editor → New query にこのファイル全体を貼って Run する。
-- 何度実行しても大丈夫な書き方にしてある（冪等）。
--
-- できること:
--   * page_views テーブルにアクセス計測（パス・タイトル・セッション・ログイン中なら user_id）を記録
--   * profiles.is_admin = true の人だけ admin_stats() で統計を見られる
--     （今見てる人数／今ログイン中数／今日の訪問者・PV／会員数 無料・有料／
--       過去56日（8週）の日別／ページ別PV 今日・過去7日・全期間 各上位50／
--       訪問者内訳 未会員・無料会員・有料会員・無料招待 今日・過去7日・全期間）
--   * admin_day_stats(日付) で棒グラフを押した日の詳細
--     （表示数／訪問者／内訳／投稿とページ上位50）も見られる
--   * 会員数は、本人（is_admin）と無料招待（is_complimentary）を除いて数える
--   * 閲覧統計は管理者（is_admin）の閲覧を除く（無料招待の閲覧は「無料招待」区分で別に表示）
--
-- 実行後、最後の「管理者登録」の update を自分のメールアドレスに書き換えて
-- もう一度 Run すること（このファイル内ではコメントアウトしてある）。

-- ---------------------------------------------------------------- 管理者フラグ
alter table public.profiles
  add column if not exists is_admin boolean not null default false;

-- 無料招待（知り合いを支払いなしで有料会員扱いにしたアカウント）フラグ。
-- 会員数の集計から除外し、閲覧統計では「無料招待」区分に分けるために使う。
alter table public.profiles
  add column if not exists is_complimentary boolean not null default false;

-- 一般ユーザーが自分の is_admin / is_complimentary / plan を書き換えられないようにする
-- （billing.sql と同じ制限を再確認。display_name だけ更新可）
revoke update on public.profiles from authenticated;
revoke update on public.profiles from anon;
grant update (display_name) on public.profiles to authenticated;
grant select on public.profiles to authenticated;

-- ---------------------------------------------------------------- アクセス計測
create table if not exists public.page_views (
  id bigint generated always as identity primary key,
  path text not null check (char_length(path) between 1 and 500),
  session_id text not null check (char_length(session_id) between 1 and 100),
  user_id uuid references auth.users (id) on delete set null,
  created_at timestamptz not null default now()
);

-- ページタイトル（既存テーブルへの追加も冪等に）
alter table public.page_views
  add column if not exists title text
  check (title is null or char_length(title) <= 500);

create index if not exists page_views_created_at_idx
  on public.page_views (created_at desc);
create index if not exists page_views_session_idx
  on public.page_views (session_id, created_at desc);
create index if not exists page_views_user_idx
  on public.page_views (user_id, created_at desc)
  where user_id is not null;

alter table public.page_views enable row level security;

-- 記録（insert）だけ全員可。user_id は未ログインなら null、
-- ログイン中なら本人の id だけ入れられる（他人の id は詐称できない）。
-- select ポリシーは作らないので、誰も生データを読めない。
drop policy if exists "anyone can record a page view" on public.page_views;
create policy "anyone can record a page view"
  on public.page_views for insert
  to anon, authenticated
  with check (user_id is null or user_id = auth.uid());

revoke all on public.page_views from anon, authenticated;
grant insert on public.page_views to anon, authenticated;
grant usage, select on sequence public.page_views_id_seq to anon, authenticated;

-- ---------------------------------------------------------------- 管理統計RPC
-- profiles.is_admin = true の呼び出しユーザーだけに統計JSONを返す。
-- 日付の区切りは日本時間（Asia/Tokyo）。
create or replace function public.admin_stats()
returns jsonb
language plpgsql
security definer
set search_path = public
as $$
declare
  v_is_admin boolean;
  v_today date := (now() at time zone 'Asia/Tokyo')::date;
  v_today_start timestamptz := (v_today::timestamp at time zone 'Asia/Tokyo');
  v_week_start timestamptz := ((v_today - 6)::timestamp at time zone 'Asia/Tokyo');
  v_result jsonb;
begin
  select coalesce(p.is_admin, false) into v_is_admin
    from public.profiles p
   where p.id = auth.uid();

  if auth.uid() is null or not coalesce(v_is_admin, false) then
    raise exception 'not admin' using errcode = '42501';
  end if;

  select jsonb_build_object(
    'generated_at', now(),
    'now', jsonb_build_object(
      -- 直近5分に見たセッション数 = 今サイトを見てる人数（目安）
      'visitors', (select count(distinct session_id)
                     from public.page_views
                    where created_at >= now() - interval '5 minutes'
                       and (user_id is null or user_id not in (select id from public.profiles where coalesce(is_admin,false)))),
      -- 直近5分に見たログイン中ユーザー数 = 今ログイン中数（目安）
      'logged_in', (select count(distinct user_id)
                      from public.page_views
                     where created_at >= now() - interval '5 minutes'
                       and user_id is not null
                       and (user_id is null or user_id not in (select id from public.profiles where coalesce(is_admin,false))))
    ),
    'today', jsonb_build_object(
      'date', v_today,
      'visitors', (select count(distinct session_id)
                     from public.page_views
                    where created_at >= v_today_start
                                and (user_id is null or user_id not in (select id from public.profiles where coalesce(is_admin,false)))),
      'page_views', (select count(*)
                       from public.page_views
                      where created_at >= v_today_start
                                and (user_id is null or user_id not in (select id from public.profiles where coalesce(is_admin,false)))),
      'logged_in_visitors', (select count(distinct user_id)
                               from public.page_views
                              where created_at >= v_today_start
                                and user_id is not null
                                and (user_id is null or user_id not in (select id from public.profiles where coalesce(is_admin,false))))
    ),
    -- 会員数は本人（is_admin）と無料招待（is_complimentary）を除く。
    -- total は表示対象（free + paid）の合計。
    'members', jsonb_build_object(
      'free', (select count(*) from public.profiles
                where plan = 'free'
                  and not coalesce(is_admin, false)
                  and not coalesce(is_complimentary, false)),
      'paid', (select count(*) from public.profiles
                where plan = 'paid'
                  and not coalesce(is_admin, false)
                  and not coalesce(is_complimentary, false)),
      'total', (select count(*) from public.profiles
                 where plan in ('free', 'paid')
                   and not coalesce(is_admin, false)
                   and not coalesce(is_complimentary, false)),
      'excluded', (select count(*) from public.profiles
                    where coalesce(is_admin, false)
                       or coalesce(is_complimentary, false)),
      'excluded_admin', (select count(*) from public.profiles
                          where coalesce(is_admin, false)),
      'excluded_complimentary', (select count(*) from public.profiles
                                  where coalesce(is_complimentary, false)
                                    and not coalesce(is_admin, false))
    ),
    'last_7_days', coalesce((
      select jsonb_agg(row_to_json(d) order by d.date)
        from (
          select gs::date as date,
                 count(distinct pv.session_id) as visitors,
                 count(pv.id) as page_views
            from generate_series(v_today - 6, v_today, interval '1 day') gs
            left join public.page_views pv
              on pv.created_at >= (gs::timestamp at time zone 'Asia/Tokyo')
             and pv.created_at < ((gs + interval '1 day')::timestamp
                                  at time zone 'Asia/Tokyo')
             and (pv.user_id is null or pv.user_id not in
                    (select id from public.profiles where coalesce(is_admin,false)))
           group by gs
        ) d
    ), '[]'::jsonb),
    'last_14_days', coalesce((
      select jsonb_agg(row_to_json(d) order by d.date)
        from (
          select gs::date as date,
                 count(distinct pv.session_id) as visitors,
                 count(pv.id) as page_views
            from generate_series(v_today - 13, v_today, interval '1 day') gs
            left join public.page_views pv
              on pv.created_at >= (gs::timestamp at time zone 'Asia/Tokyo')
             and pv.created_at < ((gs + interval '1 day')::timestamp
                                  at time zone 'Asia/Tokyo')
             and (pv.user_id is null or pv.user_id not in
                    (select id from public.profiles where coalesce(is_admin,false)))
           group by gs
        ) d
    ), '[]'::jsonb),
    'last_56_days', coalesce((
      select jsonb_agg(row_to_json(d) order by d.date)
        from (
          select gs::date as date,
                 count(distinct pv.session_id) as visitors,
                 count(pv.id) as page_views
            from generate_series(v_today - 55, v_today, interval '1 day') gs
            left join public.page_views pv
              on pv.created_at >= (gs::timestamp at time zone 'Asia/Tokyo')
             and pv.created_at < ((gs + interval '1 day')::timestamp
                                  at time zone 'Asia/Tokyo')
             and (pv.user_id is null or pv.user_id not in
                    (select id from public.profiles where coalesce(is_admin,false)))
           group by gs
        ) d
    ), '[]'::jsonb),
    -- 訪問者内訳: 未会員(user_id null)／無料会員／有料会員／無料招待。
    -- 無料招待は有料会員に含めず別区分にする。管理者は除外。
    -- 0回の区分は行自体が出ない。
    'breakdown_today', coalesce((
      select jsonb_agg(row_to_json(b) order by b.sort_order)
        from (
          select segment, sort_order,
                 count(distinct visitor_key) as visitors,
                 count(*) as page_views
            from (
              select case
                       when pv.user_id is null then 'guest'
                       when coalesce(pr.is_complimentary, false) then 'complimentary'
                       when pr.plan = 'paid' then 'paid'
                       else 'free'
                     end as segment,
                     case
                       when pv.user_id is null then 1
                       when coalesce(pr.is_complimentary, false) then 4
                       when pr.plan = 'paid' then 3
                       else 2
                     end as sort_order,
                     coalesce(pv.user_id::text, pv.session_id) as visitor_key
                from public.page_views pv
                left join public.profiles pr on pr.id = pv.user_id
               where pv.created_at >= v_today_start
                 and (pv.user_id is null or not coalesce(pr.is_admin, false))
            ) classified
           group by segment, sort_order
          having count(*) > 0
        ) b
    ), '[]'::jsonb),
    'breakdown_week', coalesce((
      select jsonb_agg(row_to_json(b) order by b.sort_order)
        from (
          select segment, sort_order,
                 count(distinct visitor_key) as visitors,
                 count(*) as page_views
            from (
              select case
                       when pv.user_id is null then 'guest'
                       when coalesce(pr.is_complimentary, false) then 'complimentary'
                       when pr.plan = 'paid' then 'paid'
                       else 'free'
                     end as segment,
                     case
                       when pv.user_id is null then 1
                       when coalesce(pr.is_complimentary, false) then 4
                       when pr.plan = 'paid' then 3
                       else 2
                     end as sort_order,
                     coalesce(pv.user_id::text, pv.session_id) as visitor_key
                from public.page_views pv
                left join public.profiles pr on pr.id = pv.user_id
               where pv.created_at >= v_week_start
                 and (pv.user_id is null or not coalesce(pr.is_admin, false))
            ) classified
           group by segment, sort_order
          having count(*) > 0
        ) b
    ), '[]'::jsonb),
    'breakdown_all', coalesce((
      select jsonb_agg(row_to_json(b) order by b.sort_order)
        from (
          select segment, sort_order,
                 count(distinct visitor_key) as visitors,
                 count(*) as page_views
            from (
              select case
                       when pv.user_id is null then 'guest'
                       when coalesce(pr.is_complimentary, false) then 'complimentary'
                       when pr.plan = 'paid' then 'paid'
                       else 'free'
                     end as segment,
                     case
                       when pv.user_id is null then 1
                       when coalesce(pr.is_complimentary, false) then 4
                       when pr.plan = 'paid' then 3
                       else 2
                     end as sort_order,
                     coalesce(pv.user_id::text, pv.session_id) as visitor_key
                from public.page_views pv
                left join public.profiles pr on pr.id = pv.user_id
               where true
                 and (pv.user_id is null or not coalesce(pr.is_admin, false))
            ) classified
           group by segment, sort_order
          having count(*) > 0
        ) b
    ), '[]'::jsonb),
    'popular_today', coalesce((
      select jsonb_agg(row_to_json(p) order by p.page_views desc, p.path)
        from (
          select pv.path,
                 (array_agg(pv.title order by pv.created_at desc)
                    filter (where pv.title is not null and pv.title <> ''))[1]
                   as title,
                 count(*) as page_views,
                 count(distinct pv.session_id) as visitors,
                 count(*) filter (where pv.user_id is null) as guest_page_views,
                 count(distinct pv.session_id) filter (where pv.user_id is null) as guest_visitors,
                 count(*) filter (where pv.user_id is not null and coalesce(pr.plan,'free') <> 'paid') as free_page_views,
                 count(distinct pv.user_id) filter (where pv.user_id is not null and coalesce(pr.plan,'free') <> 'paid') as free_visitors,
                 count(*) filter (where pr.plan = 'paid' and not coalesce(pr.is_complimentary, false)) as paid_page_views,
                 count(distinct pv.user_id) filter (where pr.plan = 'paid' and not coalesce(pr.is_complimentary, false)) as paid_visitors,
                 count(*) filter (where coalesce(pr.is_complimentary, false)) as complimentary_page_views,
                 count(distinct pv.user_id) filter (where coalesce(pr.is_complimentary, false)) as complimentary_visitors
            from public.page_views pv
            left join public.profiles pr on pr.id = pv.user_id
           where pv.created_at >= v_today_start
             and (pv.user_id is null or not coalesce(pr.is_admin, false))
           group by pv.path
           order by count(*) desc, pv.path
           limit 50
        ) p
    ), '[]'::jsonb),
    'popular_week', coalesce((
      select jsonb_agg(row_to_json(p) order by p.page_views desc, p.path)
        from (
          select pv.path,
                 (array_agg(pv.title order by pv.created_at desc)
                    filter (where pv.title is not null and pv.title <> ''))[1]
                   as title,
                 count(*) as page_views,
                 count(distinct pv.session_id) as visitors,
                 count(*) filter (where pv.user_id is null) as guest_page_views,
                 count(distinct pv.session_id) filter (where pv.user_id is null) as guest_visitors,
                 count(*) filter (where pv.user_id is not null and coalesce(pr.plan,'free') <> 'paid') as free_page_views,
                 count(distinct pv.user_id) filter (where pv.user_id is not null and coalesce(pr.plan,'free') <> 'paid') as free_visitors,
                 count(*) filter (where pr.plan = 'paid' and not coalesce(pr.is_complimentary, false)) as paid_page_views,
                 count(distinct pv.user_id) filter (where pr.plan = 'paid' and not coalesce(pr.is_complimentary, false)) as paid_visitors,
                 count(*) filter (where coalesce(pr.is_complimentary, false)) as complimentary_page_views,
                 count(distinct pv.user_id) filter (where coalesce(pr.is_complimentary, false)) as complimentary_visitors
            from public.page_views pv
            left join public.profiles pr on pr.id = pv.user_id
           where pv.created_at >= v_week_start
             and (pv.user_id is null or not coalesce(pr.is_admin, false))
           group by pv.path
           order by count(*) desc, pv.path
           limit 50
        ) p
    ), '[]'::jsonb),
    'popular_all', coalesce((
      select jsonb_agg(row_to_json(p) order by p.page_views desc, p.path)
        from (
          select pv.path,
                 (array_agg(pv.title order by pv.created_at desc)
                    filter (where pv.title is not null and pv.title <> ''))[1]
                   as title,
                 count(*) as page_views,
                 count(distinct pv.session_id) as visitors,
                 count(*) filter (where pv.user_id is null) as guest_page_views,
                 count(distinct pv.session_id) filter (where pv.user_id is null) as guest_visitors,
                 count(*) filter (where pv.user_id is not null and coalesce(pr.plan,'free') <> 'paid') as free_page_views,
                 count(distinct pv.user_id) filter (where pv.user_id is not null and coalesce(pr.plan,'free') <> 'paid') as free_visitors,
                 count(*) filter (where pr.plan = 'paid' and not coalesce(pr.is_complimentary, false)) as paid_page_views,
                 count(distinct pv.user_id) filter (where pr.plan = 'paid' and not coalesce(pr.is_complimentary, false)) as paid_visitors,
                 count(*) filter (where coalesce(pr.is_complimentary, false)) as complimentary_page_views,
                 count(distinct pv.user_id) filter (where coalesce(pr.is_complimentary, false)) as complimentary_visitors
            from public.page_views pv
            left join public.profiles pr on pr.id = pv.user_id
           where true
             and (pv.user_id is null or not coalesce(pr.is_admin, false))
           group by pv.path
           order by count(*) desc, pv.path
           limit 50
        ) p
    ), '[]'::jsonb)
  ) into v_result;

  return v_result;
end;
$$;

revoke execute on function public.admin_stats() from public;
revoke execute on function public.admin_stats() from anon;
grant execute on function public.admin_stats() to authenticated;

-- ---------------------------------------------------------------- 日別詳細RPC
-- 棒グラフの棒を押した日の統計。admin_stats() と同じく
-- profiles.is_admin = true の呼び出しユーザーだけに返す。
-- 日付の区切りは日本時間（Asia/Tokyo）。管理者の閲覧は除外し、
-- 無料招待は有料会員に含めず「無料招待」区分で別に表示する。0回の区分は行が出ない。
create or replace function public.admin_day_stats(p_date date)
returns jsonb
language plpgsql
security definer
set search_path = public
as $$
declare
  v_is_admin boolean;
  v_start timestamptz := (p_date::timestamp at time zone 'Asia/Tokyo');
  v_end timestamptz := ((p_date + 1)::timestamp at time zone 'Asia/Tokyo');
  v_result jsonb;
begin
  select coalesce(p.is_admin, false) into v_is_admin
    from public.profiles p
   where p.id = auth.uid();

  if auth.uid() is null or not coalesce(v_is_admin, false) then
    raise exception 'not admin' using errcode = '42501';
  end if;

  select jsonb_build_object(
    'date', p_date,
    'visitors', (select count(distinct pv.session_id)
                   from public.page_views pv
                   left join public.profiles pr on pr.id = pv.user_id
                  where pv.created_at >= v_start
                    and pv.created_at < v_end
                    and (pv.user_id is null
                         or not coalesce(pr.is_admin, false))),
    'page_views', (select count(*)
                     from public.page_views pv
                     left join public.profiles pr on pr.id = pv.user_id
                    where pv.created_at >= v_start
                      and pv.created_at < v_end
                      and (pv.user_id is null
                           or not coalesce(pr.is_admin, false))),
    'breakdown', coalesce((
      select jsonb_agg(row_to_json(b) order by b.sort_order)
        from (
          select segment, sort_order,
                 count(distinct visitor_key) as visitors,
                 count(*) as page_views
            from (
              select case
                       when pv.user_id is null then 'guest'
                       when coalesce(pr.is_complimentary, false) then 'complimentary'
                       when pr.plan = 'paid' then 'paid'
                       else 'free'
                     end as segment,
                     case
                       when pv.user_id is null then 1
                       when coalesce(pr.is_complimentary, false) then 4
                       when pr.plan = 'paid' then 3
                       else 2
                     end as sort_order,
                     coalesce(pv.user_id::text, pv.session_id) as visitor_key
                from public.page_views pv
                left join public.profiles pr on pr.id = pv.user_id
               where pv.created_at >= v_start
                 and pv.created_at < v_end
                 and (pv.user_id is null or not coalesce(pr.is_admin, false))
            ) classified
           group by segment, sort_order
          having count(*) > 0
        ) b
    ), '[]'::jsonb),
    'popular', coalesce((
      select jsonb_agg(row_to_json(p) order by p.page_views desc, p.path)
        from (
          select pv.path,
                 (array_agg(pv.title order by pv.created_at desc)
                    filter (where pv.title is not null and pv.title <> ''))[1]
                   as title,
                 count(*) as page_views,
                 count(distinct pv.session_id) as visitors,
                 count(*) filter (where pv.user_id is null) as guest_page_views,
                 count(distinct pv.session_id) filter (where pv.user_id is null) as guest_visitors,
                 count(*) filter (where pv.user_id is not null and coalesce(pr.plan,'free') <> 'paid') as free_page_views,
                 count(distinct pv.user_id) filter (where pv.user_id is not null and coalesce(pr.plan,'free') <> 'paid') as free_visitors,
                 count(*) filter (where pr.plan = 'paid' and not coalesce(pr.is_complimentary, false)) as paid_page_views,
                 count(distinct pv.user_id) filter (where pr.plan = 'paid' and not coalesce(pr.is_complimentary, false)) as paid_visitors,
                 count(*) filter (where coalesce(pr.is_complimentary, false)) as complimentary_page_views,
                 count(distinct pv.user_id) filter (where coalesce(pr.is_complimentary, false)) as complimentary_visitors
            from public.page_views pv
            left join public.profiles pr on pr.id = pv.user_id
           where pv.created_at >= v_start
             and pv.created_at < v_end
             and (pv.user_id is null or not coalesce(pr.is_admin, false))
           group by pv.path
           order by count(*) desc, pv.path
           limit 50
        ) p
    ), '[]'::jsonb)
  ) into v_result;

  return v_result;
end;
$$;

revoke execute on function public.admin_day_stats(date) from public;
revoke execute on function public.admin_day_stats(date) from anon;
grant execute on function public.admin_day_stats(date) to authenticated;

-- ---------------------------------------------------------------- 管理者登録
-- ★ここを自分のメールアドレスに書き換えて、コメントを外して Run する。
--   メールアドレスはこのファイルやチャットに残さないこと。
--
-- update public.profiles
--    set is_admin = true
--  where id = (select id from auth.users where email = 'ここに自分のメールアドレス');
--
-- 確認用（is_admin が true になっていればOK）:
-- select p.plan, p.is_admin, p.is_complimentary
--   from public.profiles p
--   join auth.users u on u.id = p.id
--  where u.email = 'ここに自分のメールアドレス';

-- ---------------------------------------------------------------- 無料招待の登録
-- 知り合いを支払いなしで有料会員扱いにする時は、plan と一緒に
-- is_complimentary = true も付けること（会員数から除外され、閲覧統計では無料招待区分になる）。
-- 既に無料招待にしたアカウントも、下の文で後から付けられる。
-- メールアドレスはこのファイルやチャットに残さないこと。1人ずつ実行する。
--
-- update public.profiles
--    set plan = 'paid', is_complimentary = true
--  where id = (select id from auth.users
--               where email = 'ここに知り合いのメールアドレス');

-- ---------------------------------------------------------------- 登録者数（日別）
-- 管理ページの「登録者数（日別）」用。単体で貼って実行する場合は
-- 登録者数-20261225.sql／登録者数-20261226.sql（期間指定版）と
-- 同じ内容。何度実行しても大丈夫（冪等）。
-- 無料登録は profiles.created_at、有料登録は paid_started_at で数える。
-- 本人（is_admin）と無料招待（is_complimentary）は数えず、
-- 同じ日に有料登録した人は有料登録だけに数える。日付は日本時間。
alter table public.profiles
  add column if not exists paid_started_at timestamptz;

create or replace function public.record_paid_started_at()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
begin
  if new.plan = 'paid'
     and coalesce(old.plan, 'free') <> 'paid'
     and new.paid_started_at is null then
    new.paid_started_at := now();
  end if;
  return new;
end;
$$;

drop trigger if exists profiles_record_paid_started_at on public.profiles;
create trigger profiles_record_paid_started_at
  before update of plan on public.profiles
  for each row
  execute function public.record_paid_started_at();

-- 無料期間中（trialing、30日）の既存有料会員は期間終了日から逆算して埋める
update public.profiles
   set paid_started_at = current_period_end - interval '30 days'
 where plan = 'paid'
   and subscription_status = 'trialing'
   and current_period_end is not null
   and paid_started_at is null;

-- 期間指定版（2026-12-26追加）。p_days=7/30 は直近その日数、
-- p_days=0（または null）は最初の登録日から今日までの全期間。
-- 引数なしで呼ぶと従来通り直近7日（旧管理ページ互換）。
-- 単体で貼って実行する場合は 登録者数-20261226.sql と同じ内容。
drop function if exists public.admin_signup_stats();

create or replace function public.admin_signup_stats(p_days integer default 7)
returns jsonb
language plpgsql
security definer
set search_path = public
as $$
declare
  v_is_admin boolean;
  v_today date := (now() at time zone 'Asia/Tokyo')::date;
  v_start date;
  v_result jsonb;
begin
  select coalesce(p.is_admin, false) into v_is_admin
    from public.profiles p
   where p.id = auth.uid();

  if auth.uid() is null or not coalesce(v_is_admin, false) then
    raise exception 'not admin' using errcode = '42501';
  end if;

  if p_days is null or p_days <= 0 then
    select least(
             coalesce(min((p.created_at at time zone 'Asia/Tokyo')::date),
                      v_today),
             coalesce(min((p.paid_started_at at time zone 'Asia/Tokyo')::date),
                      v_today))
      into v_start
      from public.profiles p
     where not coalesce(p.is_admin, false)
       and not coalesce(p.is_complimentary, false);
    v_start := coalesce(v_start, v_today);
  else
    v_start := v_today - (least(p_days, 3660) - 1);
  end if;

  with days as (
    select gs::date as date
      from generate_series(v_start, v_today, interval '1 day') gs
  ),
  counted as (
    select d.date,
           (select count(*) from public.profiles p
             where (p.created_at at time zone 'Asia/Tokyo')::date = d.date
               and not coalesce(p.is_admin, false)
               and not coalesce(p.is_complimentary, false)
               and (p.paid_started_at is null
                    or (p.paid_started_at at time zone 'Asia/Tokyo')::date
                         > d.date)) as free,
           (select count(*) from public.profiles p
             where (p.paid_started_at at time zone 'Asia/Tokyo')::date = d.date
               and not coalesce(p.is_admin, false)
               and not coalesce(p.is_complimentary, false)) as paid
      from days d
  )
  select jsonb_build_object(
    'today', jsonb_build_object(
      'date', v_today,
      'free', coalesce((select free from counted where date = v_today), 0),
      'paid', coalesce((select paid from counted where date = v_today), 0)
    ),
    'days', coalesce((
      select jsonb_agg(row_to_json(c) order by c.date) from counted c
    ), '[]'::jsonb),
    'last_7_days', coalesce((
      select jsonb_agg(row_to_json(c) order by c.date)
        from counted c
       where c.date > v_today - 7
    ), '[]'::jsonb)
  ) into v_result;

  return v_result;
end;
$$;

revoke execute on function public.admin_signup_stats(integer) from public;
revoke execute on function public.admin_signup_stats(integer) from anon;
grant execute on function public.admin_signup_stats(integer) to authenticated;

-- ---------------------------------------------------------------- 退会数（2026-12-27追加）
-- 管理ページ「会員の増減（日別）」の退会数用。単体で貼って実行する場合は
-- 退会数-20261227.sql と同じ内容（member_events テーブル＋記録トリガー＋
-- admin_signup_stats の退会数入り版）。何度実行しても大丈夫（冪等）。
-- 有料退会は解約手続きをした日、無料退会はアカウント削除の日で数える。
-- 本人と無料招待は数えない。日付は日本時間。
-- togyu.net 管理ページ「会員の増減（日別）」退会数追加（2026-12-27）
-- Supabase の SQL Editor にそのまま貼って Run するだけ。
-- メール入力不要。何度実行しても大丈夫（冪等）。
--
-- 退会の数え方:
--   有料退会 = 有料会員の解約手続きをした日
--     （解約予約が入った時点で記録。請求期間の終わりまで
--       有料表示のままなのは今まで通り）
--     解約手続きなしで有料が終わった場合（支払い失敗など）は
--     有料が終わった日に記録します。
--   無料退会 = 無料会員のアカウントが削除された日
--     （今のサイトに退会ボタンは無いので、Supabase側で
--       アカウントを消した時だけ記録されます）
-- 本人（is_admin）と無料招待（is_complimentary）は数えません。
-- 日付は日本時間です。
--
-- 過去分の扱い:
--   既に有料が終わっている人は、期間終了日を退会日として埋めます。
--   解約予約済みでまだ有料期間中の人は、手続きした日が
--   DBに残っていないため埋められず、有料が終わった日に数えます。

-- ---------------------------------------------------------------- 退会イベント記録
create table if not exists public.member_events (
  id bigint generated always as identity primary key,
  user_id uuid not null,
  kind text not null check (kind in ('free_cancel', 'paid_cancel')),
  is_admin boolean not null default false,
  is_complimentary boolean not null default false,
  created_at timestamptz not null default now()
);

create index if not exists member_events_created_at_idx
  on public.member_events (created_at);
create index if not exists member_events_user_idx
  on public.member_events (user_id, kind, created_at);

alter table public.member_events enable row level security;
-- ポリシーは作らない = anon / authenticated からは読めない・書けない。
-- 管理ページは admin_signup_stats（security definer）経由で集計だけ受け取る。
revoke all on public.member_events from anon, authenticated;
grant select, insert, update, delete on public.member_events to service_role;

-- 有料会員の解約を記録する
create or replace function public.record_paid_cancel()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
begin
  -- 解約手続き（解約予約）が入った時
  if new.plan = 'paid'
     and coalesce(old.cancel_at_period_end, false) = false
     and coalesce(new.cancel_at_period_end, false) = true then
    insert into public.member_events
      (user_id, kind, is_admin, is_complimentary)
    values (new.id, 'paid_cancel',
            coalesce(new.is_admin, false),
            coalesce(new.is_complimentary, false));
  -- 解約手続きの記録が無いまま有料が終わった時
  -- （支払い失敗や、このSQL実行前から解約予約済みだった人）
  elsif coalesce(old.plan, 'free') = 'paid'
     and new.plan = 'free'
     and coalesce(new.subscription_status, '') in
         ('canceled', 'unpaid', 'incomplete_expired')
     and not exists (
       select 1 from public.member_events e
        where e.user_id = new.id
          and e.kind = 'paid_cancel'
          and e.created_at > now() - interval '40 days') then
    insert into public.member_events
      (user_id, kind, is_admin, is_complimentary)
    values (new.id, 'paid_cancel',
            coalesce(new.is_admin, false),
            coalesce(new.is_complimentary, false));
  end if;
  return new;
end;
$$;

drop trigger if exists profiles_record_paid_cancel on public.profiles;
create trigger profiles_record_paid_cancel
  before update of plan, cancel_at_period_end, subscription_status
  on public.profiles
  for each row
  execute function public.record_paid_cancel();

-- アカウント削除を記録する（無料退会／有料退会）
create or replace function public.record_account_delete()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
begin
  if old.plan = 'paid' then
    -- 解約手続き済みで既に数えた人は二重に数えない
    if not exists (
      select 1 from public.member_events e
       where e.user_id = old.id
         and e.kind = 'paid_cancel'
         and e.created_at > now() - interval '40 days') then
      insert into public.member_events
        (user_id, kind, is_admin, is_complimentary)
      values (old.id, 'paid_cancel',
              coalesce(old.is_admin, false),
              coalesce(old.is_complimentary, false));
    end if;
  else
    insert into public.member_events
      (user_id, kind, is_admin, is_complimentary)
    values (old.id, 'free_cancel',
            coalesce(old.is_admin, false),
            coalesce(old.is_complimentary, false));
  end if;
  return old;
end;
$$;

drop trigger if exists profiles_record_account_delete on public.profiles;
create trigger profiles_record_account_delete
  before delete on public.profiles
  for each row
  execute function public.record_account_delete();

-- 既に有料が終わっている人は期間終了日を退会日として埋める
insert into public.member_events
  (user_id, kind, is_admin, is_complimentary, created_at)
select p.id, 'paid_cancel',
       coalesce(p.is_admin, false),
       coalesce(p.is_complimentary, false),
       p.current_period_end
  from public.profiles p
 where p.plan = 'free'
   and p.paid_started_at is not null
   and coalesce(p.subscription_status, '') in
       ('canceled', 'unpaid', 'incomplete_expired')
   and p.current_period_end is not null
   and not exists (
     select 1 from public.member_events e
      where e.user_id = p.id and e.kind = 'paid_cancel');

-- ---------------------------------------------------------------- 集計RPC（退会数入り）
-- p_days=7/30 は直近その日数、p_days=0（または null）は全期間。
-- 引数なしで呼ぶと直近7日。
create or replace function public.admin_signup_stats(p_days integer default 7)
returns jsonb
language plpgsql
security definer
set search_path = public
as $$
declare
  v_is_admin boolean;
  v_today date := (now() at time zone 'Asia/Tokyo')::date;
  v_start date;
  v_result jsonb;
begin
  select coalesce(p.is_admin, false) into v_is_admin
    from public.profiles p
   where p.id = auth.uid();

  if auth.uid() is null or not coalesce(v_is_admin, false) then
    raise exception 'not admin' using errcode = '42501';
  end if;

  if p_days is null or p_days <= 0 then
    select least(
             coalesce(min((p.created_at at time zone 'Asia/Tokyo')::date),
                      v_today),
             coalesce(min((p.paid_started_at at time zone 'Asia/Tokyo')::date),
                      v_today))
      into v_start
      from public.profiles p
     where not coalesce(p.is_admin, false)
       and not coalesce(p.is_complimentary, false);
    select least(coalesce(v_start, v_today),
                 coalesce(min((e.created_at at time zone 'Asia/Tokyo')::date),
                          v_today))
      into v_start
      from public.member_events e
     where not e.is_admin and not e.is_complimentary;
    v_start := coalesce(v_start, v_today);
  else
    v_start := v_today - (least(p_days, 3660) - 1);
  end if;

  with days as (
    select gs::date as date
      from generate_series(v_start, v_today, interval '1 day') gs
  ),
  counted as (
    select d.date,
           (select count(*) from public.profiles p
             where (p.created_at at time zone 'Asia/Tokyo')::date = d.date
               and not coalesce(p.is_admin, false)
               and not coalesce(p.is_complimentary, false)
               and (p.paid_started_at is null
                    or (p.paid_started_at at time zone 'Asia/Tokyo')::date
                         > d.date)) as free,
           (select count(*) from public.profiles p
             where (p.paid_started_at at time zone 'Asia/Tokyo')::date = d.date
               and not coalesce(p.is_admin, false)
               and not coalesce(p.is_complimentary, false)) as paid,
           (select count(*) from public.member_events e
             where e.kind = 'free_cancel'
               and (e.created_at at time zone 'Asia/Tokyo')::date = d.date
               and not e.is_admin and not e.is_complimentary) as free_cancel,
           (select count(*) from public.member_events e
             where e.kind = 'paid_cancel'
               and (e.created_at at time zone 'Asia/Tokyo')::date = d.date
               and not e.is_admin and not e.is_complimentary) as paid_cancel
      from days d
  )
  select jsonb_build_object(
    'today', jsonb_build_object(
      'date', v_today,
      'free', coalesce((select free from counted where date = v_today), 0),
      'paid', coalesce((select paid from counted where date = v_today), 0),
      'free_cancel',
        coalesce((select free_cancel from counted where date = v_today), 0),
      'paid_cancel',
        coalesce((select paid_cancel from counted where date = v_today), 0)
    ),
    'days', coalesce((
      select jsonb_agg(row_to_json(c) order by c.date) from counted c
    ), '[]'::jsonb),
    'last_7_days', coalesce((
      select jsonb_agg(row_to_json(c) order by c.date)
        from counted c
       where c.date > v_today - 7
    ), '[]'::jsonb)
  ) into v_result;

  return v_result;
end;
$$;

revoke execute on function public.admin_signup_stats(integer) from public;
revoke execute on function public.admin_signup_stats(integer) from anon;
grant execute on function public.admin_signup_stats(integer) to authenticated;

-- ---------------------------------------------------------------- 時刻表示（2026-12-29追加）
-- 管理ページ「会員の増減（日別）」で日を押した時に、その日の
-- 登録・退会を時刻順一覧で出す用。単体で貼って実行する場合は
-- 時刻表示-20261229.sql と同じ内容（admin_signup_stats に
-- events: 時刻と種類だけ、を追加）。何度実行しても大丈夫（冪等）。
create or replace function public.admin_signup_stats(p_days integer default 7)
returns jsonb
language plpgsql
security definer
set search_path = public
as $$
declare
  v_is_admin boolean;
  v_today date := (now() at time zone 'Asia/Tokyo')::date;
  v_start date;
  v_result jsonb;
begin
  select coalesce(p.is_admin, false) into v_is_admin
    from public.profiles p
   where p.id = auth.uid();

  if auth.uid() is null or not coalesce(v_is_admin, false) then
    raise exception 'not admin' using errcode = '42501';
  end if;

  if p_days is null or p_days <= 0 then
    select least(
             coalesce(min((p.created_at at time zone 'Asia/Tokyo')::date),
                      v_today),
             coalesce(min((p.paid_started_at at time zone 'Asia/Tokyo')::date),
                      v_today))
      into v_start
      from public.profiles p
     where not coalesce(p.is_admin, false)
       and not coalesce(p.is_complimentary, false);
    select least(coalesce(v_start, v_today),
                 coalesce(min((e.created_at at time zone 'Asia/Tokyo')::date),
                          v_today))
      into v_start
      from public.member_events e
     where not e.is_admin and not e.is_complimentary;
    v_start := coalesce(v_start, v_today);
  else
    v_start := v_today - (least(p_days, 3660) - 1);
  end if;

  with days as (
    select gs::date as date
      from generate_series(v_start, v_today, interval '1 day') gs
  ),
  counted as (
    select d.date,
           (select count(*) from public.profiles p
             where (p.created_at at time zone 'Asia/Tokyo')::date = d.date
               and not coalesce(p.is_admin, false)
               and not coalesce(p.is_complimentary, false)
               and (p.paid_started_at is null
                    or (p.paid_started_at at time zone 'Asia/Tokyo')::date
                         > d.date)) as free,
           (select count(*) from public.profiles p
             where (p.paid_started_at at time zone 'Asia/Tokyo')::date = d.date
               and not coalesce(p.is_admin, false)
               and not coalesce(p.is_complimentary, false)) as paid,
           (select count(*) from public.member_events e
             where e.kind = 'free_cancel'
               and (e.created_at at time zone 'Asia/Tokyo')::date = d.date
               and not e.is_admin and not e.is_complimentary) as free_cancel,
           (select count(*) from public.member_events e
             where e.kind = 'paid_cancel'
               and (e.created_at at time zone 'Asia/Tokyo')::date = d.date
               and not e.is_admin and not e.is_complimentary) as paid_cancel,
           (select coalesce(jsonb_agg(
                      jsonb_build_object(
                        'time', to_char(ev.at at time zone 'Asia/Tokyo',
                                        'HH24:MI'),
                        'kind', ev.kind)
                      order by ev.at), '[]'::jsonb)
              from (
                select p.created_at as at, 'free'::text as kind
                  from public.profiles p
                 where (p.created_at at time zone 'Asia/Tokyo')::date = d.date
                   and not coalesce(p.is_admin, false)
                   and not coalesce(p.is_complimentary, false)
                   and (p.paid_started_at is null
                        or (p.paid_started_at at time zone 'Asia/Tokyo')::date
                             > d.date)
                union all
                select p.paid_started_at, 'paid'
                  from public.profiles p
                 where (p.paid_started_at at time zone 'Asia/Tokyo')::date
                         = d.date
                   and not coalesce(p.is_admin, false)
                   and not coalesce(p.is_complimentary, false)
                union all
                select e.created_at, e.kind
                  from public.member_events e
                 where (e.created_at at time zone 'Asia/Tokyo')::date = d.date
                   and not e.is_admin and not e.is_complimentary
              ) ev) as events
      from days d
  )
  select jsonb_build_object(
    'today', jsonb_build_object(
      'date', v_today,
      'free', coalesce((select free from counted where date = v_today), 0),
      'paid', coalesce((select paid from counted where date = v_today), 0),
      'free_cancel',
        coalesce((select free_cancel from counted where date = v_today), 0),
      'paid_cancel',
        coalesce((select paid_cancel from counted where date = v_today), 0)
    ),
    'days', coalesce((
      select jsonb_agg(row_to_json(c) order by c.date) from counted c
    ), '[]'::jsonb),
    'last_7_days', coalesce((
      select jsonb_agg(row_to_json(c) order by c.date)
        from counted c
       where c.date > v_today - 7
    ), '[]'::jsonb)
  ) into v_result;

  return v_result;
end;
$$;

revoke execute on function public.admin_signup_stats(integer) from public;
revoke execute on function public.admin_signup_stats(integer) from anon;
grant execute on function public.admin_signup_stats(integer) to authenticated;
