// 通常モード／ナイトモード切り替え（選択は localStorage に保存）
// 通常モード＝明るい配色、ナイトモード＝暗い配色（B案「写真主役」）。
// 既定はナイトモード。ボタンには「今のモード」をアイコン＋名前で表示する
// （切り替え先の名前を出すと逆に見えるため、ゆぴ指摘 2026-12-12）。
(function () {
  var KEY = "togyu-theme";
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
        light
          ? "今は通常モード（明るい表示）。タップでナイトモードに切り替える"
          : "今はナイトモード（暗い表示）。タップで通常モードに切り替える");
      btn.setAttribute("aria-pressed", light ? "false" : "true");
    });
  }
  document.querySelectorAll("[data-theme-toggle]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var next = current() === "light" ? "night" : "light";
      document.documentElement.dataset.theme = next;
      try { localStorage.setItem(KEY, next); } catch (e) {}
      render();
    });
  });
  render();
})();
