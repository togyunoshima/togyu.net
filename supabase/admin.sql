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
-- 登録者数-20261225.sql と同じ内容。何度実行しても大丈夫（冪等）。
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

create or replace function public.admin_signup_stats()
returns jsonb
language plpgsql
security definer
set search_path = public
as $$
declare
  v_is_admin boolean;
  v_today date := (now() at time zone 'Asia/Tokyo')::date;
  v_result jsonb;
begin
  select coalesce(p.is_admin, false) into v_is_admin
    from public.profiles p
   where p.id = auth.uid();

  if auth.uid() is null or not coalesce(v_is_admin, false) then
    raise exception 'not admin' using errcode = '42501';
  end if;

  select jsonb_build_object(
    'today', jsonb_build_object(
      'date', v_today,
      'free', (select count(*) from public.profiles p
                where p.created_at >= (v_today::timestamp
                                       at time zone 'Asia/Tokyo')
                  and p.created_at < ((v_today + 1)::timestamp
                                      at time zone 'Asia/Tokyo')
                  and not coalesce(p.is_admin, false)
                  and not coalesce(p.is_complimentary, false)
                  and (p.paid_started_at is null
                       or p.paid_started_at >= ((v_today + 1)::timestamp
                                                at time zone 'Asia/Tokyo'))),
      'paid', (select count(*) from public.profiles p
                where p.paid_started_at >= (v_today::timestamp
                                            at time zone 'Asia/Tokyo')
                  and p.paid_started_at < ((v_today + 1)::timestamp
                                           at time zone 'Asia/Tokyo')
                  and not coalesce(p.is_admin, false)
                  and not coalesce(p.is_complimentary, false))
    ),
    'last_7_days', coalesce((
      select jsonb_agg(row_to_json(d) order by d.date)
        from (
          select gs::date as date,
                 (select count(*) from public.profiles p
                   where p.created_at >= (gs::timestamp
                                          at time zone 'Asia/Tokyo')
                     and p.created_at < ((gs + interval '1 day')::timestamp
                                         at time zone 'Asia/Tokyo')
                     and not coalesce(p.is_admin, false)
                     and not coalesce(p.is_complimentary, false)
                     and (p.paid_started_at is null
                          or p.paid_started_at >=
                               ((gs + interval '1 day')::timestamp
                                at time zone 'Asia/Tokyo'))) as free,
                 (select count(*) from public.profiles p
                   where p.paid_started_at >= (gs::timestamp
                                               at time zone 'Asia/Tokyo')
                     and p.paid_started_at < ((gs + interval '1 day')::timestamp
                                              at time zone 'Asia/Tokyo')
                     and not coalesce(p.is_admin, false)
                     and not coalesce(p.is_complimentary, false)) as paid
            from generate_series(v_today - 6, v_today, interval '1 day') gs
        ) d
    ), '[]'::jsonb)
  ) into v_result;

  return v_result;
end;
$$;

revoke execute on function public.admin_signup_stats() from public;
revoke execute on function public.admin_signup_stats() from anon;
grant execute on function public.admin_signup_stats() to authenticated;
