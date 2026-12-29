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
    var s = { voted: rows.length, decided: 0, hit: 0, draw: 0, pending: 0 };
    rows.forEach(function (r) {
      var w = r.meta.winner;
      if (w === "east" || w === "west") {
        s.decided += 1;
        if (r.choice === w) s.hit += 1;
      } else if (w === "draw") {
        s.draw += 1;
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
    row.appendChild(el("span", "accuracy-detail", detail));
    row.appendChild(el("span", "accuracy-pct", pct(s.hit, s.decided)));
    if (href) row.appendChild(el("span", "accuracy-chevron", "›"));
    return li;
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

    var byTournament = groupRows(rows, function (m) {
      return m.date_label + " " + m.tournament;
    });
    if (byTournament.length) {
      box.appendChild(el("h3", "accuracy-subtitle", "大会ごと"));
      var ul = el("ul", "accuracy-list");
      byTournament.forEach(function (g) {
        var key = g.rows[0].meta.match_key;
        var href = "vote.html?match=" + encodeURIComponent(key) +
          "#vote-m-" + encodeURIComponent(key);
        ul.appendChild(statLine(g.label, summarize(g.rows), href));
      });
      box.appendChild(ul);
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
      box.appendChild(el("h3", "accuracy-subtitle", "階級ごと"));
      var ul2 = el("ul", "accuracy-list");
      byClass.forEach(function (g) {
        ul2.appendChild(statLine(g.label, summarize(g.rows)));
      });
      box.appendChild(ul2);
      box.appendChild(el("p", "accuracy-note",
        "階級ごとはタイトルマッチ（争奪戦・決定戦）のみで集計しています。"));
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

  function init() {
    var mypageBox = document.querySelector("[data-prediction-accuracy]");
    var bullBox = document.querySelector("[data-bull-accuracy]");
    if (!mypageBox && !bullBox) return;
    var sb = window.togyuSupabase;
    if (!sb) return;
    sb.auth.getSession().then(function (res) {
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
    }).catch(function () { /* 表示できなくてもページ自体は壊さない */ });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
