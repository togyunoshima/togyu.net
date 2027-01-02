/* ELO速報差し込み（ゆぴ指定 2026-12-30）。
   結果入力されたら、戦歴ページと同じ速さでELOも自動で変える。
   Supabase live_results を直接読み、静的HTML（自動更新の再生成＋
   Pages公開待ち）にまだ入っていない試合だけを、build.py と同じ
   計算（初期1500・K=32・不戦勝は勝ち側K=16）でレーティングへ
   反映する。既に静的HTMLへ入っている試合は vote-meta の winner で
   見分けて二重に足さない。自動更新で再生成されれば静的側の値が
   正となり、この差し込みは対象が無くなって自然に止まる。 */
(function () {
  "use strict";
  var meta = window.TOGYU_VOTE_META || { matches: [] };
  var byKey = {};
  (meta.matches || []).forEach(function (m) { byKey[m.match_key] = m; });
  var applied = {};
  var state = {}; /* id -> {r,w,l,d,s,recent,name} */

  function keyOf(id, name) { return id ? String(id) : "name:" + name; }
  function ensure(id, name) {
    var k = keyOf(id, name);
    if (!state[k]) {
      state[k] = { id: id ? String(id) : "", name: name || "",
                   r: 1500, w: 0, l: 0, d: 0, s: 0, recent: "",
                   known: false };
    }
    if (name && !state[k].name) state[k].name = name;
    return state[k];
  }
  function seed(id, name, r, w, l, d, s, recent) {
    var st = ensure(id, name);
    if (st.known) return st;
    if (r != null && !isNaN(r)) st.r = r;
    if (w != null) { st.w = w; st.l = l; st.d = d; }
    if (s != null) st.s = s;
    if (recent) st.recent = recent;
    st.known = true;
    return st;
  }
  function parseRecord(text) {
    var m = String(text || "").match(/(\d+)勝(\d+)敗(\d+)分/);
    return m ? [+m[1], +m[2], +m[3]] : null;
  }
  /* AI予想は対戦前のまま固定する（ゆぴ指定 2027-01-02）。
     大会当日以降のカードは、結果が入っても速報差し込みで
     予想し直さない。未来の大会のカードだけ、直近の結果を
     反映した対戦前の予想に更新する。 */
  function todayJst() {
    var now = new Date(Date.now() + 9 * 60 * 60 * 1000);
    return now.getUTCFullYear() + "-" +
      ("0" + (now.getUTCMonth() + 1)).slice(-2) + "-" +
      ("0" + now.getUTCDate()).slice(-2);
  }
  function isFrozenAiCard(card) {
    if (card.hasAttribute("data-ai-past")) return true;
    var date = card.getAttribute("data-ai-date") || "";
    if (!date) {
      var sec = card.closest ? card.closest(".ai-tournament") : null;
      var btn = sec ? document.querySelector(
        '.vote-date-btn[data-target="' + sec.id + '"]') : null;
      var label = btn ? (btn.getAttribute("aria-label") || "") : "";
      var m = label.match(/(\d+)年(\d+)月(\d+)日/);
      if (m) {
        date = m[1] + "-" + ("0" + m[2]).slice(-2) + "-" +
          ("0" + m[3]).slice(-2);
      }
    }
    return !!date && date <= todayJst();
  }
  function parseRating(text) {
    var m = String(text || "").match(/レーティング\s*(\d+)/);
    return m ? +m[1] : null;
  }
  function idFromHref(href, re) {
    var m = String(href || "").match(re);
    return m ? m[1] : "";
  }

  /* ページ内の静的データから現在のレーティング・通算を種にする */
  function seedFromPage() {
    ["MOSHI", "GRAPH", "AISHOU"].forEach(function (name) {
      var data = window[name];
      if (!data || !data.bulls) return;
      data.bulls.forEach(function (b) {
        seed(b.i, b.n, b.r, b.w, b.l, b.d, b.s, b.recent || "");
      });
    });
    document.querySelectorAll(".elo-row").forEach(function (row) {
      var id = idFromHref(row.getAttribute("href"), /bull=(\d+)/);
      var nameEl = row.querySelector(".elo-main strong");
      var small = row.querySelector(".elo-main small");
      var rec = parseRecord(small ? small.textContent : "");
      var ratingEl = row.querySelector(".elo-rating");
      var streakEl = row.querySelector(".elo-streak");
      var streak = streakEl
        ? parseInt(streakEl.textContent, 10) || 0 : 0;
      if (id) seed(id, nameEl ? nameEl.textContent : "",
                   ratingEl ? +ratingEl.textContent : null,
                   rec ? rec[0] : null, rec ? rec[1] : null,
                   rec ? rec[2] : null, streak, "");
    });
    document.querySelectorAll(".ai-card").forEach(function (card) {
      if (isFrozenAiCard(card)) return;
      card.querySelectorAll(".ai-side").forEach(function (side) {
      var link = side.querySelector(".ai-name a");
      var nameEl = side.querySelector(".ai-name");
      var recEl = side.querySelector(".ai-record");
      var id = link ? idFromHref(link.getAttribute("href"),
                                 /bulls\/(\d+)\.html/) : "";
      var rec = parseRecord(recEl ? recEl.textContent : "");
      seed(id, nameEl ? nameEl.textContent.trim() : "",
           parseRating(recEl ? recEl.textContent : ""),
           rec ? rec[0] : null, rec ? rec[1] : null,
           rec ? rec[2] : null, null, "");
      });
    });
    document.querySelectorAll(".cmp-card").forEach(function (card) {
      var sides = card.querySelectorAll(".cmp-name-side");
      var rows = card.querySelectorAll(".cmp-table tbody tr");
      var vals = {};
      rows.forEach(function (tr) {
        var label = tr.cells[0].textContent.trim();
        vals[label] = [tr.cells[1].textContent.trim(),
                       tr.cells[2].textContent.trim()];
      });
      [0, 1].forEach(function (i) {
        var side = sides[i];
        if (!side) return;
        var link = side.querySelector("a");
        var nameEl = side.querySelector(".ai-name");
        var id = link ? idFromHref(link.getAttribute("href"),
                                   /bulls\/(\d+)\.html/) : "";
        var rec = parseRecord((vals["通算成績"] || [])[i]);
        var recentMarks = (vals["直近3試合"] || [])[i] || "";
        var recent = recentMarks.replace(/○/g, "勝")
          .replace(/✕/g, "敗").replace(/△/g, "分");
        if (/^[勝敗分]+$/.test(recent)) {
          var streak = 0;
          for (var j = recent.length - 1; j >= 0; j--) {
            if (recent[j] === "勝") streak++; else break;
          }
          seed(id, nameEl ? nameEl.textContent.trim() : "",
               parseInt((vals["レーティング"] || [])[i], 10) || null,
               rec ? rec[0] : null, rec ? rec[1] : null,
               rec ? rec[2] : null, streak, recent);
        } else {
          seed(id, nameEl ? nameEl.textContent.trim() : "",
               parseInt((vals["レーティング"] || [])[i], 10) || null,
               rec ? rec[0] : null, rec ? rec[1] : null,
               rec ? rec[2] : null, null, "");
        }
      });
    });
  }

  function jpDate(iso) {
    var p = String(iso || "").split("-");
    return p.length === 3
      ? +p[0] + "年" + +p[1] + "月" + +p[2] + "日" : iso;
  }
  function fmtTime(t) {
    t = String(t || "").trim();
    var m = t.match(/^(\d+)[:：](\d{1,2})$/);
    return m ? m[1] + "分" + ("0" + m[2]).slice(-2) + "秒" : t;
  }
  function recordText(st) {
    return st.w + "勝" + st.l + "敗" + st.d + "分";
  }

  /* 速報1試合分を state へ反映し、表示更新用の情報を返す */
  function applyMatch(m, live) {
    var east = seed(m.east_id, m.east, null, null, null, null, null, "");
    var west = seed(m.west_id, m.west, null, null, null, null, null, "");
    var preEast = east.r, preWest = west.r;
    var score = live.winner === "east" ? 1
      : live.winner === "west" ? 0 : 0.5;
    var pa = 1 / (1 + Math.pow(10, -(preEast - preWest) / 400));
    var forfeit = String(live.time_text || "").trim() === "不戦勝";
    var ke = 32, kw = 32;
    if (forfeit && score > 0.5) ke = 16;
    if (forfeit && score < 0.5) kw = 16;
    east.r = preEast + ke * (score - pa);
    west.r = preWest + kw * ((1 - score) - (1 - pa));
    [[east, score], [west, 1 - score]].forEach(function (pair) {
      var st = pair[0], sc = pair[1];
      var mark = sc === 1 ? "勝" : sc === 0 ? "敗" : "分";
      if (mark === "勝") { st.w++; st.s++; }
      else if (mark === "敗") { st.l++; st.s = 0; }
      else { st.d++; st.s = 0; }
      st.recent = (st.recent + mark).slice(-3);
    });
    return { m: m, live: live, east: east, west: west,
             preEast: preEast, preWest: preWest };
  }

  function updateDataArrays(updates) {
    ["MOSHI", "GRAPH", "AISHOU"].forEach(function (name) {
      var data = window[name];
      if (!data || !data.bulls) return;
      data.bulls.forEach(function (b) {
        var st = state[String(b.i)];
        if (!st) return;
        b.r = Math.round(st.r); b.w = st.w; b.l = st.l; b.d = st.d;
        b.g = st.w + st.l + st.d; b.s = st.s;
        if (b.recent != null) b.recent = st.recent;
      });
    });
    updates.forEach(function (u) {
      var m = u.m, time = fmtTime(u.live.time_text);
      if (window.GRAPH && window.GRAPH.bulls) {
        [[u.east, u.west, m.west, m.west_id],
         [u.west, u.east, m.east, m.east_id]].forEach(function (p) {
          var b = window.GRAPH.bulls.filter(function (x) {
            return String(x.i) === p[0].id;
          })[0];
          if (!b || !b.pts) return;
          var mark = u.live.winner === "draw" ? "分"
            : (u.live.winner === "east") === (p[0] === u.east)
              ? "勝" : "敗";
          b.pts.push([jpDate(m.date), mark, p[2], p[3] || "",
                      time, m.place || "", Math.round(p[0].r)]);
        });
      }
      if (window.MOSHI && window.MOSHI.pairs &&
          m.east_id && m.west_id) {
        window.MOSHI.pairs.push([
          String(m.east_id), String(m.west_id),
          u.live.winner === "draw" ? "引き分け"
            : u.live.winner === "east" ? "A" : "B",
          jpDate(m.date), time]);
      }
      if (window.AISHOU && window.AISHOU.bulls) {
        window.AISHOU.bulls.forEach(function (b) {
          (b.opps || []).forEach(function (o) {
            var st = o.i ? state[String(o.i)] : null;
            if (st) { o.r = Math.round(st.r); o.rec = recordText(st); }
          });
        });
        [[u.east, u.west, m.west, m.west_id, u.preEast, u.preWest],
         [u.west, u.east, m.east, m.east_id, u.preWest, u.preEast]
        ].forEach(function (p) {
          var b = window.AISHOU.bulls.filter(function (x) {
            return String(x.i) === p[0].id;
          })[0];
          if (!b) return;
          var mark = u.live.winner === "draw" ? "分"
            : (u.live.winner === "east") === (p[0] === u.east)
              ? "勝" : "敗";
          var o = (b.opps || []).filter(function (x) {
            return p[3] ? String(x.i) === String(p[3])
                        : x.n === p[2];
          })[0];
          if (!o) {
            o = { i: p[3] ? String(p[3]) : "", n: p[2],
                  r: Math.round(p[1].r), rec: recordText(p[1]),
                  w: 0, l: 0, d: 0, ms: [], last: "" };
            b.opps.push(o);
          }
          o[mark === "勝" ? "w" : mark === "敗" ? "l" : "d"]++;
          o.ms.push([jpDate(m.date), mark, time, m.place || "",
                     Math.round(p[4]), Math.round(p[5]), m.date]);
          if (m.date > o.last) o.last = m.date;
        });
      }
    });
  }

  function updateEloRanking() {
    var list = document.getElementById("elo-list");
    if (!list) return;
    var rows = Array.prototype.slice.call(
      list.querySelectorAll(".elo-row"));
    rows.forEach(function (row) {
      var id = idFromHref(row.getAttribute("href"), /bull=(\d+)/);
      var st = state[id];
      if (!st) return;
      var ratingEl = row.querySelector(".elo-rating");
      if (ratingEl) ratingEl.textContent = Math.round(st.r);
      var small = row.querySelector(".elo-main small");
      if (small) {
        small.textContent = recordText(st) + "・" +
          (st.w + st.l + st.d) + "試合";
      }
      var streakEl = row.querySelector(".elo-streak");
      if (st.s >= 3) {
        if (!streakEl) {
          streakEl = document.createElement("span");
          streakEl.className = "elo-streak";
          row.insertBefore(streakEl, ratingEl);
        }
        streakEl.textContent = st.s + "連勝中";
      } else if (streakEl) {
        streakEl.remove();
      }
      row._liveRating = st.r;
    });
    rows.sort(function (a, b) {
      var ra = a._liveRating != null ? a._liveRating
        : parseFloat((a.querySelector(".elo-rating") || {}).textContent) || 0;
      var rb = b._liveRating != null ? b._liveRating
        : parseFloat((b.querySelector(".elo-rating") || {}).textContent) || 0;
      return rb - ra;
    });
    rows.forEach(function (row, i) {
      var rank = row.querySelector(".elo-rank");
      if (rank) rank.textContent = i + 1;
      list.appendChild(row);
    });
  }

  function sideState(side) {
    var link = side.querySelector(".ai-name a, a");
    var nameEl = side.querySelector(".ai-name");
    var id = link ? idFromHref(link.getAttribute("href"),
                               /bulls\/(\d+)\.html/) : "";
    var name = nameEl ? nameEl.textContent.trim() : "";
    return state[keyOf(id, name)] || null;
  }

  function updateAiCards() {
    document.querySelectorAll(".ai-card").forEach(function (card) {
      if (card.classList.contains("cmp-card") ||
          card.classList.contains("graph-card")) return;
      if (isFrozenAiCard(card)) return;
      var sides = card.querySelectorAll(".ai-grid .ai-side");
      if (sides.length !== 2) return;
      var sts = [sideState(sides[0]), sideState(sides[1])];
      if (!sts[0] && !sts[1]) return;
      sides.forEach(function (side, i) {
        var st = sts[i];
        if (!st) return;
        var recEl = side.querySelector(".ai-record");
        if (recEl) {
          recEl.textContent = recordText(st) + "・レーティング" +
            Math.round(st.r);
        }
      });
      if (!sts[0] || !sts[1]) return;
      var text = card.textContent;
      var wm = text.match(/計量(?:では|は)[^\d]*(\d+)kg[、,][^\d]*(\d+)kg/);
      var weightDiff = wm ? (+wm[1] - +wm[2]) : 0;
      var p = 1 / (1 + Math.pow(
        10, -((sts[0].r - sts[1].r) + weightDiff) / 400));
      var isSim = !!card.querySelector(".sim-count");
      var pctEast = isSim ? Math.round(p * 1000) / 10
                          : Math.round(p * 100);
      var pctWest = Math.round((100 - pctEast) * 10) / 10;
      if (!isSim) pctWest = 100 - pctEast;
      [pctEast, pctWest].forEach(function (pct, i) {
        var pctEl = sides[i].querySelector(".ai-pct");
        if (pctEl) {
          pctEl.innerHTML = (isSim ? pct.toFixed(1) : pct) +
            "<small>%</small>";
        }
        sides[i].classList.toggle("ai-fav", pct > 50);
      });
      var bar = card.querySelector(".ai-bar-east");
      if (bar) bar.style.width = pctEast + "%";
      var verdict = card.querySelector(".ai-verdict");
      if (verdict) {
        var prefix = verdict.textContent.split("：")[0] + "：";
        var fav = pctEast > pctWest ? sts[0].name + " 有利"
          : pctWest > pctEast ? sts[1].name + " 有利" : "五分五分";
        if (isSim) {
          fav = (pctEast >= pctWest ? sts[0] : sts[1]).name;
        }
        verdict.textContent = prefix + fav;
      }
      /* シミュレーションの確率も差し替えて回し直す */
      if (isSim && window.SIM) {
        var voteLink = card.querySelector('a[href*="vote.html?match="]');
        var key = voteLink ? idFromHref(
          voteLink.getAttribute("href"), /match=([\w-]+)/) : "";
        var order = Array.prototype.indexOf.call(
          document.querySelectorAll(".ai-card .sim-count"), 
          card.querySelector(".sim-count"));
        /* sim-count は東・西の2つずつ並ぶ */
        var idx = Math.floor(order / 2);
        if (window.SIM[idx]) window.SIM[idx].p = p;
        var btn = document.getElementById("sim-run");
        if (btn) btn.click();
      }
    });
  }

  function updateHikaku() {
    document.querySelectorAll(".cmp-card").forEach(function (card) {
      var sides = card.querySelectorAll(".cmp-name-side");
      var sts = [0, 1].map(function (i) {
        return sides[i] ? sideState(sides[i]) : null;
      });
      if (!sts[0] && !sts[1]) return;
      card.querySelectorAll(".cmp-table tbody tr").forEach(function (tr) {
        var label = tr.cells[0].textContent.trim();
        var values = [null, null];
        sts.forEach(function (st, i) {
          if (!st) return;
          if (label === "通算成績") {
            values[i] = recordText(st) + "（" +
              (st.w + st.l + st.d) + "戦）";
          } else if (label === "勝率") {
            values[i] = (st.w + st.l)
              ? Math.round(st.w / (st.w + st.l) * 100) + "%"
              : "データなし";
          } else if (label === "レーティング") {
            values[i] = String(Math.round(st.r));
          } else if (label === "直近3試合") {
            values[i] = st.recent.replace(/勝/g, "○")
              .replace(/敗/g, "✕").replace(/分/g, "△") || "データなし";
          }
          if (values[i] != null) tr.cells[i + 1].textContent = values[i];
        });
        if (label === "レーティング" && sts[0] && sts[1]) {
          tr.cells[1].className = sts[0].r > sts[1].r ? "cmp-better" : "";
          tr.cells[2].className = sts[1].r > sts[0].r ? "cmp-better" : "";
        }
      });
    });
  }

  function rerender() {
    if (typeof window.__togyuLiveEloRerender === "function") {
      window.__togyuLiveEloRerender();
      return;
    }
    /* 既存ページ（再生成前）向けの再描画トリガー */
    var swap = document.getElementById("moshi-swap");
    if (swap) { swap.click(); swap.click(); }
    var sort = document.getElementById("aishou-sort");
    if (sort) sort.dispatchEvent(new Event("change"));
    var graphRows = document.querySelectorAll(
      "#graph-result .graph-row");
    if (graphRows.length) graphRows[0].click();
  }

  function fetchLive() {
    if (!window.TOGYU_SUPABASE_URL ||
        !window.TOGYU_SUPABASE_PUBLISHABLE_KEY) return;
    fetch(window.TOGYU_SUPABASE_URL +
      "/rest/v1/live_results?select=match_key,winner,time_text",
      { cache: "no-store", headers: {
        apikey: window.TOGYU_SUPABASE_PUBLISHABLE_KEY,
        Authorization: "Bearer " + window.TOGYU_SUPABASE_PUBLISHABLE_KEY
      } })
      .then(function (res) { return res.ok ? res.json() : []; })
      .then(function (rows) {
        var fresh = (rows || []).filter(function (r) {
          var m = byKey[r.match_key];
          return m && !m.winner && !applied[r.match_key] &&
            String(r.time_text || "").trim() !== "取り消し" &&
            (r.winner === "east" || r.winner === "west" ||
             r.winner === "draw");
        }).sort(function (a, b) {
          var ma = byKey[a.match_key], mb = byKey[b.match_key];
          if (ma.date !== mb.date) return ma.date < mb.date ? -1 : 1;
          return a.match_key < b.match_key ? -1 : 1;
        });
        if (!fresh.length) return;
        var updates = fresh.map(function (r) {
          applied[r.match_key] = true;
          return applyMatch(byKey[r.match_key], r);
        });
        updateDataArrays(updates);
        updateEloRanking();
        updateAiCards();
        updateHikaku();
        rerender();
      })
      .catch(function () { /* 表示できなくてもページ自体は壊さない */ });
  }

  function init() {
    seedFromPage();
    fetchLive();
    setInterval(fetchLive, 30000);
  }
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
