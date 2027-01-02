// togyu.net Web Push 送信（通知設定の種類ごと）
// 種類: 結果速報／大会結果完成／プログラム公開／計量結果公開／
// その他の記事公開／投票締切リマインド／投票受付開始（ゆぴ指定 2026-12-30）。
// チャンピオン交代時は、設定項目を増やさず結果速報オンの人へ
// 「新チャンピオン誕生！」も送る（ゆぴ指定 2027-01-01。対象は
// ミニ軽量級・軽量級・中量級・全島一の優勝旗争奪戦／決定戦だけ。
// 成人杯はチャンピオンの概念がないため対象外）。
// チャンピオンが防衛した時も「初防衛達成！」「○度目の防衛達成！」を
// 送る（ゆぴ指定 2027-01-01）。タイトル戦では通常の結果速報と
// 重なるため、防衛／新チャンピオン通知だけ送る（ゆぴ指定
// 2027-01-02。引き分け・取り消しではその通知が出ないので結果速報を送る）。
// 防衛回数は歴代王者データ
// （repo の data/rekidai/*.txt）の先頭の王座継続行数から数える。
// 結果系は live_results トリガーが mode:"result" で即時呼び、
// 記事系・投票受付開始は pg_cron の mode:"check"（5分ごと）で
// push-meta.json と送信記録（push_event_log）を照合して新規分だけ送る。
//
// 送信タイミング: 投票締切の1時間前と10分前（ゆぴ指定 2026-12-15）。
// pg_cron が5分ごとに mode:"check" で呼ぶ。関数側で「今が送信時刻を
// 過ぎていて、まだ送っていない」ものだけ送り、push_send_log で二重送信を防ぐ。
// 全試合に投票済みの人には送らない。
//
// mode:"test" は管理アカウント（profiles.is_admin）本人の端末だけに
// テスト通知を送る（マイページの「テスト通知を送る」ボタン用。
// ボタン自体も管理アカウントだけに表示される）。
//
// 必要な Secrets:
//   VAPID_PRIVATE_KEY（秘密鍵。公開鍵は下の定数とサイト側 assets/push.js）
// SUPABASE_URL / SUPABASE_ANON_KEY / SUPABASE_SERVICE_ROLE_KEY は自動提供される。
import { createClient } from "npm:@supabase/supabase-js@2";

const VAPID_PUBLIC_KEY =
  "BI0EbWhCbUjN5a6lDE_wx5x6Vsu1VnYYs_C2d82I5LmI3G1-pLwALu9BDMzHRRxMr8RX4S3N9uSAu6yPsLaD6D4";
const VAPID_SUBJECT = "mailto:info@togyu.net";
const SITE_URL = "https://togyu.net";

const ALLOWED_ORIGINS = new Set([
  "https://togyunoshima.github.io",
  "https://togyu.net",
  "https://www.togyu.net",
]);

function corsHeaders(req: Request): Record<string, string> {
  const origin = req.headers.get("Origin") ?? "";
  const isLocalhost = /^http:\/\/(localhost|127\.0\.0\.1)(:\d+)?$/.test(origin);
  const allowOrigin = ALLOWED_ORIGINS.has(origin) || isLocalhost
    ? origin
    : "https://togyu.net";
  return {
    "Access-Control-Allow-Origin": allowOrigin,
    "Access-Control-Allow-Headers":
      "authorization, x-client-info, apikey, content-type",
    "Access-Control-Allow-Methods": "POST, OPTIONS",
    "Vary": "Origin",
  };
}

function json(req: Request, body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { ...corsHeaders(req), "Content-Type": "application/json" },
  });
}

// ---------- base64url ----------
function b64urlToBytes(s: string): Uint8Array {
  const pad = "=".repeat((4 - (s.length % 4)) % 4);
  const b64 = (s + pad).replace(/-/g, "+").replace(/_/g, "/");
  const bin = atob(b64);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}
function bytesToB64url(bytes: Uint8Array): string {
  let bin = "";
  for (const b of bytes) bin += String.fromCharCode(b);
  return btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}
