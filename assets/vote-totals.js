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
      if (!name) {
        el.hidden = true;
        el.textContent = "";
        return;
      }
      var closed = el.dataset.deadline &&
        Date.now() >= Date.parse(el.dataset.deadline);
      el.textContent = closed
        ? "✓ あなたは" + name + "を予想しました"
        : "✓ あなたは" + name + "を予想中";
      el.hidden = false;
    });
  }

  function loadMine() {
    if (!document.querySelector("[data-my-vote]")) return;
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
  if (sb.auth.onAuthStateChange) {
    sb.auth.onAuthStateChange(function () { loadMine(); });
  }
})();
