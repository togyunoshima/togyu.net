// 有料会員向けページ（AI予想・ELOランキング等）のチラ見せゲート。
//
// assets/billing-config.js の TOGYU_BILLING_ENABLED が false の間は何もしない
// （今まで通り誰でも全部見られる）。true のときは、ログイン済みで
// profiles.plan が paid の人だけ全部表示し、未会員・無料会員には
// 冒頭（ヒーロー＋説明）だけ見せて、それより下はぼかし＋登録誘導にする
// （2026-12-12 ゆぴ指定）。
//
// 判定が終わるまではチラ見せ状態を初期表示にする（有料と分かったら解除）。
// このスクリプトは head で読み込まれるので、まず html にクラスを付けて
// 本文が一瞬読めてしまうのを防ぎ、DOM 構築後にぼかし部分を包んで
// 高さを切り詰め、誘導ボタンを重ねる。
//
// 注意: これは静的HTMLなので、内容自体はページのソースに含まれている。
// 完全な秘匿ではなく「普通に見に来た人には続きを見せない」ためのゲート。
// 本当に秘匿が必要なデータは、将来サーバー側（Edge Function 等）で
// 配信する形にする必要がある。
(function () {
  if (!window.TOGYU_BILLING_ENABLED) return;

  var decidedPaid = false;
  document.documentElement.classList.add("paid-teaser-pending");

  function wrapTeaser() {
    if (decidedPaid || document.getElementById("paid-teaser-wrap")) return;
    var main = document.querySelector("main");
    if (!main) return;
    var children = Array.prototype.slice.call(main.children);
    // チラ見せの境界：説明ボックス（.ai-accuracy）まで見せる。
    // 無ければヒーローまで、それも無ければ最初の要素まで。
    var cut = -1;
    children.forEach(function (el, i) {
      if (cut === -1 && el.classList.contains("ai-accuracy")) cut = i;
    });
    if (cut === -1) {
      children.forEach(function (el, i) {
        if (cut === -1 && el.classList.contains("hero")) cut = i;
      });
    }
    if (cut === -1) cut = 0;
    var rest = children.slice(cut + 1).filter(function (el) {
      return el.tagName !== "SCRIPT";
    });
    if (!rest.length) return;

    var wrap = document.createElement("div");
    wrap.id = "paid-teaser-wrap";
    wrap.className = "paid-teaser-wrap";
    var blur = document.createElement("div");
    blur.className = "paid-teaser-blur";
    blur.setAttribute("aria-hidden", "true");
    var cta = document.createElement("div");
    cta.className = "paid-teaser-cta";
    cta.innerHTML =
      '<p class="paid-teaser-cta-title">続きは有料会員で見られます</p>' +
      '<p class="paid-teaser-cta-note">月額400円、最初の1ヶ月は無料です。</p>' +
      '<a class="paid-teaser-btn" id="paid-teaser-btn" href="member.html">' +
      "有料会員に登録する（最初の1ヶ月無料）</a>";

    main.insertBefore(wrap, rest[0]);
    rest.forEach(function (el) { blur.appendChild(el); });
    wrap.appendChild(blur);
    wrap.appendChild(cta);
  }

  function allow() {
    decidedPaid = true;
    document.documentElement.classList.remove("paid-teaser-pending");
    var wrap = document.getElementById("paid-teaser-wrap");
    if (wrap && wrap.parentNode) {
      var blur = wrap.querySelector(".paid-teaser-blur");
      if (blur) {
        while (blur.firstChild) {
          wrap.parentNode.insertBefore(blur.firstChild, wrap);
        }
      }
      wrap.parentNode.removeChild(wrap);
    }
  }

  function deny(user) {
    // チラ見せ状態のまま、誘導ボタンの行き先だけ会員状態に合わせる。
    function adjust() {
      wrapTeaser();
      var btn = document.getElementById("paid-teaser-btn");
      if (btn && user) btn.href = "member.html#upgrade";
    }
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", adjust);
    } else {
      adjust();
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
    document.addEventListener("DOMContentLoaded", function () {
      wrapTeaser();
      check();
    });
  } else {
    wrapTeaser();
    check();
  }
})();
