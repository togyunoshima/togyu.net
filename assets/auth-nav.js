// 会員ランクに応じたアカウント行の表示（全ページ共通）
// 未会員: 「ログイン」→ login.html ／「会員登録」→ member.html
// 無料会員: 「マイページ」→ mypage.html ／「有料会員にアップグレード」→ member.html#upgrade
// 有料会員: 「マイページ」→ mypage.html ／「有料会員（利用中）」→ mypage.html
//           ＋通常タイルの下に有料コンテンツの項目タイル行を追加表示する

// アクセス計測（管理ページ用・自前計測）
// ページ表示ごとに page_views へ1行 insert する。記録するのはパスと
// ランダムな訪問者ID（localStorageに保存する永続ID）、ログイン中なら
// user_id だけ。同じ端末・同じブラウザではタブを閉じて開き直しても
// 同じIDになるので、未会員の訪問人数が実数に近づく（履歴・サイト
// データの削除や別端末・別ブラウザでは新しいIDになる）。
// 生データは読めず、統計は管理者（profiles.is_admin）だけが見られる。
// 管理ページ自体と管理者アカウントの閲覧は計測しない。
// 失敗しても表示には影響させない。
(function () {
  if (!window.togyuSupabase) return;
  var path = window.location.pathname || "/";
  if (/(^|\/)admin\.html$/.test(path)) return;
  function newId() {
    return (window.crypto && window.crypto.randomUUID)
      ? window.crypto.randomUUID()
      : "s-" + Date.now().toString(36) + "-" +
        Math.random().toString(36).slice(2, 12);
  }
  var sessionId = null;
  try {
    sessionId = window.localStorage.getItem("togyu-visitor-id");
    if (!sessionId) {
      // 旧sessionStorage方式のIDが残っていれば引き継いで二重計上を減らす
      try {
        sessionId = window.sessionStorage.getItem("togyu-session-id");
      } catch (e2) { sessionId = null; }
      if (!sessionId) sessionId = newId();
      window.localStorage.setItem("togyu-visitor-id", sessionId);
    }
  } catch (e) {
    // localStorageが使えない環境（プライベートブラウズ等）は
    // sessionStorage、それも駄目なら毎回ランダムIDにフォールバック
    try {
      sessionId = window.sessionStorage.getItem("togyu-session-id");
      if (!sessionId) {
        sessionId = newId();
        window.sessionStorage.setItem("togyu-session-id", sessionId);
      }
    } catch (e3) {
      sessionId = newId();
    }
  }
  var sb = window.togyuSupabase;
  sb.auth.getSession().then(function (res) {
    var user = res.data.session ? res.data.session.user : null;
    if (!user) return record(null);
    // 管理者アカウントの閲覧は統計に入れない
    return sb.from("profiles").select("is_admin").eq("id", user.id).single()
      .then(function (r) {
        if (r.data && r.data.is_admin) return;
        return record(user);
      }, function () { return record(user); });
  }).then(function () {}, function () {});

  function record(user) {
    var row = {
      path: path.slice(0, 500),
      title: (document.title || "").replace(/\s*\|\s*徳之島闘牛サイト\s*$/, "").slice(0, 500) || null,
      session_id: sessionId,
      user_id: user ? user.id : null
    };
    return sb.from("page_views").insert(row).then(function (r) {
      // title列追加SQLの再実行前は列が無く失敗するので、タイトル無しで再送
      if (r && r.error) {
        delete row.title;
        return sb.from("page_views").insert(row);
      }
    });
  }
})();

(function () {
  var loginLinks = Array.prototype.slice.call(
    document.querySelectorAll(".js-login-link"));
  var memberLinks = Array.prototype.slice.call(
    document.querySelectorAll(".js-member-link"));
  var paidMenus = Array.prototype.slice.call(
    document.querySelectorAll(".js-paid-menu"));
  if ((!loginLinks.length && !memberLinks.length && !paidMenus.length) ||
      !window.togyuSupabase) return;
  var sb = window.togyuSupabase;

  function render(user, plan, isAdmin) {
    // 管理者だけ、アカウント行に「管理ページ」リンクを追加
    document.querySelectorAll(".js-admin-link").forEach(function (el) {
      el.remove();
    });
    if (user && isAdmin) {
      document.querySelectorAll(".account-links").forEach(function (nav) {
        var ref = nav.querySelector(".js-login-link");
        var prefix = ref
          ? (ref.getAttribute("data-mypage-href") || "mypage.html")
              .replace(/mypage\.html$/, "")
          : "";
        var a = document.createElement("a");
        a.className = "account-paid js-admin-link";
        a.href = prefix + "admin.html?v=20261215c";
        a.textContent = "管理ページ";
        nav.appendChild(a);
      });
    }
    loginLinks.forEach(function (link) {
      if (user) {
        link.textContent = "マイページ";
        link.href = link.getAttribute("data-mypage-href") || "mypage.html";
        link.title = user.email + " でログイン中";
      } else {
        link.textContent = "ログイン";
        link.href = link.getAttribute("data-login-href") || "login.html";
        link.title = "";
      }
    });
    paidMenus.forEach(function (tile) {
      tile.hidden = !(user && plan === "paid");
    });
    memberLinks.forEach(function (link) {
      var memberHref = link.getAttribute("data-member-href") || "member.html";
      if (!user) {
        link.textContent = "会員登録";
        link.href = memberHref;
      } else if (plan === "paid") {
        link.textContent = "有料会員（利用中）";
        link.href = link.getAttribute("data-mypage-href") || "mypage.html";
      } else {
        link.textContent = "有料会員にアップグレード";
        link.href = memberHref + "#upgrade";
      }
    });
  }

  function load() {
    sb.auth.getSession().then(function (res) {
      var user = res.data.session ? res.data.session.user : null;
      if (!user) { render(null, null); return; }
      sb.from("profiles").select("plan,is_admin").eq("id", user.id).single()
        .then(function (r) {
          if (r.error) {
            sb.from("profiles").select("plan").eq("id", user.id).single()
              .then(function (r2) {
                render(user, r2.data ? r2.data.plan : "free", false);
              }, function () { render(user, "free", false); });
            return;
          }
          render(user, r.data ? r.data.plan : "free",
                 !!(r.data && r.data.is_admin));
        }, function () { render(user, "free", false); });
    });
  }

  load();
  sb.auth.onAuthStateChange(function () { load(); });
})();
