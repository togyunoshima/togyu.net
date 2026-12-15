// 有料会員の申込・お支払い管理（Stripe）への遷移処理。
// member.html の有料ボタンと、mypage.html の「お支払い・解約の管理」ボタン用。
//
// assets/billing-config.js の TOGYU_BILLING_ENABLED が false の間は何もしない
// （「申込準備中」の表示のまま）。true になるとボタンを有効化し、
// Supabase Edge Functions（create-checkout-session / create-portal-session）を
// 呼んで Stripe の画面へ遷移する。カード情報はこのサイトでは一切扱わない。
(function () {
  if (!window.TOGYU_BILLING_ENABLED) return;
  var sb = window.togyuSupabase;
  if (!sb) return;

  var paidBtn = document.querySelector("[data-paid-btn]");
  var portalBtn = document.querySelector("[data-billing-portal]");
  var statusEl = document.querySelector("[data-billing-status]");
  var noteEl = document.querySelector("[data-billing-note]");

  function setStatus(text) {
    if (!statusEl) return;
    statusEl.textContent = text || "";
    statusEl.hidden = !text;
  }

  if (noteEl) {
    noteEl.hidden = false;
    noteEl.textContent =
      "※申込画面ではクレジットカード・デビットカードの登録が必要です。最初の30日間は無料で、" +
      "無料期間中に解約すれば請求は発生しません。解約はマイページからいつでも行えます。";
  }

  function functionErrorMessage(error, fallback) {
    // Edge Function が返した { message } を拾う
    if (error && error.context && typeof error.context.json === "function") {
      return error.context.json().then(function (body) {
        return (body && body.message) || fallback;
      }, function () { return fallback; });
    }
    return Promise.resolve(fallback);
  }

  function goToStripe(functionName, btn, busyText, fallbackMessage) {
    sb.auth.getSession().then(function (res) {
      var session = res.data.session;
      if (!session) {
        window.location.href = "login.html";
        return;
      }
      var originalText = btn.textContent;
      btn.disabled = true;
      btn.textContent = busyText;
      setStatus("");
      sb.functions.invoke(functionName, { body: {} }).then(function (r) {
        if (r.error || !r.data || !r.data.url) {
          return functionErrorMessage(r.error, fallbackMessage).then(function (msg) {
            btn.disabled = false;
            btn.textContent = originalText;
            setStatus(msg);
          });
        }
        window.location.href = r.data.url;
      }, function () {
        btn.disabled = false;
        btn.textContent = originalText;
        setStatus(fallbackMessage);
      });
    });
  }

  // profiles の plan / stripe_customer_id を読む。
  // billing.sql 実行前（列が無い）でも壊れないよう、失敗したら plan だけ読む。
  function loadProfile(userId) {
    return sb.from("profiles").select("plan, stripe_customer_id")
      .eq("id", userId).single()
      .then(function (r) {
        if (!r.error && r.data) return r.data;
        return sb.from("profiles").select("plan").eq("id", userId).single()
          .then(function (r2) {
            return { plan: r2.data ? r2.data.plan : "free", stripe_customer_id: null };
          });
      });
  }

  function refresh() {
    sb.auth.getSession().then(function (res) {
      var user = res.data.session ? res.data.session.user : null;
      if (!user) {
        if (paidBtn) {
          paidBtn.disabled = false;
          paidBtn.textContent = "最初の1ヶ月無料で始める";
        }
        if (portalBtn) portalBtn.hidden = true;
        return;
      }
      loadProfile(user.id).then(function (profile) {
        var isPaid = profile.plan === "paid";
        if (paidBtn) {
          if (isPaid) {
            paidBtn.disabled = true;
            paidBtn.textContent = "有料会員を利用中";
          } else {
            paidBtn.disabled = false;
            paidBtn.textContent = "最初の1ヶ月無料で始める";
          }
        }
        if (portalBtn) {
          portalBtn.hidden = !(isPaid || profile.stripe_customer_id);
        }
      });
    });
  }

  if (paidBtn) {
    paidBtn.addEventListener("click", function () {
      goToStripe("create-checkout-session", paidBtn,
        "申込画面へ移動しています…",
        "申込画面を開けませんでした。少し待ってからもう一度お試しください。");
    });
  }
  if (portalBtn) {
    portalBtn.addEventListener("click", function () {
      goToStripe("create-portal-session", portalBtn,
        "管理画面へ移動しています…",
        "管理画面を開けませんでした。少し待ってからもう一度お試しください。");
    });
  }

  // Stripe の申込画面から戻ってきたときの表示
  var params = new URLSearchParams(window.location.search);
  var checkout = params.get("checkout");
  if (checkout === "cancel") {
    setStatus("申込はキャンセルされました。料金は発生していません。");
    if (window.history && window.history.replaceState) {
      window.history.replaceState(null, "", window.location.pathname + window.location.hash);
    }
  } else if (checkout === "success") {
    setStatus("申込を受け付けました。反映まで少し待って再読み込みしてください。");
    // Webhook で plan が paid に変わるまで数回確認する
    var attempts = 0;
    var timer = setInterval(function () {
      attempts += 1;
      sb.auth.getSession().then(function (res) {
        var user = res.data.session ? res.data.session.user : null;
        if (!user) { clearInterval(timer); return; }
        loadProfile(user.id).then(function (profile) {
          if (profile.plan === "paid") {
            clearInterval(timer);
            setStatus("有料会員になりました。");
            setTimeout(function () {
              window.location.replace(window.location.pathname);
            }, 800);
          } else if (attempts >= 12) {
            clearInterval(timer);
          }
        });
      });
    }, 2000);
  }

  refresh();
  sb.auth.onAuthStateChange(function () { refresh(); });
})();
