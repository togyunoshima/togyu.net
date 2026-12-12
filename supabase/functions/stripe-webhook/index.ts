// Stripe Webhook を受けて profiles の会員ランクを更新する Edge Function。
//
// - この関数だけ JWT 検証を OFF にする（config.toml の verify_jwt = false）。
//   代わりに Stripe の署名検証（STRIPE_WEBHOOK_SECRET）で本物か確認する。
// - 処理するイベント:
//     checkout.session.completed
//     customer.subscription.created / updated / deleted
// - plan の判定: trialing（無料期間中）/ active のときだけ paid、それ以外は free。
//   ※ past_due（支払い失敗・再試行中）も free に戻す。猶予期間を持たせたい
//     場合はここを変更すること。
// - イベントIDを stripe_events に記録し、同じイベントの再送は無視する（冪等）。
//
// 必要な Secrets:
//   STRIPE_SECRET_KEY（テスト時は sk_test_...、本番は sk_live_...）
//   STRIPE_WEBHOOK_SECRET（Webhook エンドポイント作成時に表示される whsec_...）
// SUPABASE_URL / SUPABASE_SERVICE_ROLE_KEY は自動提供される。
import Stripe from "npm:stripe@^22";
import { createClient } from "npm:@supabase/supabase-js@2";

const stripeSecretKey = Deno.env.get("STRIPE_SECRET_KEY") ?? "";
const webhookSecret = Deno.env.get("STRIPE_WEBHOOK_SECRET") ?? "";
const stripe = new Stripe(stripeSecretKey, {
  httpClient: Stripe.createFetchHttpClient(),
});
const cryptoProvider = Stripe.createSubtleCryptoProvider();

const admin = createClient(
  Deno.env.get("SUPABASE_URL") ?? "",
  Deno.env.get("SUPABASE_SERVICE_ROLE_KEY") ?? "",
  { auth: { persistSession: false } },
);

function planForStatus(status: string): "paid" | "free" {
  return status === "trialing" || status === "active" ? "paid" : "free";
}

function periodEndIso(sub: Stripe.Subscription): string | null {
  // 新しい Stripe API では current_period_end は subscription item 側にある
  const fromItem = sub.items?.data?.[0]?.current_period_end;
  const fromSub = (sub as unknown as { current_period_end?: number })
    .current_period_end;
  const ts = fromItem ?? fromSub;
  return ts ? new Date(ts * 1000).toISOString() : null;
}

async function applySubscription(
  sub: Stripe.Subscription,
  knownUserId: string | null,
): Promise<void> {
  const customerId = typeof sub.customer === "string"
    ? sub.customer
    : sub.customer.id;

  // ユーザー特定: subscription metadata → profiles.stripe_customer_id
  // → Stripe Customer の metadata の順に探す
  let userId = knownUserId ?? sub.metadata?.supabase_user_id ?? null;
  if (!userId) {
    const { data: byCustomer } = await admin
      .from("profiles")
      .select("id")
      .eq("stripe_customer_id", customerId)
      .maybeSingle();
    userId = byCustomer?.id ?? null;
  }
  if (!userId) {
    try {
      const customer = await stripe.customers.retrieve(customerId);
      if (!(customer as Stripe.DeletedCustomer).deleted) {
        userId = (customer as Stripe.Customer).metadata?.supabase_user_id ?? null;
      }
    } catch (e) {
      console.error("customer retrieve failed", e);
    }
  }
  if (!userId) {
    // 特定できないイベントは再送されても直らないので、記録だけして終了する
    console.error("could not resolve user for subscription", sub.id, customerId);
    return;
  }

  const { error } = await admin
    .from("profiles")
    .update({
      plan: planForStatus(sub.status),
      stripe_customer_id: customerId,
      stripe_subscription_id: sub.id,
      subscription_status: sub.status,
      current_period_end: periodEndIso(sub),
      cancel_at_period_end: Boolean(sub.cancel_at_period_end || sub.cancel_at),
    })
    .eq("id", userId);
  if (error) {
    // 500 を返して Stripe に再送してもらう
    throw new Error(`profiles update failed: ${error.message}`);
  }
}

Deno.serve(async (req: Request) => {
  if (req.method !== "POST") {
    return new Response("method not allowed", { status: 405 });
  }
  if (!stripeSecretKey || !webhookSecret) {
    console.error("missing STRIPE_SECRET_KEY or STRIPE_WEBHOOK_SECRET");
    return new Response("server not configured", { status: 500 });
  }

  const signature = req.headers.get("stripe-signature");
  if (!signature) {
    return new Response("missing signature", { status: 400 });
  }
  const rawBody = await req.text();

  let event: Stripe.Event;
  try {
    event = await stripe.webhooks.constructEventAsync(
      rawBody,
      signature,
      webhookSecret,
      undefined,
      cryptoProvider,
    );
  } catch (e) {
    console.error("webhook signature verification failed", e);
    return new Response("invalid signature", { status: 400 });
  }

  // 冪等性: 処理済みイベントの再送はそのまま 200 で終了する
  const { data: already, error: seenError } = await admin
    .from("stripe_events")
    .select("id")
    .eq("id", event.id)
    .maybeSingle();
  if (seenError) {
    console.error("stripe_events lookup failed", seenError);
    return new Response("event lookup failed", { status: 500 });
  }
  if (already) {
    return new Response(JSON.stringify({ received: true, duplicate: true }), {
      headers: { "Content-Type": "application/json" },
    });
  }

  try {
    switch (event.type) {
      case "checkout.session.completed": {
        const session = event.data.object as Stripe.Checkout.Session;
        if (session.mode === "subscription" && session.subscription) {
          const sub = typeof session.subscription === "string"
            ? await stripe.subscriptions.retrieve(session.subscription)
            : session.subscription;
          const userId = session.client_reference_id ??
            session.metadata?.supabase_user_id ?? null;
          await applySubscription(sub, userId);
        }
        break;
      }
      case "customer.subscription.created":
      case "customer.subscription.updated":
      case "customer.subscription.deleted": {
        const sub = event.data.object as Stripe.Subscription;
        await applySubscription(sub, null);
        break;
      }
      default:
        // 購読していないイベントが来ても無視する
        break;
    }
  } catch (e) {
    console.error("webhook handling failed", event.type, e);
    return new Response("handling failed", { status: 500 });
  }

  // 処理が終わってから記録する（途中で失敗したら再送でやり直せるように）
  const { error: recordError } = await admin
    .from("stripe_events")
    .insert({ id: event.id, type: event.type });
  if (recordError && recordError.code !== "23505") {
    // 記録に失敗しても処理自体は済んでいるので 200 を返す
    // （再送されても同じ更新を繰り返すだけで壊れない）
    console.error("stripe_events insert failed", recordError);
  }

  return new Response(JSON.stringify({ received: true }), {
    headers: { "Content-Type": "application/json" },
  });
});
