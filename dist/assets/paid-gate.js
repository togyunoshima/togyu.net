// 有料会員向けページ（AI予想・ELOランキング等）の表示ゲート。
//
// assets/billing-config.js の TOGYU_BILLING_ENABLED が false の間は何もしない
// （今まで通り誰でも見られる）。true のときは、ログイン済みで
// profiles.plan が paid の人だけ内容を表示し、それ以外は会員登録への
// 案内を表示する。
//
// 注意: これは静的HTMLなので、内容自体はページのソースに含まれている。
// 完全な秘匿ではなく「普通に見に来た人には見せない」ためのゲート。
// 本当に秘匿が必要なデータは、将来サーバー側（Edge Function 等）で
// 配信する形にする必要がある。
(function () {
  if (!window.TOGYU_BILLING_ENABLED) return;

  // 確認が終わるまで本文を隠しておく（ちらっと見えるのを防ぐ）。
  // メニュータイルとアカウント行、パンくず、案内自体は表示する。
  var style = document.createElement("style");
  style.textContent =
    "main > *:not(.menu-tiles):not(.account-links):not(.breadcrumb)" +
    ":not(#paid-gate-notice) { display: none !important; }";
  document.head.appendChild(style);

  function allow() {
    if (style.parentNode) style.parentNode.removeChild(style);
  }

  function deny(user) {
    function show() {
      var main = document.querySelector("main");
      if (!main || document.getElementById("paid-gate-notice")) return;
      var notice = document.createElement("div");
      notice.id = "paid-gate-notice";
      notice.className = "auth-box";
      var links = user
        ? '<a class="button-link" href="member.html#upgrade">有料会員に登録する</a>'
        : '<a class="button-link" href="login.html">ログイン／会員登録へ</a> ' +
          '<a class="button-link" href="member.html">会員登録を見る</a>';
      notice.innerHTML =
        "<h1>有料会員向けの内容です</h1>" +
        "<p>このページは有料会員（月額400円、最初の1ヶ月は無料）の内容です。</p>" +
        "<p>" + links + "</p>";
      var account = main.querySelector(".account-links");
      if (account && account.nextSibling) {
        main.insertBefore(notice, account.nextSibling);
      } else {
        main.appendChild(notice);
      }
    }
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", show);
    } else {
      show();
    }
  }

  function check() {
    var sb = window.togyuSupabase;
    if (!sb) { deny(null); return; }
    sb.auth.getSession().then(function (res) {
      var user = res.data.session ? res.data.session.user : null;
      if (!user) { deny(null); return; }
      sb.from("profiles").select("plan").eq("id", user.id).single()
        .then(function (r) {
          if (r.data && r.data.plan === "paid") allow();
          else deny(user);
        }, function () { deny(user); });
    }, function () { deny(null); });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", check);
  } else {
    check();
  }
})();