function concatBytes(...parts: Uint8Array[]): Uint8Array {
  const total = parts.reduce((n, p) => n + p.length, 0);
  const out = new Uint8Array(total);
  let off = 0;
  for (const p of parts) {
    out.set(p, off);
    off += p.length;
  }
  return out;
}

// ---------- VAPID ----------
function vapidPrivateKeyValue(): string {
  // Secrets への貼り付けで空白や引用符が混ざっても読めるようにする
  return (Deno.env.get("VAPID_PRIVATE_KEY") ?? "").trim()
    .replace(/^["']|["']$/g, "").trim();
}

async function vapidPrivateKey(): Promise<CryptoKey> {
  const priv = vapidPrivateKeyValue();
  if (!priv) throw new Error("VAPID_PRIVATE_KEY is not set");
  const pub = b64urlToBytes(VAPID_PUBLIC_KEY);
  const jwk = {
    kty: "EC",
    crv: "P-256",
    x: bytesToB64url(pub.slice(1, 33)),
    y: bytesToB64url(pub.slice(33, 65)),
    d: priv,
  };
  return await crypto.subtle.importKey(
    "jwk",
    jwk,
    { name: "ECDSA", namedCurve: "P-256" },
    false,
    ["sign"],
  );
}

async function vapidJwt(endpoint: string): Promise<string> {
  const aud = new URL(endpoint).origin;
  const header = bytesToB64url(
    new TextEncoder().encode(JSON.stringify({ typ: "JWT", alg: "ES256" })),
  );
  const payload = bytesToB64url(
    new TextEncoder().encode(JSON.stringify({
      aud,
      exp: Math.floor(Date.now() / 1000) + 12 * 60 * 60,
      sub: VAPID_SUBJECT,
    })),
  );
  const key = await vapidPrivateKey();
  const sig = new Uint8Array(
    await crypto.subtle.sign(
      { name: "ECDSA", hash: "SHA-256" },
      key,
      new TextEncoder().encode(`${header}.${payload}`),
    ),
  );
  return `${header}.${payload}.${bytesToB64url(sig)}`;
}

// ---------- ペイロード暗号化（RFC 8291 aes128gcm） ----------
async function hkdf(
  salt: Uint8Array,
  ikm: Uint8Array,
  info: Uint8Array,
  length: number,
): Promise<Uint8Array> {
  const key = await crypto.subtle.importKey("raw", ikm, "HKDF", false, [
    "deriveBits",
  ]);
  const bits = await crypto.subtle.deriveBits(
    { name: "HKDF", hash: "SHA-256", salt, info },
    key,
    length * 8,
  );
  return new Uint8Array(bits);
}

async function encryptPayload(
  subscription: { p256dh: string; auth: string },
  payload: string,
): Promise<Uint8Array> {
  const clientPub = b64urlToBytes(subscription.p256dh);
  const authSecret = b64urlToBytes(subscription.auth);
  const serverKeys = await crypto.subtle.generateKey(
    { name: "ECDH", namedCurve: "P-256" },
    true,
    ["deriveBits"],
  );
  const serverPub = new Uint8Array(
    await crypto.subtle.exportKey("raw", serverKeys.publicKey),
  );
  const clientKey = await crypto.subtle.importKey(
    "raw",
    clientPub,
    { name: "ECDH", namedCurve: "P-256" },
    false,
    [],
  );
  const shared = new Uint8Array(
    await crypto.subtle.deriveBits(
      { name: "ECDH", public: clientKey },
      serverKeys.privateKey,
      256,
    ),
  );
  const keyInfo = concatBytes(
    new TextEncoder().encode("WebPush: info\0"),
    clientPub,
    serverPub,
  );
  const ikm = await hkdf(authSecret, shared, keyInfo, 32);
  const salt = crypto.getRandomValues(new Uint8Array(16));
  const cek = await hkdf(
    salt,
    ikm,
    new TextEncoder().encode("Content-Encoding: aes128gcm\0"),
    16,
  );
  const nonce = await hkdf(
    salt,
    ikm,
    new TextEncoder().encode("Content-Encoding: nonce\0"),
    12,
  );
  const aesKey = await crypto.subtle.importKey("raw", cek, "AES-GCM", false, [
    "encrypt",
  ]);
  const plaintext = concatBytes(
    new TextEncoder().encode(payload),
    new Uint8Array([2]),
  );
  const ciphertext = new Uint8Array(
    await crypto.subtle.encrypt(
      { name: "AES-GCM", iv: nonce },
      aesKey,
      plaintext,
    ),
  );
  const rs = new Uint8Array(4);
  new DataView(rs.buffer).setUint32(0, 4096);
  return concatBytes(salt, rs, new Uint8Array([serverPub.length]), serverPub, ciphertext);
}

async function sendPush(
  subscription: { endpoint: string; p256dh: string; auth: string },
  payload: Record<string, string>,
): Promise<number> {
  const body = await encryptPayload(subscription, JSON.stringify(payload));
  const jwt = await vapidJwt(subscription.endpoint);
  const res = await fetch(subscription.endpoint, {
    method: "POST",
    headers: {
      "Authorization": `vapid t=${jwt}, k=${VAPID_PUBLIC_KEY}`,
      "Content-Encoding": "aes128gcm",
      "Content-Type": "application/octet-stream",
      "TTL": "3600",
      "Urgency": "high",
    },
    body,
  });
  return res.status;
}

// ---------- リマインド判定 ----------
function jstLabel(deadline: Date): string {
  const jst = new Date(deadline.getTime() + 9 * 60 * 60 * 1000);
  return `${jst.getUTCMonth() + 1}月${jst.getUTCDate()}日`;
}
function jstTime(deadline: Date): string {
  const jst = new Date(deadline.getTime() + 9 * 60 * 60 * 1000);
  const h = jst.getUTCHours();
  const m = String(jst.getUTCMinutes()).padStart(2, "0");
  return `${h}:${m}`;
}


// ---------- 種類ごとの送信 ----------
type Sub = {
  user_id?: string;
  endpoint: string;
  p256dh: string;
  auth: string;
};

// deno-lint-ignore no-explicit-any
async function subsForKind(admin: any, kind: string): Promise<Sub[]> {
  const col = `notify_${kind}`;
  const { data, error } = await admin
    .from("push_subscriptions")
    .select(`user_id, endpoint, p256dh, auth, ${col}`)
    .eq(col, true);
  if (error) {
    // 種類列がまだ無い間（SQL実行前）は締切リマインドだけ従来通り送る
    if (kind !== "deadline") return [];
    const fallback = await admin
      .from("push_subscriptions")
      .select("user_id, endpoint, p256dh, auth");
    return fallback.data ?? [];
  }
  return data ?? [];
}

// deno-lint-ignore no-explicit-any
async function sendToSubs(
  // deno-lint-ignore no-explicit-any
  admin: any,
  subs: Sub[],
  payload: Record<string, string>,
): Promise<number> {
  let sent = 0;
  for (const sub of subs) {
    try {
      const status = await sendPush(sub, payload);
      if (status >= 200 && status < 300) sent++;
      if (status === 404 || status === 410) {
        await admin.from("push_subscriptions").delete()
          .eq("endpoint", sub.endpoint);
      }
    } catch (_e) {
      // 1端末の失敗で全体を止めない
    }
  }
  return sent;
}

// 送信記録を先に入れて二重送信を防ぐ。入らなければ送信済み（false）。
// deno-lint-ignore no-explicit-any
async function claimEvent(
  // deno-lint-ignore no-explicit-any
  admin: any,
  eventKey: string,
  kind: string,
): Promise<boolean> {
  const { error } = await admin
    .from("push_event_log")
    .insert({ event_key: eventKey, kind });
  return !error;
}

type PushMeta = {
  matches: {
    match_key: string;
    date: string;
    date_label: string;
    banzuke: string;
    east: string;
    west: string;
    result_url: string;
    cancelled?: boolean;
  }[];
  tournaments: {
    date: string;
    deadline: string;
    title: string;
    match_count: number;
  }[];
  articles: { kind: string; title: string; url: string; published: string }[];
};

async function fetchPushMeta(): Promise<PushMeta | null> {
  try {
    const res = await fetch(`${SITE_URL}/assets/push-meta.json`, {
      headers: { "Cache-Control": "no-cache" },
    });
    if (!res.ok) return null;
    return await res.json() as PushMeta;
  } catch (_e) {
    return null;
  }
}

function timeLabel(timeText: string): string {
  const m = timeText.match(/^(\d+):(\d{2})$/);
  if (m) return `${Number(m[1])}分${m[2]}秒`;
  return timeText;
}

// 歴代王者テキスト（階級ごと）。先頭行が現チャンピオンの直近の王座戦で、
// 交代（王座獲得）の行には代数が付き、防衛の行は代数なしで同じ名前が続く。
const REKIDAI_FILES: Record<string, string> = {
  "ミニ軽量級": "minirekidai.txt",
  "軽量級": "keiryokyurekidai.txt",
  "中量級": "tyuryokyurekidai.txt",
  "全島一": "zentoitirekidai.txt",
};

function eraDateLabel(dateStr: string): string {
  const [y, mo, d] = dateStr.split("-").map(Number);
  if (y >= 2019) return `令和${y - 2018}年${mo}月${d}日`;
  if (y >= 1989) return `平成${y - 1988}年${mo}月${d}日`;
  return `昭和${y - 1925}年${mo}月${d}日`;
}

// 今回の防衛が何度目かを歴代王者データから数える。
// 王座獲得行（代数付き、または名前が変わる行）から先頭までの行数が
// 「獲得＋これまでの防衛」なので、今回の防衛回数はその行数になる。
// 通知確認が自動更新の後で、今回の防衛行が既に先頭に入っている場合は
// その行を除いて数える。読めなければ null（回数なしの文言にする）。
async function defenseCount(
  titleClass: string,
  matchDate: string,
): Promise<number | null> {
  const file = REKIDAI_FILES[titleClass];
  if (!file) return null;
  try {
    const res = await fetch(
      `https://raw.githubusercontent.com/togyunoshima/togyu.net/main/data/rekidai/${file}`,
      { headers: { "Cache-Control": "no-cache" } },
    );
    if (!res.ok) return null;
    return countDefenses((await res.text()).split("\n"), matchDate);
  } catch (_e) {
    return null;
  }
}

function countDefenses(lines: string[], matchDate: string): number | null {
  const data = lines.filter((ln) =>
    ln.includes("|") && !ln.startsWith("#") && !ln.startsWith(">") &&
    !ln.startsWith("!")
  );
  if (data.length === 0) return null;
  const era = eraDateLabel(matchDate);
  const rows = data.map((ln) => ln.split("|").map((c) => c.trim()));
  // 今回の試合の行が既に記録済みなら先頭から除く
  const start = rows[0][4] === era ? 1 : 0;
  if (start >= rows.length) return null;
  const champ = rows[start][1];
  let reignLines = 0;
  for (let i = start; i < rows.length; i++) {
    if (rows[i][1] !== champ) break;
    reignLines++;
    if (/^\d+$/.test(rows[i][0])) break; // 王座獲得行までで止める
  }
  // reignLines = 獲得1行＋これまでの防衛回数。今回で防衛回数は reignLines 回目
  return reignLines;
}

// 結果速報（1試合ごと）＋大会結果完成。
// トリガー経由は対象試合だけ、check経由は直近30分の入力分を拾う。
// deno-lint-ignore no-explicit-any
async function handleResults(
  // deno-lint-ignore no-explicit-any
  admin: any,
  meta: PushMeta,
  onlyMatchKey: string | null,
): Promise<Record<string, unknown>[]> {
  const results: Record<string, unknown>[] = [];
  let query = admin.from("live_results")
    .select("match_key, winner, time_text, updated_at");
  if (onlyMatchKey) {
    query = query.eq("match_key", onlyMatchKey);
  } else {
    query = query.gt(
      "updated_at",
      new Date(Date.now() - 30 * 60 * 1000).toISOString(),
    );
  }
  const { data: rows, error } = await query;
  if (error || !rows || rows.length === 0) return results;
  const byKey = new Map(meta.matches.map((m) => [m.match_key, m]));
  const touchedDates = new Set<string>();
  // 結果速報は今日の大会だけ対象にする。check経由（取りこぼし確認）
  // だけでなく、トリガー経由（onlyMatchKey指定）でも同じ判定をする。
  // スプシ入力では入力済みの全試合がまとめて送られるため、過去大会の
  // 行が初めて live_results に入ることがある（2027-01-02、取り消し行を
  // 入れる形に直した直後の入力で、1/1の取り消し行が新規挿入され、
  // トリガー経由で昨日の取り消し通知が飛んだ）。過去分は送信記録だけ
  // 付けて送らない。未来の大会分もまだ送らない（記録も付けない）。
  const jstNow = new Date(Date.now() + 9 * 60 * 60 * 1000);
  const todayJst = jstNow.toISOString().slice(0, 10);
  for (const row of rows) {
    const m = byKey.get(row.match_key);
    if (!m) continue;
    if (m.date !== todayJst) {
      if (m.date < todayJst) {
        await claimEvent(
          admin,
          `result_each:${row.match_key}:${row.winner}:${row.time_text}`,
          "result_each",
        );
        await claimEvent(
          admin,
          `champion:${row.match_key}:${row.winner}:${row.time_text}`,
          "champion",
        );
        await claimEvent(
          admin,
          `champion_defense:${row.match_key}:${row.winner}:${row.time_text}`,
          "champion",
        );
      }
      continue;
    }
    touchedDates.add(m.date);
    const eventKey =
      `result_each:${row.match_key}:${row.winner}:${row.time_text}`;
    // 結果速報が送信済みでも、新チャンピオン通知は別記録で判定する
    // （この通知を入れる前に結果速報だけ送られていた場合の取りこぼし防止）
    const resultClaimed = await claimEvent(admin, eventKey, "result_each");
    const subs = await subsForKind(admin, "result_each");
    if (subs.length === 0) continue;
    const cancelled = m.cancelled ||
      String(row.time_text || "").trim() === "取り消し";
    // タイトル戦の判定を先にする。防衛／新チャンピオン通知が出る
    // 試合では通常の結果速報を送らず、その1通だけにする
    // （ゆぴ指定 2027-01-02）。引き分け・取り消しでは防衛／
    // 新チャンピオン通知が出ないので、結果速報を送る。
    const titleClass = ["ミニ軽量級", "軽量級", "中量級", "全島一"]
      .find((c) => m.banzuke.includes(c));
    const isTitleMatch = !!titleClass &&
      !m.banzuke.includes("成人杯") &&
      (m.banzuke.includes("争奪戦") || m.banzuke.includes("決定戦"));
    const championChanged = isTitleMatch && !cancelled &&
      (m.banzuke.includes("決定戦")
        ? (row.winner === "east" || row.winner === "west")
        : row.winner === "west");
    const championDefended = isTitleMatch && !cancelled &&
      !m.banzuke.includes("決定戦") && row.winner === "east";
    if (resultClaimed && !championChanged && !championDefended) {
      const body = cancelled
        ? `${m.banzuke} ${m.east} vs ${m.west} は取り消しになりました`
        : row.winner === "draw"
        ? `${m.banzuke} ${m.east} vs ${m.west} は引き分け（${timeLabel(row.time_text)}）`
        : `${m.banzuke} ${row.winner === "east" ? m.east : m.west} の勝ち（${timeLabel(row.time_text)}）`;
      const sent = await sendToSubs(admin, subs, {
        title: "結果速報",
        body,
        url: m.result_url,
        tag: `togyu-${row.match_key}`,
      });
      results.push({ kind: "result_each", match_key: row.match_key, sent });
    }
    // 新チャンピオン誕生: 4階級の優勝旗争奪戦でチャレンジャー（西）が
    // 勝った時と、決定戦で勝者が決まった時だけ。成人杯は対象外。
    // 東＝チャンピオン、西＝チャレンジャー（現行ルール）。
    if (championChanged) {
      const champName = row.winner === "east" ? m.east : m.west;
      const champKey =
        `champion:${row.match_key}:${row.winner}:${row.time_text}`;
      if (await claimEvent(admin, champKey, "champion")) {
        const champSent = await sendToSubs(admin, subs, {
          title: "新チャンピオン誕生！",
          body: `${titleClass}新チャンピオン ${champName}（${
            timeLabel(row.time_text)
          }）`,
          url: m.result_url,
          tag: `togyu-champion-${row.match_key}`,
        });
        results.push({
          kind: "champion",
          match_key: row.match_key,
          sent: champSent,
        });
      }
    }
    // チャンピオン防衛: 優勝旗争奪戦で東（チャンピオン）が勝った時。
    // 決定戦は新チャンピオン通知のまま。引き分け・取り消しでは送らない。
    if (championDefended && titleClass) {
      const defenseKey =
        `champion_defense:${row.match_key}:${row.winner}:${row.time_text}`;
      if (await claimEvent(admin, defenseKey, "champion")) {
        const count = await defenseCount(titleClass, m.date);
        const label = count === null
          ? "防衛達成"
          : count === 1
          ? "初防衛達成"
          : `${count}度目の防衛達成`;
        const defenseSent = await sendToSubs(admin, subs, {
          title: `${label}！`,
          body: `${titleClass}チャンピオン ${m.east}、${label}（${
            timeLabel(row.time_text)
          }）`,
          url: m.result_url,
          tag: `togyu-champion-defense-${row.match_key}`,
        });
        results.push({
          kind: "champion_defense",
          match_key: row.match_key,
          sent: defenseSent,
        });
      }
    }
  }
  // 大会結果完成: その大会の全試合が live_results にそろったら1回だけ
  for (const date of touchedDates) {
    const dayMatches = meta.matches.filter((m) => m.date === date);
    if (dayMatches.length === 0) continue;
    const { data: dayRows } = await admin.from("live_results")
      .select("match_key")
      .in("match_key", dayMatches.map((m) => m.match_key));
    const cancelledCount = dayMatches.filter((m) => m.cancelled).length;
    if (!dayRows ||
        dayRows.length + cancelledCount < dayMatches.length) continue;
    if (!(await claimEvent(admin, `result_done:${date}`, "result_done"))) {
      continue;
    }
    const subs = await subsForKind(admin, "result_done");
    if (subs.length === 0) continue;
    const label = dayMatches[0].date_label;
    const sent = await sendToSubs(admin, subs, {
      title: "大会結果完成",
      body: `${label}大会、全試合の結果が出ました`,
      url: dayMatches[0].result_url,
      tag: `togyu-result-done-${date}`,
    });
    results.push({ kind: "result_done", date, sent });
  }
  return results;
}

// 記事公開（プログラム／計量結果／その他）と投票受付開始。
// 初回は既存分を送信済みとして記録するだけで送らない（過去分の一斉送信防止）。
// deno-lint-ignore no-explicit-any
async function handleArticlesAndVoteStart(
  // deno-lint-ignore no-explicit-any
  admin: any,
  meta: PushMeta,
): Promise<Record<string, unknown>[]> {
  const results: Record<string, unknown>[] = [];
  const { data: seedRows, error: seedError } = await admin
    .from("push_event_log")
    .select("event_key")
    .eq("event_key", "__seed_articles__");
  if (seedError) return results; // SQL実行前は何もしない
  const seeded = (seedRows ?? []).length > 0;
  const now = new Date();
  const upcoming = meta.tournaments.filter((t) =>
    t.deadline && new Date(t.deadline) > now
  );
  if (!seeded) {
    await claimEvent(admin, "__seed_articles__", "seed");
    for (const a of meta.articles) {
      await claimEvent(admin, `article:${a.kind}:${a.url}`, a.kind);
    }
    for (const t of upcoming) {
      await claimEvent(admin, `vote_start:${t.date}`, "vote_start");
    }
    return results;
  }
  for (const a of meta.articles) {
    if (!(await claimEvent(admin, `article:${a.kind}:${a.url}`, a.kind))) {
      continue;
    }
    const subs = await subsForKind(admin, a.kind);
    if (subs.length === 0) continue;
    const titles: Record<string, string> = {
      program: "プログラム公開",
      weighin: "計量結果公開",
      article: "新しい記事",
    };
    const sent = await sendToSubs(admin, subs, {
      title: titles[a.kind] ?? "新しい記事",
      body: `${a.title}が公開されました`,
      url: a.url,
      tag: `togyu-article-${a.url}`,
    });
    results.push({ kind: a.kind, url: a.url, sent });
  }
  for (const t of upcoming) {
    if (!(await claimEvent(admin, `vote_start:${t.date}`, "vote_start"))) {
      continue;
    }
    const subs = await subsForKind(admin, "vote_start");
    if (subs.length === 0) continue;
    const [, mo, d] = t.date.split("-").map(Number);
    const sent = await sendToSubs(admin, subs, {
      title: "投票受付開始",
      body: `${mo}月${d}日大会の勝敗予想が始まりました`,
      url: "/vote.html",
      tag: `togyu-vote-start-${t.date}`,
    });
    results.push({ kind: "vote_start", date: t.date, sent });
  }
  return results;
}

Deno.serve(async (req: Request) => {
  if (req.method === "OPTIONS") {
    return new Response("ok", { headers: corsHeaders(req) });
  }
  if (req.method !== "POST") {
    return json(req, { error: "method_not_allowed" }, 405);
  }
  const supabaseUrl = Deno.env.get("SUPABASE_URL");
  const anonKey = Deno.env.get("SUPABASE_ANON_KEY");
  const serviceRoleKey = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY");
  if (!supabaseUrl || !anonKey || !serviceRoleKey) {
    return json(req, { error: "server_not_configured" }, 500);
  }
  if (!vapidPrivateKeyValue()) {
    return json(req, { error: "vapid_not_configured" }, 500);
  }
  const admin = createClient(supabaseUrl, serviceRoleKey, {
    auth: { persistSession: false },
  });

  let mode = "check";
  let resultMatchKey: string | null = null;
  try {
    const body = await req.json();
    if (body && body.mode === "test") mode = "test";
    if (body && body.mode === "result") {
      mode = "result";
      resultMatchKey = typeof body.match_key === "string"
        ? body.match_key
        : null;
    }
  } catch (_e) {
    // 本文なしは check として扱う
  }

  // 結果入力トリガー経由: 結果速報＋大会結果完成をすぐ送る
  if (mode === "result") {
    const meta = await fetchPushMeta();
    if (!meta) return json(req, { ok: true, results: [] });
    const results = await handleResults(admin, meta, resultMatchKey);
    return json(req, { ok: true, results });
  }

  // テスト送信: ログイン中の本人の端末だけ
  if (mode === "test") {
    const authHeader = req.headers.get("Authorization") ?? "";
    const userClient = createClient(supabaseUrl, anonKey, {
      global: { headers: { Authorization: authHeader } },
      auth: { persistSession: false },
    });
    const { data: userData, error: userError } = await userClient.auth
      .getUser();
    if (userError || !userData.user) {
      return json(req, { error: "login_required" }, 401);
    }
    // テスト送信は管理アカウントのみ
    const { data: profile } = await admin
      .from("profiles")
      .select("is_admin")
      .eq("id", userData.user.id)
      .single();
    if (!profile || !profile.is_admin) {
      return json(req, { error: "admin_only" }, 403);
    }
    const { data: subs, error: subsError } = await admin
      .from("push_subscriptions")
      .select("endpoint, p256dh, auth")
      .eq("user_id", userData.user.id);
    if (subsError) {
      return json(req, {
        error: "subscriptions_failed",
        detail: subsError.message,
      }, 500);
    }
    if (!subs || subs.length === 0) {
      return json(req, { error: "no_subscription" }, 400);
    }
    let sent = 0;
    const statuses: number[] = [];
    let lastError = "";
    for (const sub of subs) {
      try {
        const status = await sendPush(sub, {
          title: "テスト通知",
          body: "投票締切の1時間前と10分前に、こんな感じで届きます。",
          url: "/vote.html",
          tag: "togyu-test",
        });
        statuses.push(status);
        if (status >= 200 && status < 300) sent++;
        if (status === 404 || status === 410) {
          await admin.from("push_subscriptions").delete()
            .eq("endpoint", sub.endpoint);
        }
      } catch (e) {
        lastError = e instanceof Error ? `${e.name}: ${e.message}` : String(e);
      }
    }
    if (sent === 0) {
      return json(req, {
        error: "push_send_failed",
        statuses,
        detail: lastError,
      }, 502);
    }
    return json(req, { ok: true, sent, statuses });
  }

  // 通常チェック: 締切1時間前／10分前を過ぎた未送信分だけ送る
  const now = new Date();
  const { data: deadlines, error: dlError } = await admin
    .from("vote_deadlines")
    .select("match_key, deadline")
    .gt("deadline", now.toISOString())
    .order("deadline", { ascending: true });
  if (dlError) {
    return json(req, { error: "deadlines_failed", detail: dlError.message }, 500);
  }

  // 同じ締切（同じ大会）の試合をまとめる
  const byDeadline = new Map<string, string[]>();
  for (const row of deadlines ?? []) {
    const key = new Date(row.deadline).toISOString();
    if (!byDeadline.has(key)) byDeadline.set(key, []);
    byDeadline.get(key)!.push(row.match_key);
  }

  const results: Record<string, unknown>[] = [];
  for (const [deadlineIso, matchKeys] of byDeadline) {
    const deadline = new Date(deadlineIso);
    const kinds: { kind: string; at: Date; body: string }[] = [
      {
        kind: "before_60m",
        at: new Date(deadline.getTime() - 60 * 60 * 1000),
        body: `${jstLabel(deadline)}大会の投票締切まであと1時間（${
          jstTime(deadline)
        }締切）。まだの人はお早めに！`,
      },
      {
        kind: "before_10m",
        at: new Date(deadline.getTime() - 10 * 60 * 1000),
        body: `${jstLabel(deadline)}大会の投票締切まであと10分（${
          jstTime(deadline)
        }締切）。最後のチャンス！`,
      },
    ];
    for (const { kind, at, body } of kinds) {
      if (now < at) continue;
      // 先に送信記録を入れて、二重送信を防ぐ（入らなければ送信済み）
      const { error: logError } = await admin
        .from("push_send_log")
        .insert({ deadline: deadlineIso, kind });
      if (logError) continue;

      const subs = await subsForKind(admin, "deadline");
      if (subs.length === 0) {
        results.push({ deadline: deadlineIso, kind, sent: 0 });
        continue;
      }
      // 全試合に投票済みの人は除外する
      const { data: votes } = await admin
        .from("votes")
        .select("user_id, match_key")
        .in("match_key", matchKeys);
      const votedCount = new Map<string, number>();
      for (const v of votes ?? []) {
        votedCount.set(v.user_id, (votedCount.get(v.user_id) ?? 0) + 1);
      }
      let sent = 0;
      let skipped = 0;
      for (const sub of subs) {
        if ((votedCount.get(sub.user_id) ?? 0) >= matchKeys.length) {
          skipped++;
          continue;
        }
        try {
          const status = await sendPush(sub, {
            title: "投票締切リマインド",
            body,
            url: "/vote.html",
            tag: `togyu-${deadlineIso}-${kind}`,
          });
          if (status >= 200 && status < 300) sent++;
          if (status === 404 || status === 410) {
            await admin.from("push_subscriptions").delete()
              .eq("endpoint", sub.endpoint);
          }
        } catch (_e) {
          // 1端末の失敗で全体を止めない
        }
      }
      results.push({ deadline: deadlineIso, kind, sent, skipped });
    }
  }
  // 記事公開・投票受付開始・結果の取りこぼし確認（5分ごと）
  const meta = await fetchPushMeta();
  if (meta) {
    results.push(...await handleArticlesAndVoteStart(admin, meta));
    results.push(...await handleResults(admin, meta, null));
  }
  return json(req, { ok: true, results });
});
