/* プログラム・結果ページの表：各行をセルの実幅に合わせて収める。
   文字幅の事前見積もりではなく、表示された文字の実測幅で判定するので、
   端末やフォントが違ってもはみ出さない。
   実測は Range の矩形幅で行う。中央揃えの行では scrollWidth が左方向への
   はみ出しを数えず実幅より小さく出るため、scrollWidth では縮小が足りず
   折り返し・はみ出しが残っていた（2026-12-11 実機指摘で判明）。

   戦績・牛主の行（ゆぴ指定）：
   - 短くて1行に収まるものはそのまま1行（少しだけ縮めるのは可）
   - 長いものは無理に小さくせず、戦績と牛主の境目で改行する
     （1行目：戦績表記、2行目：（牛主：○○））
   - 牛主名の途中で折り返さない。牛主行自体が極端に長い場合だけ、
     空白や「・」の位置でさらに改行する
   地区・番付・対戦タイム等は data-fit-min まで縮めて1行に収め、
   それでも無理な極端に長い表記だけ折り返す。牛名は必ず1行。 */
(function () {
  "use strict";

  /* 行の真の文字幅（中央揃えでも左右のはみ出し込みで測れる）。
     改行する行は一番長い行の幅を返す。 */
  function textWidth(el) {
    var range = document.createRange();
    range.selectNodeContents(el);
    var rects = range.getClientRects();
    var width = 0;
    for (var i = 0; i < rects.length; i++) {
      if (rects[i].width > width) width = rects[i].width;
    }
    return width;
  }

  /* 現在のサイズから、1行（または改行後の各行）が収まるサイズを求める。
     収まっていれば現在のサイズを返す。 */
  function requiredSize(el, size, avail) {
    var width = textWidth(el);
    if (width <= avail) return size;
    return size * (avail / width) * 0.99;
  }

  /* サイズを設定し、字間等の誤差でまだはみ出す場合は数回だけ詰める */
  function applySize(el, size, avail, floor) {
    for (var i = 0; i < 4; i++) {
      size = Math.max(size, floor);
      el.style.fontSize = size.toFixed(2) + "px";
      var width = textWidth(el);
      if (width <= avail || size <= floor) return size;
      size = size * (avail / width) * 0.99;
    }
    return size;
  }

  /* 牛主行が極端に長い場合、空白や「・」の位置で改行する（名前の途中では切らない） */
  function splitOwner(owner) {
    var text = owner.textContent;
    var best = -1;
    for (var i = 0; i < text.length; i++) {
      var ch = text.charAt(i);
      if (ch !== " " && ch !== "・" && ch !== "･") continue;
      var ratio = (i + 1) / text.length;
      if (ratio < 0.3 || ratio > 0.75) continue;
      if (best < 0 || Math.abs(ratio - 0.5) < Math.abs((best + 1) / text.length - 0.5)) {
        best = i;
      }
    }
    if (best < 0) return false;
    if (!owner.getAttribute("data-orig")) {
      owner.setAttribute("data-orig", text);
    }
    owner.textContent = "";
    owner.appendChild(document.createTextNode(text.slice(0, best + 1).trim()));
    owner.appendChild(document.createElement("br"));
    owner.appendChild(document.createTextNode(text.slice(best + 1).trim()));
    return true;
  }

  function fitSub(el, base, avail, min) {
    var required = requiredSize(el, base, avail);
    if (required >= base) return; /* そのまま1行 */
    if (required >= min) {
      /* 少し縮めれば読める大きさで1行に収まる */
      applySize(el, required, avail, min - 0.2);
      return;
    }
    var owner = el.querySelector(".owner");
    if (owner) {
      /* 長い行は押し込まず、戦績と牛主の境目で改行する */
      el.classList.add("break-owner");
      required = requiredSize(el, base, avail);
      if (required >= base) return;
      if (required >= 7) {
        applySize(el, required, avail, 7);
        return;
      }
      /* 牛主行自体が極端に長い場合だけ、区切りの位置でさらに改行する */
      if (splitOwner(owner)) {
        required = requiredSize(el, base, avail);
        applySize(el, Math.min(base, required), avail, 6.5);
        return;
      }
      applySize(el, required, avail, 6.5);
      return;
    }
    /* 牛主が無い長い行（戦績＋元名等）は縮めて1行に収める */
    if (required >= 7) {
      applySize(el, required, avail, 7);
    } else {
      el.classList.remove("fit-nowrap");
      el.classList.add("fit-wrap");
      el.style.fontSize = "8.6px";
    }
  }

  function fitLine(el) {
    var min = parseFloat(el.getAttribute("data-fit-min") || "7");
    var isSub = el.classList.contains("cell-sub");
    var isBull = el.classList.contains("bull-name");

    /* 前回の調整をリセットしてから測り直す（画面回転・リサイズ対応） */
    el.style.fontSize = "";
    el.classList.remove("fit-wrap");
    if (isSub) {
      el.classList.remove("break-owner");
      el.classList.add("fit-nowrap");
      var owner = el.querySelector(".owner");
      if (owner && owner.getAttribute("data-orig")) {
        owner.textContent = owner.getAttribute("data-orig");
      }
    }

    var base = parseFloat(window.getComputedStyle(el).fontSize);
    /* セルの中身の幅（端数誤差用に0.5px引く） */
    var avail = el.getBoundingClientRect().width - 0.5;
    if (!base || avail <= 0) return;

    if (isSub) {
      fitSub(el, base, avail, min);
      return;
    }

    var required = requiredSize(el, base, avail);
    if (required >= base) return;
    if (!isBull && required < min) {
      /* 極端に小さくなる行だけ折り返す（枠からはみ出さない） */
      el.classList.remove("fit-nowrap");
      el.classList.add("fit-wrap");
      el.style.fontSize = Math.max(min, 8.6) + "px";
      return;
    }
    /* 牛名は必ず1行に収める（極端に長い名前でも下限5.5pxで収める） */
    applySize(el, required, avail, 5.5);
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

  /* スクリプトは body 末尾にあるので、表は既に読めている。
     描画前に一度収めて、折り返した状態が見える時間をなくす。 */
  fitAll();
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", fitAll);
  }
  window.addEventListener("load", fitAll);
  window.addEventListener("resize", schedule);
  window.addEventListener("orientationchange", schedule);
  if (document.fonts && document.fonts.ready) {
    document.fonts.ready.then(fitAll);
  }
})();
