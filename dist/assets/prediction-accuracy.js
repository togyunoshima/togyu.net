/* あなたの予想的中率（マイページ／牛の戦歴ページ）。
   投票は Supabase votes テーブルから自分の分だけ取得する
   （RLSでも本人の行のみ参照可）。試合メタデータと結果は
   ビルド時に生成される assets/vote-meta.js
   （window.TOGYU_VOTE_META）を使う。結果が戦歴データに入って
   再ビルドされると winner が入り、的中率に自動で反映される。
   引き分けは的中率の分母から除く。 */
(function () {
  "use strict";
  var meta = window.TOGYU_VOTE_META || { matches: [] };
  var byKey = {};
  (meta.matches || []).forEach(function (m) { byKey[m.match_key] = m; });

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }

  function pct(hit, total) {
    return total ? Math.round(hit / total * 100) + "%" : "—";
  }

  /* 投票済み試合の集計。rows: [{meta, choice}] */
  function summarize(rows) {
    var s = { voted: rows.length, decided: 0, hit: 0, draw: 0, pending: 0, cancelled: 0 };
    rows.forEach(function (r) {
      var w = r.meta.winner;
      if (w === "east" || w === "west") {
        s.decided += 1;
        if (r.choice === w) s.hit += 1;
      } else if (w === "draw") {
        s.draw += 1;
      } else if (w === "cancelled") {
        s.cancelled += 1;
      } else {
        s.pending += 1;
      }
    });
    return s;
  }

  function groupRows(rows, keyFn) {
    var groups = [], seen = {};
    rows.forEach(function (r) {
      var k = keyFn(r.meta);
      if (!seen[k]) { seen[k] = { label: k, rows: [] }; groups.push(seen[k]); }
      seen[k].rows.push(r);
    });
    return groups;
  }

  /* href がある行（大会ごと）は行全体をリンクにする。
     飛び先は予想ページのその大会（?match= は戦歴ページからの
     リンクと同じ形式で、その大会を表示して対戦へ寄せる）。 */
  function statLine(label, s, href) {
    var li = el("li", "accuracy-row");
    var row = li;
    if (href) {
      row = el("a", "accuracy-row-link");
      row.href = href;
      li.appendChild(row);
    }
    row.appendChild(el("span", "accuracy-label", label));
    var detail = s.decided
      ? s.hit + "/" + s.decided + "的中"
      : (s.pending ? "結果待ち" + s.pending + "試合" : "引き分けのみ");
    if (s.decided && s.pending) detail += "・結果待ち" + s.pending + "試合";
    if (s.draw && (s.decided || s.pending)) {
      detail += "・引き分け" + s.draw + "試合";
    }
    if (s.cancelled) detail += "・取り消し" + s.cancelled + "試合";
    row.appendChild(el("span", "accuracy-detail", detail));
    row.appendChild(el("span", "accuracy-pct", pct(s.hit, s.decided)));
    if (href) row.appendChild(el("span", "accuracy-chevron", "›"));
    return li;
  }

  /* 「大会ごと」「階級ごと」は最初は閉じていて、見出しを
     タップしたら下に開く（ゆぴ指定 2026-12-30）。
     中の大会行リンクとは競合しないよう、開閉は見出しだけ。 */
  function collapsible(box, title, bodyNodes) {
    var btn = el("button", "accuracy-subtitle accuracy-toggle");
    btn.type = "button";
    btn.setAttribute("aria-expanded", "false");
    btn.style.cssText = "display:flex;align-items:center;gap:8px;" +
      "width:100%;padding:6px 0;background:none;border:0;" +
      "color:inherit;font:inherit;font-weight:700;text-align:left;" +
      "cursor:pointer;-webkit-tap-highlight-color:transparent";
    btn.appendChild(el("span", null, title));
    var mark = el("span", "accuracy-toggle-mark", "›");
    mark.style.cssText = "display:inline-block;font-weight:800;" +
      "transition:transform .15s";
    btn.appendChild(mark);
    var body = el("div", "accuracy-toggle-body");
    body.hidden = true;
    bodyNodes.forEach(function (n) { body.appendChild(n); });
    btn.addEventListener("click", function () {
      var open = body.hidden;
      body.hidden = !open;
      btn.setAttribute("aria-expanded", open ? "true" : "false");
      mark.style.transform = open ? "rotate(90deg)" : "";
    });
    box.appendChild(btn);
    box.appendChild(body);
  }

  function renderMypage(box, rows) {
    box.textContent = "";
    box.appendChild(el("h2", "accuracy-title", "あなたの予想的中率"));
    if (!rows.length) {
      box.appendChild(el("p", "accuracy-note",
        "まだ予想投票がありません。予想ページで投票すると、" +
        "結果が出た試合からここに的中率が出ます。"));
      var a = el("a", "accuracy-link", "予想ページで投票する ›");
      a.href = "vote.html";
      box.appendChild(a);
      box.hidden = false;
      return;
    }
    var total = summarize(rows);
    var head = el("div", "accuracy-head");
    head.appendChild(el("span", "accuracy-big", pct(total.hit, total.decided)));
    var headNote = total.decided
      ? total.hit + "/" + total.decided + "試合的中"
      : "結果が出たら的中率が出ます";
    if (total.pending) headNote += "（結果待ち" + total.pending + "試合）";
    if (total.draw) headNote += "（引き分け" + total.draw + "試合は除く）";
    head.appendChild(el("span", "accuracy-head-note", headNote));
    box.appendChild(head);

    /* 今日の的中バナー（ゆぴ希望 2027-01-01）。
       今日（日本時間）の大会で結果が出た投票がある時だけ出す */
    var todayJst = new Date(Date.now() + 9 * 60 * 60 * 1000)
      .toISOString().slice(0, 10);
    var todayRows = rows.filter(function (r) {
      return r.meta.date === todayJst &&
        (r.meta.winner === "east" || r.meta.winner === "west");
    });
    if (todayRows.length) {
      var ts = summarize(todayRows);
      if (ts.hit > 0) {
        box.appendChild(el("p", "accuracy-banner",
          "🎯 今日は" + ts.decided + "試合中" + ts.hit + "試合的中！"));
      }
    }

    var byTournament = groupRows(rows, function (m) {
      return m.date_label + " " + m.tournament;
    });
    if (byTournament.length) {
      var ul = el("ul", "accuracy-list");
      byTournament.forEach(function (g) {
        var key = g.rows[0].meta.match_key;
        var href = "vote.html?match=" + encodeURIComponent(key) +
          "#vote-m-" + encodeURIComponent(key);
        ul.appendChild(statLine(g.label, summarize(g.rows), href));
      });
      collapsible(box, "大会ごと", [ul]);
    }

    /* 階級ごとは全島一・中量級・軽量級・ミニ軽量級の
       タイトルマッチ（争奪戦・決定戦）だけ。klass はビルド時に
       その判定で入り、それ以外は null になる。 */
    var classOrder = ["全島一", "中量級", "軽量級", "ミニ軽量級"];
    var titleRows = rows.filter(function (r) {
      return classOrder.indexOf(r.meta.klass) !== -1;
    });
    var byClass = groupRows(titleRows, function (m) { return m.klass; });
    byClass.sort(function (a, b) {
      return classOrder.indexOf(a.label) - classOrder.indexOf(b.label);
    });
    if (byClass.length) {
      var ul2 = el("ul", "accuracy-list");
      byClass.forEach(function (g) {
        ul2.appendChild(statLine(g.label, summarize(g.rows)));
      });
      collapsible(box, "階級ごと", [ul2, el("p", "accuracy-note",
        "階級ごとはタイトルマッチ（争奪戦・決定戦）のみで集計しています。")]);
    }
    box.hidden = false;
  }

  function renderBull(box, rows, bullName) {
    if (!rows.length) { box.hidden = true; return; }
    var s = summarize(rows);
    box.textContent = "";
    var text;
    if (s.decided) {
      text = "この牛の試合でのあなたの予想的中率は " +
        pct(s.hit, s.decided) + "（" + s.hit + "/" + s.decided + "的中";
      if (s.pending) text += "・結果待ち" + s.pending + "試合";
      if (s.draw) text += "・引き分け" + s.draw + "試合は除く";
      text += "）です。";
    } else {
      text = "この牛の試合に" + s.voted + "試合予想中です。" +
        "結果が出たら的中率が出ます。";
    }
    box.appendChild(el("p", "bull-accuracy-text", text));
    box.hidden = false;
  }

  /* 戦歴ページの速報差し込み（ゆぴ指定 2026-12-30）。
     結果ページと同じく Supabase の live_results を直接読み、
     静的HTML（自動更新の再生成＋Pages公開待ち）にまだ入っていない
     最新試合を戦歴表の先頭へ足して、通算・連勝・勝率も直す。
     既に入っている試合は日付＋相手で見分けて二重に足さない。 */
  var liveApplied = {};
  function eraDate(iso) {
    var p = String(iso || "").split("-");
    if (p.length !== 3) return "";
    var y = parseInt(p[0], 10);
    var era = y >= 2019 ? "令和" + (y - 2018)
      : y >= 1989 ? "平成" + (y - 1988) : y + "";
    return era + "年" + parseInt(p[1], 10) + "月" +
      parseInt(p[2], 10) + "日";
  }
  function fmtSenrekiTime(t) {
    t = String(t || "").trim();
    var m = t.match(/^(\d+)[:：](\d{1,2})$/);
    if (m) return m[1] + "分" + ("0" + m[2]).slice(-2) + "秒";
    return t;
  }
  function applyLiveSenreki(bullBox, liveByKey) {
    var bid = String(bullBox.getAttribute("data-bull-id") || "");
    if (!bid) return;
    var mine = (meta.matches || []).filter(function (m) {
      return liveByKey[m.match_key] && !liveApplied[m.match_key] &&
        String(liveByKey[m.match_key].time_text || "").trim() !== "取り消し" &&
        liveByKey[m.match_key].winner !== "cancelled" &&
        (String(m.east_id) === bid || String(m.west_id) === bid);
    }).sort(function (a, b) {
      return a.date < b.date ? -1 : a.date > b.date ? 1 : 0;
    });
    if (!mine.length) return;
    var tbody = document.querySelector(".senreki-table tbody");
    if (!tbody) {
      var empty = document.querySelector(".empty");
      if (!empty) return;
      var wrap = el("div", "table-wrap");
      wrap.innerHTML = '<table class="senreki-table"><thead><tr>' +
        "<th>No.</th><th>対戦相手</th><th>勝敗</th><th>対戦タイム</th>" +
        "<th>日付</th><th>場所</th></tr></thead><tbody></tbody></table>";
      empty.replaceWith(wrap);
      tbody = wrap.querySelector("tbody");
    }
    var added = 0;
    mine.forEach(function (m) {
      liveApplied[m.match_key] = true;
      var isEast = String(m.east_id) === bid;
      var oppName = isEast ? m.west : m.east;
      var oppId = isEast ? m.west_id : m.east_id;
      var dateText = eraDate(m.date);
      var exists = Array.prototype.some.call(tbody.rows, function (tr) {
        var cells = tr.cells;
        if (!cells || cells.length < 5) return false;
        if (cells[4].textContent.trim() !== dateText) return false;
        var link = cells[1].querySelector("a");
        return cells[1].textContent.trim() === oppName ||
          (oppId && link &&
           link.getAttribute("href") === oppId + ".html");
      });
      if (exists) return;
      var live = liveByKey[m.match_key];
      var result = live.winner === "draw" ? "引き分け"
        : (live.winner === "east") === isEast ? "勝ち" : "負け";
      var maxNo = 0;
      Array.prototype.forEach.call(tbody.rows, function (tr) {
        var n = parseInt(tr.cells[0].textContent, 10);
        if (n > maxNo) maxNo = n;
      });
      var tr = document.createElement("tr");
      var tdNo = el("td", "senreki-no", String(maxNo + 1));
      var tdOpp = el("td");
      if (oppId) {
        var a = el("a", null, oppName);
        a.href = oppId + ".html";
        tdOpp.appendChild(a);
      } else {
        tdOpp.textContent = oppName;
      }
      var tdRes = el("td");
      tdRes.appendChild(el("span",
        result === "勝ち" ? "result-win"
          : result === "負け" ? "result-lose" : "result-draw",
        result));
      var tdTime = el("td", "time", fmtSenrekiTime(live.time_text));
      var tdDate = el("td", "date");
      var place = m.place || "";
      var tokunoshima = ["なくさみ館", "わいど〜む あまぎ",
        "松原闘牛場", "花徳闘牛場"].indexOf(place) !== -1;
      if (tokunoshima) {
        var da = el("a", null, dateText);
        da.href = "../" + m.date.replace(/-/g, "") + "result/";
        tdDate.appendChild(da);
      } else {
        tdDate.textContent = dateText;
      }
      tr.appendChild(tdNo);
      tr.appendChild(tdOpp);
      tr.appendChild(tdRes);
      tr.appendChild(tdTime);
      tr.appendChild(tdDate);
      tr.appendChild(el("td", null, place));
      tbody.insertBefore(tr, tbody.firstChild);
      added += 1;
    });
    if (!added) return;
    /* 通算・連勝・勝率は表全体から数え直す */
    var win = 0, lose = 0, draw = 0, results = [];
    Array.prototype.forEach.call(tbody.rows, function (tr) {
      var r = tr.cells[2].textContent.trim();
      results.push(r);
      if (r === "勝ち") win += 1;
      else if (r === "負け") lose += 1;
      else draw += 1;
    });
    var total = win + lose + draw;
    var rate = total ? Math.round(win / total * 100) + "%" : "—";
    var streak = 0;
    for (var i = 0; i < results.length; i++) {
      if (results[i] === results[0] &&
          (results[i] === "勝ち" || results[i] === "負け")) streak += 1;
      else break;
    }
    /* 連勝中だけ表示し、連敗中は書かない */
    var streakText = (streak >= 2 && results[0] === "勝ち")
      ? " ・ " + streak + "連勝中"
      : "";
    var rec = document.querySelector(".bull-hero-rec");
    if (rec) {
      rec.innerHTML = "";
      rec.appendChild(el("b", null, win + "勝"));
      rec.appendChild(document.createTextNode(
        " " + lose + "敗 " + draw + "分" + streakText +
        " ・ 勝率" + rate));
    }
    var nums = document.querySelectorAll(".record .stat .num");
    if (nums.length >= 4) {
      nums[0].textContent = win;
      nums[1].textContent = lose;
      nums[2].textContent = total;
      nums[3].textContent = rate;
    }
    var bar = document.querySelector(".winbar > div");
    if (bar && total) bar.style.width = (win / total * 100) + "%";
  }
  function fetchLive() {
    if (!window.TOGYU_SUPABASE_URL ||
        !window.TOGYU_SUPABASE_PUBLISHABLE_KEY) {
      return Promise.resolve({});
    }
    return fetch(window.TOGYU_SUPABASE_URL +
      "/rest/v1/live_results?select=match_key,winner,time_text",
      { cache: "no-store", headers: {
        apikey: window.TOGYU_SUPABASE_PUBLISHABLE_KEY,
        Authorization: "Bearer " + window.TOGYU_SUPABASE_PUBLISHABLE_KEY
      } })
      .then(function (res) { return res.ok ? res.json() : []; })
      .then(function (rows) {
        var byKeyLive = {};
        (rows || []).forEach(function (r) {
          byKeyLive[r.match_key] = r;
          /* 的中率も速報分で先に判定できるようにする */
          if (byKey[r.match_key] && !byKey[r.match_key].winner) {
            byKey[r.match_key].winner =
              String(r.time_text || "").trim() === "取り消し"
                ? "cancelled" : r.winner;
          }
        });
        return byKeyLive;
      })
      .catch(function () { return {}; });
  }

  function init() {
    var mypageBox = document.querySelector("[data-prediction-accuracy]");
    var bullBox = document.querySelector("[data-bull-accuracy]");
    if (!mypageBox && !bullBox) return;
    var liveReady = fetchLive().then(function (liveByKey) {
      if (bullBox) applyLiveSenreki(bullBox, liveByKey);
    });
    if (bullBox) {
      setInterval(function () {
        fetchLive().then(function (liveByKey) {
          applyLiveSenreki(bullBox, liveByKey);
        });
      }, 30000);
    }
    var sb = window.togyuSupabase;
    if (!sb) return;
    liveReady.then(function () {
    return sb.auth.getSession().then(function (res) {
      var user = res.data.session ? res.data.session.user : null;
      if (!user) return; /* 未ログインでは何も出さない */
      return sb.from("votes").select("match_key, choice")
        .eq("user_id", user.id)
        .then(function (r) {
          if (r.error || !r.data) return;
          var rows = [];
          r.data.forEach(function (v) {
            var m = byKey[v.match_key];
            if (m) rows.push({ meta: m, choice: v.choice });
          });
          rows.sort(function (a, b) {
            return a.meta.date < b.meta.date ? -1 :
              a.meta.date > b.meta.date ? 1 : 0;
          });
          if (mypageBox) renderMypage(mypageBox, rows);
          if (bullBox) {
            var bid = bullBox.getAttribute("data-bull-id");
            var mine = rows.filter(function (row) {
              return String(row.meta.east_id) === String(bid) ||
                     String(row.meta.west_id) === String(bid);
            });
            renderBull(bullBox, mine,
                       bullBox.getAttribute("data-bull-name") || "");
          }
        });
    });
    }).catch(function () { /* 表示できなくてもページ自体は壊さない */ });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
