// 通常モード／ナイトモード切り替え（選択は localStorage に保存）
// 通常モード＝明るい配色、ナイトモード＝暗い配色（B案「写真主役」）。
// 既定はナイトモード。ボタンには「今のモード」をアイコン＋名前で表示する
// （切り替え先の名前を出すと逆に見えるため、ゆぴ指摘 2026-12-12）。
// アイコンはドラッグで好きな位置へ移動でき、位置も保存する
// （ゆぴ指定 2026-12-12）。タップ＝切替、ドラッグ＝移動。
(function () {
  var KEY = "togyu-theme";
  var POS_KEY = "togyu-theme-fab-pos";
  function current() {
    return document.documentElement.dataset.theme === "light"
      ? "light" : "night";
  }
  function render() {
    var light = current() === "light";
    document.querySelectorAll("[data-theme-toggle]").forEach(function (btn) {
      var icon = btn.querySelector(".theme-toggle-icon, .theme-fab-icon");
      var label = btn.querySelector(".theme-toggle-label, .theme-fab-label");
      if (icon) icon.textContent = light ? "☀️" : "🌙";
      if (label) label.textContent = light ? "通常" : "ナイト";
      btn.setAttribute(
        "aria-label",
        (light
          ? "今は通常モード（明るい表示）。タップでナイトモードに切り替える"
          : "今はナイトモード（暗い表示）。タップで通常モードに切り替える")
        + "。ドラッグで移動できます");
      btn.setAttribute("aria-pressed", light ? "false" : "true");
    });
  }

  // --- ドラッグ移動（タップ切替と両立） ---
  function clampPos(btn, x, y) {
    var w = btn.offsetWidth, h = btn.offsetHeight;
    return {
      x: Math.max(4, Math.min(x, window.innerWidth - w - 4)),
      y: Math.max(4, Math.min(y, window.innerHeight - h - 4))
    };
  }
  function applyPos(btn, x, y) {
    var p = clampPos(btn, x, y);
    btn.style.left = p.x + "px";
    btn.style.top = p.y + "px";
    btn.style.right = "auto";
    return p;
  }
  function setupDrag(btn) {
    // 保存済みの位置を復元（画面内に収まるよう補正）
    try {
      var saved = JSON.parse(localStorage.getItem(POS_KEY) || "null");
      if (saved && typeof saved.x === "number" && typeof saved.y === "number") {
        applyPos(btn, saved.x, saved.y);
      }
    } catch (e) {}

    var startX = 0, startY = 0, origX = 0, origY = 0;
    var dragging = false, moved = false, pointerId = null;

    btn.addEventListener("pointerdown", function (ev) {
      if (ev.button !== undefined && ev.button !== 0) return;
      var rect = btn.getBoundingClientRect();
      startX = ev.clientX; startY = ev.clientY;
      origX = rect.left; origY = rect.top;
      dragging = true; moved = false; pointerId = ev.pointerId;
      try { btn.setPointerCapture(pointerId); } catch (e) {}
    });
    btn.addEventListener("pointermove", function (ev) {
      if (!dragging || ev.pointerId !== pointerId) return;
      var dx = ev.clientX - startX, dy = ev.clientY - startY;
      if (!moved && Math.abs(dx) < 6 && Math.abs(dy) < 6) return;
      moved = true;
      btn.classList.add("theme-fab-dragging");
      applyPos(btn, origX + dx, origY + dy);
      ev.preventDefault();
    });
    function endDrag(ev) {
      if (!dragging || ev.pointerId !== pointerId) return;
      dragging = false;
      btn.classList.remove("theme-fab-dragging");
      if (moved) {
        // ドラッグ直後の click でモードが切り替わらないようにする
        btn.dataset.justDragged = "1";
        setTimeout(function () { delete btn.dataset.justDragged; }, 350);
        var rect = btn.getBoundingClientRect();
        try {
          localStorage.setItem(POS_KEY,
            JSON.stringify({ x: rect.left, y: rect.top }));
        } catch (e) {}
      }
      moved = false; pointerId = null;
    }
    btn.addEventListener("pointerup", endDrag);
    btn.addEventListener("pointercancel", endDrag);

    // 画面回転・リサイズで画面外に出たら戻す
    window.addEventListener("resize", function () {
      if (btn.style.left) {
        var rect = btn.getBoundingClientRect();
        applyPos(btn, rect.left, rect.top);
      }
    });
  }

  document.querySelectorAll("[data-theme-toggle]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      if (btn.dataset.justDragged) return;
      var next = current() === "light" ? "night" : "light";
      document.documentElement.dataset.theme = next;
      try { localStorage.setItem(KEY, next); } catch (e) {}
      render();
    });
    if (btn.classList.contains("theme-fab")) setupDrag(btn);
  });
  render();
})();
