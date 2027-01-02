-- togyu.net 通知設定（種類ごとに選べる通知、2026-12-30）
-- Supabase ダッシュボードの SQL Editor にそのまま貼って Run するだけ。
-- メール入力不要。何回実行しても大丈夫な形（冪等）。
--
-- 種類: 結果速報／大会結果完成／プログラム公開／計量結果公開／
-- その他の記事公開／投票締切リマインド（既存）／投票受付開始
-- 既存購読者は投票締切リマインドだけオンのまま、新しい種類はオフから。

-- 種類ごとのオン／オフ列（端末ごと）
alter table public.push_subscriptions
  add column if not exists notify_result_each boolean not null default false,
  add column if not exists notify_result_done boolean not null default false,
  add column if not exists notify_program boolean not null default false,
  add column if not exists notify_weighin boolean not null default false,
  add column if not exists notify_article boolean not null default false,
  add column if not exists notify_deadline boolean not null default true,
  add column if not exists notify_vote_start boolean not null default false;

-- 送信済み記録（二重送信防止。Edge Function が service role で書く）
create table if not exists public.push_event_log (
  event_key text primary key,
  kind text not null,
  sent_at timestamptz not null default now()
);

alter table public.push_event_log enable row level security;
-- 一般ユーザー向けポリシーは作らない（service role だけが読み書きする）
grant select, insert, update, delete on public.push_event_log to service_role;

-- Edge Function が速報結果を読むため
grant select on public.live_results to service_role;

-- 結果入力されたらすぐ Edge Function を呼ぶ（結果速報・大会結果完成）
create extension if not exists pg_net;

create or replace function public.live_results_push_notify()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
begin
  if tg_op = 'UPDATE'
     and old.winner is not distinct from new.winner
     and old.time_text is not distinct from new.time_text then
    return new;
  end if;
  -- 今日の大会以外は通知しない（match_key の先頭8桁が大会日 YYYYMMDD）。
  -- スプシ入力では過去大会分もまとめて送られ、過去の行が初めて
  -- 入ることがあるため（2027-01-02に1/1の取り消し通知が飛んだ）。
  -- Edge Function 側でも同じ判定をしている（二重の歯止め）。
  if left(new.match_key, 8)
       <> to_char(now() at time zone 'Asia/Tokyo', 'YYYYMMDD') then
    return new;
  end if;
  perform net.http_post(
    url := 'https://odmponmmemzoupersgup.supabase.co/functions/v1/send-push-reminders',
    headers := '{"Content-Type": "application/json"}'::jsonb,
    body := jsonb_build_object('mode', 'result', 'match_key', new.match_key)
  );
  return new;
end;
$$;

drop trigger if exists live_results_push_notify on public.live_results;
create trigger live_results_push_notify
  after insert or update of winner, time_text on public.live_results
  for each row
  execute function public.live_results_push_notify();
