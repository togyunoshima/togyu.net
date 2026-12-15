// togyu.net Web Push（投票締切リマインド通知）の購読ボタン
// マイページの [data-push-box] に状態とボタンを表示する。
// iPhone はホーム画面に追加したアプリから開いた時だけ通知を許可できる。
// Safari のタブではホーム画面への追加手順を案内する。
(function () {
  var box = document.querySelector("[data-push-box]");
  if (!box) return;
  var statusEl = box.querySelector("[data-push-status]");
  var btn = box.querySelector("[data-push-btn]");
  var testBtn = box.querySelector("[data-push-test]");
  var sb = window.togyuSupabase;
  var VAPID_PUBLIC_KEY =
    "BI0EbWhCbUjN5a6lDE_wx5x6Vsu1VnYYs_C2d82I5LmI3G1-pLwALu9BDMzHRRxMr8RX4S3N9uSAu6yPsLaD6D4";

  function setStatus(text) {
    if (statusEl) statusEl.textContent = text;
  }
  function isStandalone() {
    return window.matchMedia("(display-mode: standalone)").matches ||
      window.navigator.standalone === true;
  }
  function isIOS() {
    return /iPhone|iPad|iPod/.test(window.navigator.userAgent) ||
      (window.navigator.platform === "MacIntel" &&
        window.navigator.maxTouchPoints > 1);
  }
  function supported() {
    return "serviceWorker" in navigator && "PushManager" in window &&
      "Notification" in window;
  }
  function urlBase64ToUint8Array(base64String) {
    var padding = "=".repeat((4 - (base64String.length % 4)) % 4);
    var base64 = (base64String + padding).replace(/-/g, "+").replace(/_/g, "/");
    var raw = window.atob(base64);
    var out = new Uint8Array(raw.length);
    for (var i = 0; i < raw.length; i++) out[i] = raw.charCodeAt(i);
    return out;
  }
  function arrayBufferToBase64Url(buf) {
    var bytes = new Uint8Array(buf);
    var binary = "";
    for (var i = 0; i < bytes.length; i++) binary += String.fromCharCode(bytes[i]);
    return window.btoa(binary).replace(/\+/g, "-").replace(/\//g, "_")
      .replace(/=+$/, "");
  }

  var registration = null;
  var subscription = null;
  var user = null;
  var isAdmin = false;

  function render() {
    if (testBtn) testBtn.hidden = true;
    if (!user) {
      setStatus("通知を受け取るにはログインしてください。");
      if (btn) btn.hidden = true;
      return;
    }
    if (isIOS() && !isStandalone()) {
      setStatus(
        "iPhoneでは、Safariの共有ボタンから「ホーム画面に追加」して、" +
          "ホーム画面のアイコンから開くと通知をオンにできます。",
      );
      if (btn) btn.hidden = true;
      return;
    }
    if (!supported()) {
      setStatus("このブラウザでは通知を利用できません。");
      if (btn) btn.hidden = true;
      return;
    }
    if (Notification.permission === "denied") {
      setStatus(
        "通知がブロックされています。端末の設定からこのサイトの通知を許可してください。",
      );
      if (btn) btn.hidden = true;
      return;
    }
    if (subscription) {
      setStatus("投票締切の1時間前と10分前に通知します（オンになっています）。");
      if (btn) {
        btn.hidden = false;
        btn.textContent = "通知をオフにする";
        btn.disabled = false;
      }
      // テスト通知ボタンは管理アカウントだけに表示する
      if (testBtn) testBtn.hidden = !isAdmin;
    } else {
      setStatus("投票締切の1時間前と10分前に、アプリみたいな通知でお知らせします。");
      if (btn) {
        btn.hidden = false;
        btn.textContent = "通知をオンにする";
        btn.disabled = false;
      }
    }
  }

  function saveSubscription(sub) {
    var json = sub.toJSON();
    return sb.from("push_subscriptions").upsert({
      user_id: user.id,
      endpoint: sub.endpoint,
      p256dh: json.keys.p256dh,
      auth: json.keys.auth,
      user_agent: window.navigator.userAgent.slice(0, 300),
      updated_at: new Date().toISOString(),
    }, { onConflict: "endpoint" });
  }

  function subscribe() {
    btn.disabled = true;
    setStatus("通知をオンにしています…");
    Notification.requestPermission().then(function (permission) {
      if (permission !== "granted") {
        render();
        return null;
      }
      return navigator.serviceWorker.register("/sw.js").then(function (reg) {
        registration = reg;
        return reg.pushManager.subscribe({
          userVisibleOnly: true,
          applicationServerKey: urlBase64ToUint8Array(VAPID_PUBLIC_KEY),
        });
      }).then(function (sub) {
        subscription = sub;
        return saveSubscription(sub);
      }).then(function (res) {
        if (res && res.error) throw res.error;
        render();
      });
    }).catch(function () {
      setStatus("通知をオンにできませんでした。もう一度お試しください。");
      if (btn) btn.disabled = false;
    });
  }

  function unsubscribe() {
    btn.disabled = true;
    var endpoint = subscription ? subscription.endpoint : null;
    var done = function () {
      subscription = null;
      render();
    };
    var removeRow = endpoint
      ? sb.from("push_subscriptions").delete().eq("endpoint", endpoint)
      : Promise.resolve();
    Promise.resolve(removeRow).then(function () {
      if (subscription) return subscription.unsubscribe();
    }).then(done, done);
  }

  if (btn) {
    btn.addEventListener("click", function () {
      if (subscription) unsubscribe();
      else subscribe();
    });
  }
  if (testBtn) {
    testBtn.addEventListener("click", function () {
      testBtn.disabled = true;
      setStatus("テスト通知を送っています…");
      sb.functions.invoke("send-push-reminders", { body: { mode: "test" } })
        .then(function (res) {
          testBtn.disabled = false;
          if (res.error) {
            var detail = "";
            var ctx = res.error.context;
            var show = function () {
              setStatus(
                "テスト通知を送れませんでした" +
                  (detail ? "（" + detail + "）" : "（設定が終わっていない可能性があります）") +
                  "。",
              );
            };
            if (ctx && ctx.json) {
              ctx.json().then(function (body) {
                if (body && body.error) {
                  detail = body.error +
                    (body.statuses ? " " + body.statuses.join(",") : "") +
                    (body.detail ? " " + body.detail : "");
                }
                show();
              }, show);
            } else {
              show();
            }
          } else {
            setStatus("テスト通知を送りました。届いたか確認してください。");
          }
        }, function () {
          testBtn.disabled = false;
          setStatus("テスト通知を送れませんでした。");
        });
    });
  }

  function init() {
    if (!sb) {
      render();
      return;
    }
    sb.auth.getSession().then(function (res) {
      user = res.data.session ? res.data.session.user : null;
      isAdmin = false;
      if (user) {
        // 管理アカウントかどうか確認して、テスト通知ボタンの表示に使う
        sb.from("profiles").select("is_admin").eq("id", user.id).single()
          .then(function (r) {
            isAdmin = !!(r.data && r.data.is_admin);
            render();
          }, function () {});
      }
      if (!user || !supported() || (isIOS() && !isStandalone())) {
        render();
        return;
      }
      navigator.serviceWorker.register("/sw.js").then(function (reg) {
        registration = reg;
        return reg.pushManager.getSubscription();
      }).then(function (sub) {
        subscription = sub;
        if (sub && Notification.permission === "granted") {
          // 端末側の購読が生きていれば、保存先も最新にしておく
          saveSubscription(sub).then(function () {}, function () {});
        }
        render();
      }).catch(function () {
        render();
      });
    });
  }
  init();
  if (sb) sb.auth.onAuthStateChange(function () { init(); });
})();
