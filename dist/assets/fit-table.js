/* プログラム・結果ページの表：各行をセルの実幅に合わせて1行に収める。
   文字幅の事前見積もりではなく、表示された文字の実測幅（scrollWidth）で
   フォントサイズを縮小するので、端末やフォントが違ってもはみ出さない。
   戦績・牛主の行は8px未満まで小さくしないと収まらない場合に2行折り返しを
   許容する（ゆぴの指定）。地区・番付・対戦タイム等も、極端に長い表記
   （スペシャルマッチ等）は7px未満まで小さくするより折り返す方が読めるため
   同様に折り返す。牛名だけは必ず1行に収める。 */
(function () {
  "use strict";

  function fitLine(el) {
    var min = parseFloat(el.getAttribute("data-fit-min") || "8");
    var isSub = el.classList.contains("cell-sub");

    /* 前回の調整をリセットしてから測り直す（画面回転・リサイズ対応） */
    el.style.fontSize = "";
    el.classList.remove("fit-wrap");
    if (isSub) {
      /* 見積もりで折り返し判定されていた行も、まず1行で実測する */
      el.classList.add("fit-nowrap");
    }

    var base = parseFloat(window.getComputedStyle(el).fontSize);
    var avail = el.clientWidth;
    if (!base || avail <= 0) return;

    var width = el.scrollWidth;
    if (width <= avail) return;

    /* 実測幅に比例して縮小（端数・字間の誤差用に2%の余裕） */
    var size = base * (avail / width) * 0.98;

    var isBull = el.classList.contains("bull-name");
    var wrapBelow = isSub ? min : 7;
    if (!isBull && size < wrapBelow) {
      /* 極端に小さくなる行だけ折り返す（枠からはみ出さない） */
      el.classList.remove("fit-nowrap");
      el.classList.add("fit-wrap");
      el.style.fontSize = Math.max(min, 8.6) + "px";
      return;
    }

    /* 牛名は必ず1行に収める（極端に長い名前でも下限5.5pxで収める） */
    size = Math.max(size, 5.5);
    el.style.fontSize = size.toFixed(2) + "px";

    /* 字間等の影響でまだはみ出す場合はもう一度だけ詰める */
    if (el.scrollWidth > avail && size > 5.5) {
      size = Math.max(5.5, size * (avail / el.scrollWidth) * 0.98);
      el.style.fontSize = size.toFixed(2) + "px";
    }
  }

  function fitAll() {
    var lines = document.querySelectorAll(".program-table .fit-line");
    for (var i = 0; i < lines.length; i++) fitLine(lines[i]);
  }

  var timer = null;
  function schedule() {
    if (timer) window.clearTimeout(timer);
    timer = window.setTimeout(fitAll, 60);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", fitAll);
  } else {
    fitAll();
  }
  window.addEventListener("load", fitAll);
  window.addEventListener("resize", schedule);
  window.addEventListener("orientationchange", schedule);
  if (document.fonts && document.fonts.ready) {
    document.fonts.ready.then(fitAll);
  }
})();
