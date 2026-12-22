// 投票の合計人数表示（ゆぴ希望 2026-12-15）
// トップページの注目の対戦と予想ページで、ログインの有無にかかわらず
// 「現在○人が投票中」と合計人数だけを表示する。
// 東西の内訳・支持率は従来通り vote_stats() の公開ルールに従う
// （締切前は投票済みの人だけ支持率、内訳は締切後に公開）。
// 集計は vote_totals() RPC 経由。追加SQL（supabase/vote_rules.sql）
// 未実行の間はエラーになるが、その場合は表示を出さず画面を壊さない。
(function () {
  if (!window.togyuSupabase) return;
  var sb = window.togyuSupabase;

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

  function load() {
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
})();
