// 通常モード／ナイトモード切り替え（選択は localStorage に保存）
// 既定はナイトモード（B案「写真主役」の暗色）。通常モードは明るい配色。
(function () {
  var KEY = "togyu-theme";
  function current() {
    return document.documentElement.dataset.theme === "light"
      ? "light" : "night";
  }
  function render() {
    var label = current() === "light" ? "ナイトモード" : "通常モード";
    document.querySelectorAll("[data-theme-toggle]").forEach(function (btn) {
      btn.textContent = label;
      btn.setAttribute("aria-pressed", current() === "light" ? "true" : "false");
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
