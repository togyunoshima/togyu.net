// 広告表示（未会員・無料会員だけ。有料会員＝無料招待含む plan="paid" には出さない）
// 判定が終わるまで枠は hidden のまま。有料会員に一瞬でも出ない形にする。
// fam8タグは確認連絡後にここへ追加する（今はAmazonアソシエイトのリンクだけ）。
// 4商品を1か所に固めず、長いページでは中ほどに2つ・下部に2つへ散らす。
// 短いページは下部に2つだけ。組み合わせはページごとに回して、
// 同じ並びばかりにならないようにする（ゆぴ指定 2027-01-01「うまくちらばらせて」）。
(function () {
  var bottom = document.querySelector(".js-ads");
  if (!bottom) return;
  var path = window.location.pathname || "/";
  // 管理・ログイン・会員登録・決済・規約まわりには出さない
  if (/(^|\/)(admin|login|member|paid-plan|mypage)\.html$/.test(path)) return;
  if (/\/(privacy-policy|terms|tokushoho)\//.test(path)) return;

  var PRODUCTS = [
    { name: "防犯・見守りカメラ（2台セット）", url: "https://link.amazon/B0154VSrq" },
    { name: "牛薬浴ボトル 手持ち噴霧器 600ML", url: "https://link.amazon/B0bRW153M" },
    { name: "コンパル 軽量角型スコップ アルミ雪スコ", url: "https://link.amazon/B0avks5oL" },
    { name: "牛の毛掻き工具（かゆみブラシ）", url: "https://link.amazon/B05fy6AKU" }
  ];

  // ページごとに開始位置をずらす
  var hash = 0;
  for (var i = 0; i < path.length; i++) hash = (hash * 31 + path.charCodeAt(i)) >>> 0;
  var offset = hash % PRODUCTS.length;
  var ordered = PRODUCTS.slice(offset).concat(PRODUCTS.slice(0, offset));

  function cardsHtml(products, withNote) {
    var html = '<p class="ads-label">広告</p><div class="ads-grid">';
    products.forEach(function (p) {
      html += '<a class="ads-card" href="' + p.url + '" target="_blank" ' +
        'rel="nofollow sponsored noopener">' + p.name +
        '<span class="ads-card-site">Amazonで見る</span></a>';
    });
    html += "</div>";
    if (withNote) {
      html += '<p class="ads-note">Amazonのアソシエイトとして、当サイトは適格販売により収入を得ています。</p>';
    }
    return html;
  }

  // 中ほどの差し込み先：main直下の見出し／ブロックで、ページの真ん中あたり。
  // 表や投票カードの中には入れず、レイアウトを崩さない場所だけ選ぶ。
  function midAnchor() {
    var main = bottom.parentNode;
    if (!main) return null;
    var total = main.scrollHeight || 0;
    if (total < 1800) return null; // 短いページは下部だけ
    var best = null, bestDiff = Infinity;
    for (var j = 0; j < main.children.length; j++) {
      var el = main.children[j];
      if (el === bottom || el.hidden) continue;
      var tag = el.tagName;
      if (tag !== "H2" && tag !== "SECTION" && tag !== "DIV") continue;
      if (/(^|\s)(site-header-photo|pc-logo|menu|account|breadcrumb|hero)(\s|$)/.test(el.className || "")) continue;
      var top = el.offsetTop || 0;
      if (top < 650 || top > total - 650) continue;
      var diff = Math.abs(top - total * 0.45);
      if (diff < bestDiff) { bestDiff = diff; best = el; }
    }
    return best;
  }

  function show() {
    if (!bottom.hidden) return;
    var anchor = midAnchor();
    if (anchor) {
      var mid = document.createElement("section");
      mid.className = "ads-box ads-box-mid";
      mid.setAttribute("aria-label", "広告");
      mid.innerHTML = cardsHtml(ordered.slice(0, 2), false);
      anchor.parentNode.insertBefore(mid, anchor);
      bottom.innerHTML = cardsHtml(ordered.slice(2), true);
    } else {
      bottom.innerHTML = cardsHtml(ordered.slice(0, 2), true);
    }
    bottom.hidden = false;
  }

  if (!window.togyuSupabase) { show(); return; }
  var sb = window.togyuSupabase;
  sb.auth.getSession().then(function (res) {
    var user = res.data.session ? res.data.session.user : null;
    if (!user) { show(); return; }
    return sb.from("profiles").select("plan").eq("id", user.id).single()
      .then(function (r) {
        // plan が読めない時は、有料会員に出してしまわないよう出さない
        if (r.data && r.data.plan !== "paid") show();
      }, function () {});
  }).then(function () {}, function () {});
})();
