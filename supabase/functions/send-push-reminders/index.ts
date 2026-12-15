// togyu.net Web Push 送信（投票締切リマインド）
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
  try {
    const body = await req.json();
    if (body && body.mode === "test") mode = "test";
  } catch (_e) {
    // 本文なしは check として扱う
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

      const { data: subs } = await admin
        .from("push_subscriptions")
        .select("user_id, endpoint, p256dh, auth");
      if (!subs || subs.length === 0) {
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
  return json(req, { ok: true, results });
});
