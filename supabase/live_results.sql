-- togyu.net 速報高速化（2026-12-30）
-- スプシ入力を Supabase へ直接書いて、結果ページがすぐ読めるようにする。
-- Supabase の SQL Editor にそのまま貼って Run するだけ（メール入力不要）。
-- 何回実行しても大丈夫な形（冪等）。

create table if not exists public.live_results (
  match_key text primary key,
  winner text not null check (winner in ('east', 'west', 'draw')),
  time_text text not null,
  updated_at timestamptz not null default now()
);

alter table public.live_results enable row level security;

grant select on public.live_results to anon, authenticated;

drop policy if exists "live_results public read" on public.live_results;
create policy "live_results public read"
  on public.live_results for select
  to anon, authenticated
  using (true);

-- 書き込み用RPC。合言葉（シート側コードにだけ入っている）の
-- ハッシュが一致した時だけ書ける。合言葉そのものはDBに保存しない。
create or replace function public.live_results_upsert(
  p_secret text,
  p_rows jsonb
) returns integer
language plpgsql
security definer
set search_path = public
as $$
declare
  r jsonb;
  n integer := 0;
begin
  if encode(sha256(convert_to(coalesce(p_secret, ''), 'UTF8')), 'hex')
       <> '3a96a032cda5ce35c41121bf9e6b451ac896b6f115c095bf8d08a7536223610f' then
    raise exception 'unauthorized';
  end if;
  for r in select * from jsonb_array_elements(coalesce(p_rows, '[]'::jsonb))
  loop
    if coalesce(r->>'winner', '') in ('east', 'west', 'draw')
       and coalesce(r->>'time_text', '') <> '' then
      insert into public.live_results (match_key, winner, time_text, updated_at)
      values (r->>'match_key', r->>'winner', r->>'time_text', now())
      on conflict (match_key) do update
        set winner = excluded.winner,
            time_text = excluded.time_text,
            updated_at = now()
        -- 変わっていない行は更新しない（過去大会の updated_at が
        -- 毎回新しくなって結果速報の誤送信につながるため）
        where live_results.winner is distinct from excluded.winner
           or live_results.time_text is distinct from excluded.time_text;
      n := n + 1;
    else
      -- 勝敗かタイムが空に戻された試合は速報表示からも消す
      delete from public.live_results where match_key = r->>'match_key';
    end if;
  end loop;
  return n;
end;
$$;

revoke all on function public.live_results_upsert(text, jsonb) from public;
grant execute on function public.live_results_upsert(text, jsonb)
  to anon, authenticated;
