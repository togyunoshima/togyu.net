// 会員ランクに応じたアカウント行の表示（全ページ共通）
// 未会員: 「ログイン」→ login.html ／「会員登録」→ member.html
// 無料会員: 「マイページ」→ mypage.html ／「有料会員にアップグレード」→ member.html#upgrade
// 有料会員: 「マイページ」→ mypage.html ／「有料会員（利用中）」→ mypage.html
//           ＋項目タイルに「有料コンテンツ」（paid-plan.html）を追加表示する
(function () {
  var loginLinks = Array.prototype.slice.call(
    document.querySelectorAll(".js-login-link"));
  var memberLinks = Array.prototype.slice.call(
    document.querySelectorAll(".js-member-link"));
  var paidTiles = Array.prototype.slice.call(
    document.querySelectorAll(".js-paid-tile"));
  if ((!loginLinks.length && !memberLinks.length && !paidTiles.length) ||
      !window.togyuSupabase) return;
  var sb = window.togyuSupabase;

  function render(user, plan) {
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
    paidTiles.forEach(function (tile) {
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
      sb.from("profiles").select("plan").eq("id", user.id).single()
        .then(function (r) {
          render(user, r.data ? r.data.plan : "free");
        }, function () { render(user, "free"); });
    });
  }

  load();
  sb.auth.onAuthStateChange(function () { load(); });
})();
