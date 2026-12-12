// togyu.net 有料会員（月額400円・最初の30日無料）の申込用
// Stripe Checkout セッションを作成する Edge Function。
//
// - ログイン中のユーザー（Authorization ヘッダの JWT）だけが呼べる
// - profiles.plan / subscription_status を見て二重申込を防ぐ
// - Stripe Customer が無ければ作って profiles.stripe_customer_id に保存する
// - 戻り値は { url }。フロントはその URL（Stripe の申込画面）へ遷移する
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

// 既に契約中（無料期間中・有効・支払い遅延中）なら新規申込させない
const BLOCKING_STATUSES = new Set(["trialing", "active", "past_due", "unpaid"]);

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

  // ログイン中のユーザーを JWT から特定する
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

  // profiles を取得（トリガーで作られているはずだが、無ければ作る）
  let { data: profile, error: profileError } = await admin
    .from("profiles")
    .select("id, plan, stripe_customer_id, subscription_status")
    .eq("id", user.id)
    .maybeSingle();
  if (profileError) {
    console.error("profiles select failed", profileError);
    return json(req, { error: "profile_lookup_failed" }, 500);
  }
  if (!profile) {
    const { data: inserted, error: insertError } = await admin
      .from("profiles")
      .insert({ id: user.id })
      .select("id, plan, stripe_customer_id, subscription_status")
      .single();
    if (insertError || !inserted) {
      console.error("profiles insert failed", insertError);
      return json(req, { error: "profile_create_failed" }, 500);
    }
    profile = inserted;
  }

  if (
    profile.plan === "paid" ||
    (profile.subscription_status && BLOCKING_STATUSES.has(profile.subscription_status))
  ) {
    return json(req, {
      error: "already_subscribed",
      message: "すでに有料会員を利用中です。お支払いや解約はマイページから変更できます。",
    }, 409);
  }

  const stripe = new Stripe(stripeSecretKey, {
    httpClient: Stripe.createFetchHttpClient(),
  });

  try {
    // Stripe Customer を用意する。保存済みIDが今のモード（テスト/本番）に
    // 無い場合は作り直す（テスト→本番切替時に古いIDが残っていても壊れない）。
    let customerId: string | null = profile.stripe_customer_id ?? null;
    if (customerId) {
      try {
        const existing = await stripe.customers.retrieve(customerId);
        if ((existing as Stripe.DeletedCustomer).deleted) customerId = null;
      } catch (e) {
        const code = (e as { code?: string })?.code;
        if (code === "resource_missing") {
          customerId = null;
        } else {
          throw e;
        }
      }
    }
    if (!customerId) {
      const customer = await stripe.customers.create({
        email: user.email ?? undefined,
        metadata: { supabase_user_id: user.id },
      });
      customerId = customer.id;
      const { error: updateError } = await admin
        .from("profiles")
        .update({ stripe_customer_id: customerId })
        .eq("id", user.id);
      if (updateError) {
        console.error("profiles customer update failed", updateError);
        return json(req, { error: "profile_update_failed" }, 500);
      }
    } else {
      // Webhook を取りこぼしていても二重契約にならないよう、
      // Stripe 側に契約中のサブスクリプションが無いか確認する。
      const subs = await stripe.subscriptions.list({
        customer: customerId,
        status: "all",
        limit: 10,
      });
      const blocking = subs.data.find((s) => BLOCKING_STATUSES.has(s.status));
      if (blocking) {
        return json(req, {
          error: "already_subscribed",
          message: "すでに有料会員を利用中です。お支払いや解約はマイページから変更できます。",
        }, 409);
      }
    }

    const session = await stripe.checkout.sessions.create({
      mode: "subscription",
      customer: customerId,
      client_reference_id: user.id,
      locale: "ja",
      // 無料期間中でもカード登録を必須にする（無料期間終了後に自動決済するため）
      payment_method_collection: "always",
      line_items: [
        {
          quantity: 1,
          price_data: {
            currency: "jpy",
            unit_amount: 400,
            // 月額400円は税込表示のため inclusive
            tax_behavior: "inclusive",
            recurring: { interval: "month" },
            product_data: { name: "徳之島闘牛サイト 有料会員" },
          },
        },
      ],
      subscription_data: {
        trial_period_days: 30,
        metadata: { supabase_user_id: user.id },
      },
      metadata: { supabase_user_id: user.id },
      success_url: `${siteUrl}/member.html?checkout=success&session_id={CHECKOUT_SESSION_ID}`,
      cancel_url: `${siteUrl}/member.html?checkout=cancel`,
    });

    if (!session.url) {
      return json(req, { error: "checkout_url_missing" }, 500);
    }
    return json(req, { url: session.url });
  } catch (e) {
    console.error("checkout session creation failed", e);
    return json(req, { error: "stripe_error" }, 500);
  }
});
