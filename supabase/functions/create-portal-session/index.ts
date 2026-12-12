// togyu.net 有料会員のお支払い・解約管理（Stripe Billing Portal）用
// セッションを作成する Edge Function。
//
// - ログイン中のユーザー（Authorization ヘッダの JWT）だけが呼べる
// - profiles.stripe_customer_id の Customer 用ポータルを開く
// - 戻り値は { url }。フロントはその URL へ遷移する
//
// 事前に Stripe ダッシュボードで Customer Portal を有効化しておくこと
// （テストモードと本番モードで別々に設定が必要）。
//
// 必要な Secrets:
//   STRIPE_SECRET_KEY（テスト時は sk_test_...、本番は sk_live_...）
//   SITE_URL（例: https://togyunoshima.github.io/togyu.net / 本番 https://togyu.net）
// SUPABASE_URL / SUPABASE_ANON_KEY / SUPABASE_SERVICE_ROLE_KEY は自動提供される。
import Stripe from "npm:stripe@^22";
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

Deno.serve(async (req: Request) => {
  if (req.method === "OPTIONS") {
    return new Response("ok", { headers: corsHeaders(req) });
  }
  if (req.method !== "POST") {
    return json(req, { error: "method_not_allowed" }, 405);
  }

  const stripeSecretKey = Deno.env.get("STRIPE_SECRET_KEY");
  const siteUrl = (Deno.env.get("SITE_URL") ?? "").replace(/\/+$/, "");
  const supabaseUrl = Deno.env.get("SUPABASE_URL");
  const anonKey = Deno.env.get("SUPABASE_ANON_KEY");
  const serviceRoleKey = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY");
  if (!stripeSecretKey || !siteUrl || !supabaseUrl || !anonKey || !serviceRoleKey) {
    console.error("missing required environment variables");
    return json(req, { error: "server_not_configured" }, 500);
  }

  const authHeader = req.headers.get("Authorization") ?? "";
  const token = authHeader.replace(/^Bearer\s+/i, "");
  if (!token) {
    return json(req, { error: "unauthorized" }, 401);
  }
  const authClient = createClient(supabaseUrl, anonKey);
  const { data: userData, error: userError } = await authClient.auth.getUser(token);
  const user = userData?.user;
  if (userError || !user) {
    return json(req, { error: "unauthorized" }, 401);
  }

  const admin = createClient(supabaseUrl, serviceRoleKey, {
    auth: { persistSession: false },
  });
  const { data: profile, error: profileError } = await admin
    .from("profiles")
    .select("id, stripe_customer_id")
    .eq("id", user.id)
    .maybeSingle();
  if (profileError) {
    console.error("profiles select failed", profileError);
    return json(req, { error: "profile_lookup_failed" }, 500);
  }
  if (!profile?.stripe_customer_id) {
    return json(req, {
      error: "no_customer",
      message: "お支払い情報がまだありません。有料会員の申込後に利用できます。",
    }, 400);
  }

  const stripe = new Stripe(stripeSecretKey, {
    httpClient: Stripe.createFetchHttpClient(),
  });

  try {
    // テスト→本番切替直後など、保存済みIDが今のモードに無い場合は
    // ポータルを開けないので、その旨を返す（申込し直せば新しいIDになる）。
    try {
      const existing = await stripe.customers.retrieve(profile.stripe_customer_id);
      if ((existing as Stripe.DeletedCustomer).deleted) {
        return json(req, {
          error: "no_customer",
          message: "お支払い情報が見つかりませんでした。",
        }, 400);
      }
    } catch (e) {
      const code = (e as { code?: string })?.code;
      if (code === "resource_missing") {
        return json(req, {
          error: "no_customer",
          message: "お支払い情報が見つかりませんでした。",
        }, 400);
      }
      throw e;
    }

    const session = await stripe.billingPortal.sessions.create({
      customer: profile.stripe_customer_id,
      return_url: `${siteUrl}/mypage.html`,
      locale: "ja",
    });
    return json(req, { url: session.url });
  } catch (e) {
    console.error("portal session creation failed", e);
    return json(req, { error: "stripe_error" }, 500);
  }
});
