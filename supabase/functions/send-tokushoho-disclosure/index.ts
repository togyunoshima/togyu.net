// togyu.net 特定商取引法に基づく表記の開示請求メール送信 Edge Function。
//
// - 特商法ページのフォームからメールアドレスを受け取り、表示事項
//   （販売業者名・所在地・電話番号）を記載したメールを自動送信する
// - 開示内容はコードやサイトには一切書かず、Supabase Secrets から読む
// - 未ログインでも請求できるよう JWT 検証は切る（config.toml 参照）。
//   悪用対策として honeypot とレート制限（同一メール1日3回まで、
//   同一IP 1日10回まで）を入れる
//
// 必要な Secrets:
//   TOKUSHOHO_NAME     販売業者名（実名）
//   TOKUSHOHO_ADDRESS  所在地
//   TOKUSHOHO_PHONE    電話番号
//   RESEND_API_KEY     Resend の API キー
//   DISCLOSURE_FROM    送信元（任意。例: 徳之島闘牛サイト <info@example.com>。
//                      未設定時は onboarding@resend.dev）
// SUPABASE_URL / SUPABASE_SERVICE_ROLE_KEY は自動提供される。
// あわせて supabase/disclosure.sql の実行が必要（レート制限の記録用）。
import { createClient } from "npm:@supabase/supabase-js@2";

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
    : "https://togyunoshima.github.io";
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

const NOT_CONFIGURED_MESSAGE =
  "開示請求フォームは現在準備中です。しばらくしてからもう一度お試しください。";

// 1日あたりの送信上限
const MAX_PER_EMAIL_PER_DAY = 3;
const MAX_PER_IP_PER_DAY = 10;

async function sha256Hex(text: string): Promise<string> {
  const digest = await crypto.subtle.digest(
    "SHA-256",
    new TextEncoder().encode(text),
  );
  return Array.from(new Uint8Array(digest))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}

Deno.serve(async (req: Request) => {
  if (req.method === "OPTIONS") {
    return new Response("ok", { headers: corsHeaders(req) });
  }
  if (req.method !== "POST") {
    return json(req, { error: "method_not_allowed" }, 405);
  }

  let payload: { email?: unknown; website?: unknown };
  try {
    payload = await req.json();
  } catch {
    return json(req, {
      error: "invalid_request",
      message: "送信内容を確認できませんでした。もう一度お試しください。",
    }, 400);
  }

  // honeypot: 人間には見えない欄が埋まっていたらボットとみなし、
  // 送信せずに成功したふりをする（ボットに手がかりを与えない）。
  if (typeof payload.website === "string" && payload.website.trim() !== "") {
    return json(req, { ok: true });
  }

  const email = typeof payload.email === "string"
    ? payload.email.trim().toLowerCase()
    : "";
  if (
    email.length === 0 || email.length > 254 ||
    !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)
  ) {
    return json(req, {
      error: "invalid_email",
      message: "メールアドレスの形式を確認してください。",
    }, 400);
  }

  const name = Deno.env.get("TOKUSHOHO_NAME");
  const address = Deno.env.get("TOKUSHOHO_ADDRESS");
  const phone = Deno.env.get("TOKUSHOHO_PHONE");
  const resendApiKey = Deno.env.get("RESEND_API_KEY");
  const supabaseUrl = Deno.env.get("SUPABASE_URL");
  const serviceRoleKey = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY");
  if (!name || !address || !phone || !resendApiKey || !supabaseUrl || !serviceRoleKey) {
    console.error("missing required environment variables");
    return json(req, {
      error: "not_configured",
      message: NOT_CONFIGURED_MESSAGE,
    }, 503);
  }
  const from = Deno.env.get("DISCLOSURE_FROM") ??
    "徳之島闘牛サイト <onboarding@resend.dev>";

  const admin = createClient(supabaseUrl, serviceRoleKey, {
    auth: { persistSession: false },
  });

  // レート制限: 直近24時間の送信記録を数える
  const since = new Date(Date.now() - 24 * 60 * 60 * 1000).toISOString();
  const ip = req.headers.get("x-forwarded-for")?.split(",")[0]?.trim() ??
    req.headers.get("cf-connecting-ip") ?? "";
  const ipHash = ip ? await sha256Hex(ip) : null;

  const { count: emailCount, error: emailCountError } = await admin
    .from("tokushoho_disclosure_requests")
    .select("id", { count: "exact", head: true })
    .eq("email", email)
    .gte("created_at", since);
  if (emailCountError) {
    // disclosure.sql 未実行（テーブル無し）など。準備中として扱う。
    console.error("disclosure requests lookup failed", emailCountError);
    return json(req, {
      error: "not_configured",
      message: NOT_CONFIGURED_MESSAGE,
    }, 503);
  }
  if ((emailCount ?? 0) >= MAX_PER_EMAIL_PER_DAY) {
    return json(req, {
      error: "rate_limited",
      message:
        "このメールアドレスへの送信回数の上限に達しました。明日以降にもう一度お試しください。",
    }, 429);
  }
  if (ipHash) {
    const { count: ipCount, error: ipCountError } = await admin
      .from("tokushoho_disclosure_requests")
      .select("id", { count: "exact", head: true })
      .eq("ip_hash", ipHash)
      .gte("created_at", since);
    if (ipCountError) {
      console.error("disclosure requests ip lookup failed", ipCountError);
      return json(req, {
        error: "not_configured",
        message: NOT_CONFIGURED_MESSAGE,
      }, 503);
    }
    if ((ipCount ?? 0) >= MAX_PER_IP_PER_DAY) {
      return json(req, {
        error: "rate_limited",
        message:
          "送信回数の上限に達しました。しばらくしてからもう一度お試しください。",
      }, 429);
    }
  }

  // 送信前に記録する（送信失敗時も回数に数え、連打を防ぐ）
  const { error: insertError } = await admin
    .from("tokushoho_disclosure_requests")
    .insert({ email, ip_hash: ipHash });
  if (insertError) {
    console.error("disclosure request insert failed", insertError);
    return json(req, {
      error: "not_configured",
      message: NOT_CONFIGURED_MESSAGE,
    }, 503);
  }

  const text = [
    "徳之島闘牛サイト（togyu.net）の特定商取引法に基づく表記について、",
    "表示事項の開示請求を受け付けました。以下が表示事項です。",
    "",
    `販売業者：${name}`,
    `所在地：${address}`,
    `電話番号：${phone}`,
    "",
    "※このメールは、開示請求フォームから自動送信されています。",
    "※心当たりがない場合は、このメールを破棄してください。",
  ].join("\n");

  try {
    const res = await fetch("https://api.resend.com/emails", {
      method: "POST",
      headers: {
        "Authorization": `Bearer ${resendApiKey}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        from,
        to: [email],
        subject: "特定商取引法に基づく表記（表示事項の開示）",
        text,
      }),
    });
    if (!res.ok) {
      const detail = await res.text().catch(() => "");
      console.error("resend send failed", res.status, detail);
      return json(req, {
        error: "send_failed",
        message:
          "メールの送信に失敗しました。メールアドレスを確認して、もう一度お試しください。",
      }, 502);
    }
  } catch (e) {
    console.error("resend send failed", e);
    return json(req, {
      error: "send_failed",
      message:
        "メールの送信に失敗しました。しばらくしてからもう一度お試しください。",
    }, 502);
  }

  return json(req, { ok: true });
});
