// 投票の合計人数表示（ゆぴ希望 2026-12-15）
// トップページの注目の対戦と予想ページで、ログインの有無にかかわらず
// 「現在○人が投票中」と合計人数だけを表示する。
// 東西の内訳・支持率は従来通り vote_stats() の公開ルールに従う
// （締切前は投票済みの人だけ支持率、内訳は締切後に公開）。
// 集計は vote_totals() RPC 経由。追加SQL（supabase/vote_rules.sql）
// 未実行の間はエラーになるが、その場合は表示を出さず画面を壊さない。
//
// あわせて、トップの注目の対戦ではログイン中の本人が投票済みなら
// 「✓ あなたは○○を予想中」を出す（ゆぴ希望 2026-12-30）。
// 本人の投票行を直接読むので、管理者の投票が集計から除外されて
// いても本人の画面では表示される。未投票・未ログインでは出さない。
(function () {
  if (!window.togyuSupabase) return;
  var sb = window.togyuSupabase;
  var myVotes = null; // match_key -> choice（未ログイン・未取得は null）
  var liveWinners = {}; // match_key -> east/west/draw/cancelled（速報分）

  function winnerOf(el) {
    return liveWinners[el.dataset.matchKey] || el.dataset.winner || "";
  }

  function render(totals) {
    // NEXT FIGHT切り替えで差し替わった要素も拾えるよう毎回探し直す
    var els = Array.prototype.slice.call(
      document.querySelectorAll("[data-vote-total]"));
    els.forEach(function (el) {
      var total = totals[el.dataset.matchKey];
      if (total === null || total === undefined) {
        el.hidden = true;
        el.textContent = "";
        return;
      }
      var closed = el.dataset.deadline &&
        Date.now() >= Date.parse(el.dataset.deadline);
      el.textContent = closed
        ? "合計" + total + "人が投票しました"
        : "現在" + total + "人が投票中";
      el.hidden = false;
    });
  }

  function renderMine() {
    var els = Array.prototype.slice.call(
      document.querySelectorAll("[data-my-vote]"));
    els.forEach(function (el) {
      var choice = myVotes ? myVotes[el.dataset.matchKey] : null;
      var name = choice === "east" ? el.dataset.eastName
        : choice === "west" ? el.dataset.westName : "";
      el.classList.remove("hm-my-vote-hit");
      if (!name) {
        el.hidden = true;
        el.textContent = "";
        return;
      }
      var closed = el.dataset.deadline &&
        Date.now() >= Date.parse(el.dataset.deadline);
      var winner = winnerOf(el);
      if ((winner === "east" || winner === "west") && choice === winner) {
        // 予想的中（ゆぴ希望 2027-01-01）。注目の対戦では
        // 「あなたは○○を予想しました」を置き換える
        el.textContent = "🎯 予想的中！" + name;
        el.classList.add("hm-my-vote-hit");
      } else {
        el.textContent = closed
          ? "✓ あなたは" + name + "を予想しました"
          : "✓ あなたは" + name + "を予想中";
      }
      el.hidden = false;
    });
    // 予想ページの的中バッジ（結果の下）。外れは小さく、
    // 未投票・引き分け・取り消し・結果未確定では出さない
    var badges = Array.prototype.slice.call(
      document.querySelectorAll("[data-hit-badge]"));
    badges.forEach(function (el) {
      var choice = myVotes ? myVotes[el.dataset.matchKey] : null;
      var name = choice === "east" ? el.dataset.eastName
        : choice === "west" ? el.dataset.westName : "";
      var winner = winnerOf(el);
      el.className = "vote-hit-badge";
      if (!name || (winner !== "east" && winner !== "west")) {
        el.hidden = true;
        el.textContent = "";
        return;
      }
      var sub = document.createElement("span");
      sub.className = "vote-hit-sub";
      sub.textContent = "あなたは" + name + "を予想していました";
      el.textContent = choice === winner ? "🎯 予想的中！" : "今回は外れ…";
      el.appendChild(sub);
      el.classList.add(choice === winner ? "is-hit" : "is-miss");
      el.hidden = false;
    });
  }

  function loadLive() {
    if (!document.querySelector("[data-my-vote],[data-hit-badge]")) return;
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
        (rows || []).forEach(function (r) {
          liveWinners[r.match_key] =
            String(r.time_text || "").trim() === "取り消し"
              ? "cancelled" : r.winner;
        });
        renderMine();
      })
      .catch(function () { /* 速報が読めなくても静的表示で出す */ });
  }

  function loadMine() {
    if (!document.querySelector("[data-my-vote],[data-hit-badge]")) return;
    sb.auth.getSession().then(function (res) {
      var user = res.data.session ? res.data.session.user : null;
      if (!user) {
        myVotes = null;
        renderMine();
        return;
      }
      return sb.from("votes").select("match_key, choice")
        .eq("user_id", user.id)
        .then(function (r) {
          myVotes = {};
          if (!r.error && r.data) {
            r.data.forEach(function (row) {
              myVotes[row.match_key] = row.choice;
            });
          }
          renderMine();
        });
    }).catch(function () {
      myVotes = null;
      renderMine();
    });
  }

  function load() {
    renderMine();
    return sb.rpc("vote_totals").then(function (res) {
      if (res.error || !res.data) {
        render({});
        return;
      }
      var totals = {};
      res.data.forEach(function (row) { totals[row.match_key] = row.total; });
      render(totals);
    }).catch(function () { render({}); });
  }

  // 予想ページで投票・取り消しした直後に合計を更新するための入口
  window.togyuRefreshVoteTotals = load;
  load();
  loadMine();
  loadLive();
  if (sb.auth.onAuthStateChange) {
    sb.auth.onAuthStateChange(function () { loadMine(); });
  }
})();
