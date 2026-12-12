// ログイン状態表示（アカウント行、全ページ共通）
// 未ログイン: 「ログイン」→ login.html
// ログイン中: 「ログアウト」→ クリックでログアウトして再読み込み
(function () {
  var links = Array.prototype.slice.call(
    document.querySelectorAll(".js-login-link, #nav-login"));
  if (!links.length || !window.togyuSupabase) return;

  function render(user) {
    links.forEach(function (link) {
      var loginHref = link.getAttribute("data-login-href") ||
        link.getAttribute("href");
      link.setAttribute("data-login-href", loginHref);
      if (user) {
        link.textContent = "ログアウト";
        link.href = "#";
        link.title = user.email + " でログイン中";
        link.onclick = function (e) {
          e.preventDefault();
          window.togyuSupabase.auth.signOut().then(function () {
            window.location.reload();
          });
        };
      } else {
        link.textContent = "ログイン";
        link.href = loginHref;
        link.title = "";
        link.onclick = null;
      }
    });
  }

  window.togyuSupabase.auth.getSession().then(function (res) {
    render(res.data.session ? res.data.session.user : null);
  });
  window.togyuSupabase.auth.onAuthStateChange(function (_event, session) {
    render(session ? session.user : null);
  });
})();
