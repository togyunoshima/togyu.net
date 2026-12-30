// togyu.net Web Push（通知設定）の購読スイッチ
// マイページの [data-push-box] に種類ごとのスイッチを表示する。
// 種類: 結果速報／大会結果完成／プログラム公開／計量結果公開／
// その他の記事公開／投票締切リマインド／投票受付開始（ゆぴ指定 2026-12-30）。
// 既存購読者は投票締切リマインドだけオンのまま、新しい種類はオフから。
// iPhone はホーム画面に追加したアプリから開いた時だけ通知を許可できる。
// Safari のタブではホーム画面への追加手順を案内する。
(function () {
  var box = document.querySelector("[data-push-box]");
  if (!box) return;
  var statusEl = box.querySelector("[data-push-status]");
  var testBtn = box.querySelector("[data-push-test]");
  var prefBtns = Array.prototype.slice.call(
    box.querySelectorAll("[data-push-pref]"));
  var masterBtn = box.querySelector("[data-push-master]");
  var prefsBox = box.querySelector("[data-push-prefs]");
  var toggleBtn = box.querySelector("[data-push-toggle]");
  var bodyBox = box.querySelector("[data-push-body]");
  var stateEl = box.querySelector("[data-push-state]");
  var PREF_KEYS = ["result_each", "result_done", "program", "weighin",
    "article", "deadline", "vote_start"];
  function emptyPrefs() {
    var p = {};
    PREF_KEYS.forEach(function (k) { p[k] = false; });
    return p;
  }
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
  var prefs = emptyPrefs();
  var busy = false;
  // 見出しタップで開閉する。最初は閉じて、見出し横の表示でオン／オフが分かる。
  var expanded = false;

  function render() {
    if (testBtn) testBtn.hidden = true;
    var usable = true;
    if (!user) {
      setStatus("通知を受け取るにはログインしてください。");
      usable = false;
    } else if (isIOS() && !isStandalone()) {
      setStatus(
        "iPhoneでは、Safariの共有ボタンから「ホーム画面に追加」して、" +
          "ホーム画面のアイコンから開くと通知をオンにできます。",
      );
      usable = false;
    } else if (!supported()) {
      setStatus("このブラウザでは通知を利用できません。");
      usable = false;
    } else if (Notification.permission === "denied") {
      setStatus(
        "通知がブロックされています。端末の設定からこのサイトの通知を許可してください。",
      );
      usable = false;
    } else if (subscription) {
      setStatus("受け取りたい種類だけ選べます（この端末の設定です）。");
      // テスト通知ボタンは管理アカウントだけに表示する
      if (testBtn) testBtn.hidden = !isAdmin;
    } else {
      setStatus("通知全体をオンにすると、種類ごとに選べます。");
    }
    if (masterBtn) {
      masterBtn.setAttribute("aria-checked", subscription ? "true" : "false");
      masterBtn.disabled = !usable || busy;
    }
    if (toggleBtn) {
      toggleBtn.setAttribute("aria-expanded", expanded ? "true" : "false");
    }
    if (bodyBox) bodyBox.hidden = !expanded;
    if (stateEl) {
      stateEl.textContent = subscription ? "オン" : "オフ";
      stateEl.classList.toggle("is-on", !!subscription);
    }
    // 全体がオンの時だけ種類ごとの設定を下に開く
    if (prefsBox) prefsBox.hidden = !subscription;
    prefBtns.forEach(function (b) {
      var key = b.getAttribute("data-push-pref");
      b.setAttribute("aria-checked",
        subscription && prefs[key] ? "true" : "false");
      b.disabled = !usable || busy;
    });
  }

  function prefColumns(p) {
    var cols = {};
    PREF_KEYS.forEach(function (k) { cols["notify_" + k] = !!p[k]; });
    return cols;
  }

  function saveSubscription(sub, withPrefs) {
    var json = sub.toJSON();
    var row = {
      user_id: user.id,
      endpoint: sub.endpoint,
      p256dh: json.keys.p256dh,
      auth: json.keys.auth,
      user_agent: window.navigator.userAgent.slice(0, 300),
      updated_at: new Date().toISOString(),
    };
    if (withPrefs) {
      var cols = prefColumns(prefs);
      Object.keys(cols).forEach(function (k) { row[k] = cols[k]; });
    }
    return sb.from("push_subscriptions").upsert(row, { onConflict: "endpoint" });
  }

  function loadPrefs(sub, attempt) {
    attempt = attempt || 0;
    var cols = PREF_KEYS.map(function (k) { return "notify_" + k; }).join(",");
    return sb.from("push_subscriptions").select(cols)
      .eq("endpoint", sub.endpoint).maybeSingle()
      .then(function (res) {
        if (res.error) {
          // SQL直後のスキーマ反映待ち等に備えて少し待って再試行する
          if (attempt < 3) {
            return new Promise(function (resolve) {
              setTimeout(resolve, 1500);
            }).then(function () { return loadPrefs(sub, attempt + 1); });
          }
          prefs = emptyPrefs();
          prefs.deadline = true;
          return;
        }
        if (!res.data) {
          prefs = emptyPrefs();
          prefs.deadline = true;
          return;
        }
        PREF_KEYS.forEach(function (k) {
          prefs[k] = !!res.data["notify_" + k];
        });
      }, function () {
        prefs = emptyPrefs();
        prefs.deadline = true;
      });
  }

  function subscribe() {
    busy = true;
    render();
    setStatus("通知をオンにしています…");
    Notification.requestPermission().then(function (permission) {
      if (permission !== "granted") {
        busy = false;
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
        expanded = true;
        // 前回の種類選択が残っていればそれを、無ければ締切リマインドだけオン
        if (!PREF_KEYS.some(function (k) { return prefs[k]; })) {
          prefs = emptyPrefs();
          prefs.deadline = true;
        }
        return saveSubscription(sub, true);
      }).then(function (res) {
        if (res && res.error) throw res.error;
        busy = false;
        render();
      });
    }).catch(function () {
      busy = false;
      setStatus("通知をオンにできませんでした。もう一度お試しください。");
      render();
    });
  }

  function unsubscribe() {
    busy = true;
    render();
    var endpoint = subscription ? subscription.endpoint : null;
    var done = function () {
      subscription = null;
      // 種類の選択は残しておき、全体をオンに戻した時にそのまま使えるようにする
      busy = false;
      render();
    };
    var removeRow = endpoint
      ? sb.from("push_subscriptions").delete().eq("endpoint", endpoint)
      : Promise.resolve();
    Promise.resolve(removeRow).then(function () {
      if (subscription) return subscription.unsubscribe();
    }).then(done, done);
  }

  function togglePref(key) {
    if (busy || !subscription) return;
    var next = emptyPrefs();
    PREF_KEYS.forEach(function (k) { next[k] = prefs[k]; });
    next[key] = !next[key];
    busy = true;
    var prev = prefs;
    prefs = next;
    render();
    saveSubscription(subscription, true).then(function (res) {
      busy = false;
      if (res && res.error) {
        prefs = prev;
        setStatus("設定を保存できませんでした。もう一度お試しください。");
      }
      render();
    }, function () {
      busy = false;
      prefs = prev;
      render();
    });
  }

  // 見出しタップの開閉は1回だけ登録する（render内で登録すると
  // 描画のたびに増えて、開閉が打ち消し合って開かなくなる）
  if (toggleBtn) {
    toggleBtn.addEventListener("click", function () {
      expanded = !expanded;
      render();
    });
  }
  prefBtns.forEach(function (b) {
    b.addEventListener("click", function () {
      togglePref(b.getAttribute("data-push-pref"));
    });
  });
  if (masterBtn) {
    masterBtn.addEventListener("click", function () {
      if (busy) return;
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
          // 端末側の購読が生きていれば、保存先も最新にしてから種類設定を読む
          return saveSubscription(sub, false)
            .then(function () { return loadPrefs(sub); }, function () {
              return loadPrefs(sub);
            })
            .then(render);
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
