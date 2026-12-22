/**
 * togyu.net 年末年始 結果入力シート用 Apps Script
 *
 * 勝敗（C列）・対戦タイム（D列）が編集されたら、シート現在値
 * （4タブ分の勝敗・タイムだけ）を GitHub repository_dispatch で送り、
 * auto-results ワークフローを即起動する。シートのリンク共有は不要。
 *
 * セットアップ（1回だけ、PCのブラウザで）:
 *   1. このコードを Apps Script エディタへ貼って保存
 *   2. 関数 setupAll を実行（権限を許可。編集トリガーが作られる）
 *   3. シートに戻り、メニュー「togyu自動更新」→「初期設定」で
 *      GitHub の fine-grained PAT を貼る（スクリプトプロパティに保存。
 *      コードやシートには書かれない）
 *   4. メニュー「接続テスト」で 204 が返れば完了
 *
 * 注意: UrlFetchApp は simple trigger（onEdit という名前の関数）では
 * 使えないため、編集検知は installable trigger（handleResultEdit）。
 */

var REPO = 'togyunoshima/togyu.net';
var EVENT_TYPE = 'togyu-results';
var TOKEN_PROPERTY = 'GITHUB_TOKEN';
// 大会日 -> タブ名（実シートで確認済み: 見出し5行目、C=勝敗、D=対戦タイム）
var TABS = {
  '2026-12-30': '12/30',
  '2027-01-01': '1/1',
  '2027-01-02': '1/2',
  '2027-01-03': '1/3'
};
var DEBOUNCE_MS = 8000; // 勝敗→タイムの連続入力を1回のdispatchにまとめる

function onOpen() {
  SpreadsheetApp.getUi()
    .createMenu('togyu自動更新')
    .addItem('今すぐ更新', 'dispatchNowMenu')
    .addItem('接続テスト', 'connectionTestMenu')
    .addSeparator()
    .addItem('初期設定（トークン登録）', 'registerTokenMenu')
    .addToUi();
}

/** エディタから1回だけ実行: 編集トリガーを作る（重複作成しない）。 */
function setupAll() {
  var exists = ScriptApp.getProjectTriggers().some(function (t) {
    return t.getHandlerFunction() === 'handleResultEdit';
  });
  if (!exists) {
    ScriptApp.newTrigger('handleResultEdit')
      .forSpreadsheet(SpreadsheetApp.getActiveSpreadsheet())
      .onEdit()
      .create();
  }
  Logger.log('編集トリガー: ' + (exists ? '既にあります' : '作成しました'));
  Logger.log('トークン登録: ' +
    (PropertiesService.getScriptProperties().getProperty(TOKEN_PROPERTY)
      ? '済み' : '未登録（シートのメニュー「初期設定」から）'));
}

/** installable trigger 本体。勝敗・タイム列の編集だけ反応する。 */
function handleResultEdit(e) {
  if (!e || !e.range) return;
  var sheet = e.range.getSheet();
  var tabNames = Object.keys(TABS).map(function (d) { return TABS[d]; });
  if (tabNames.indexOf(sheet.getName()) === -1) return;
  var cols = findInputColumns_(sheet);
  if (!cols) return;
  var firstCol = e.range.getColumn();
  var lastCol = firstCol + e.range.getNumColumns() - 1;
  var touchesInput =
    (firstCol <= cols.winner && cols.winner <= lastCol) ||
    (firstCol <= cols.time && cols.time <= lastCol);
  if (!touchesInput) return;
  if (e.range.getRow() + e.range.getNumRows() - 1 <= cols.headerRow) return;

  // 勝敗を選んでからタイムを入れる数秒の間を待って、最新状態で1回だけ送る
  Utilities.sleep(DEBOUNCE_MS);
  dispatchLatest_(false);
}

/** メニュー「今すぐ更新」: debounce なしで現在値を送る（失敗時の保険）。 */
function dispatchNowMenu() {
  var ui = SpreadsheetApp.getUi();
  try {
    var sent = dispatchLatest_(true);
    ui.alert(sent ? '更新を起動しました。1〜3分ほどでサイトに反映されます。'
                  : '前回と同じ内容のため、送信を省略しました。');
  } catch (err) {
    ui.alert('送信に失敗しました: ' + err.message +
             '\nトークンの期限・権限を確認してください。');
  }
}

/** メニュー「接続テスト」: テスト用 payload で認証だけ確認する。 */
function connectionTestMenu() {
  var ui = SpreadsheetApp.getUi();
  try {
    sendDispatch_({ v: 1, test: true });
    ui.alert('接続OK（GitHub が 204 を返しました）。' +
             'サイトは変更されていません。');
  } catch (err) {
    ui.alert('接続に失敗しました: ' + err.message);
  }
}

/** メニュー「初期設定」: PAT をスクリプトプロパティへ保存して接続確認。 */
function registerTokenMenu() {
  var ui = SpreadsheetApp.getUi();
  var res = ui.prompt(
    'GitHub トークン登録',
    'fine-grained PAT（対象: ' + REPO + ' のみ、Contents: Read and write）' +
      'を貼ってください。シートやコードには保存されません。',
    ui.ButtonSet.OK_CANCEL);
  if (res.getSelectedButton() !== ui.Button.OK) return;
  var token = res.getResponseText().trim();
  if (!token) {
    ui.alert('トークンが空でした。');
    return;
  }
  PropertiesService.getScriptProperties()
    .setProperty(TOKEN_PROPERTY, token);
  setupAll();
  try {
    sendDispatch_({ v: 1, test: true });
    ui.alert('登録できました。接続テストもOKです。' +
             'あとは入力するだけで自動更新されます。');
  } catch (err) {
    ui.alert('トークンは保存しましたが、接続テストに失敗しました: ' +
             err.message + '\n権限（Contents: Read and write）と' +
             '対象リポジトリを確認してください。');
  }
}

/**
 * シート現在値を読み、前回と違う場合だけ dispatch する。
 * 戻り値: 送信したら true、同一内容で省略したら false。
 * force=true（手動メニュー）でも同一内容なら省略する
 * （サイト側が冪等なので送っても害はないが、無駄な実行を避ける）。
 */
function dispatchLatest_(force) {
  var lock = LockService.getScriptLock();
  lock.waitLock(30000);
  try {
    var payload = buildPayload_();
    var hash = hash_(JSON.stringify(payload));
    var props = PropertiesService.getScriptProperties();
    if (!force && props.getProperty('LAST_PAYLOAD_HASH') === hash) {
      return false;
    }
    if (force && props.getProperty('LAST_PAYLOAD_HASH') === hash &&
        Date.now() - Number(props.getProperty('LAST_DISPATCH_AT') || 0) < 60000) {
      return false;
    }
    sendDispatch_(payload);
    props.setProperty('LAST_PAYLOAD_HASH', hash);
    props.setProperty('LAST_DISPATCH_AT', String(Date.now()));
    return true;
  } finally {
    lock.releaseLock();
  }
}

/** 4タブ分の [勝敗, タイム] 配列（No. 順）を作る。表示値のまま送る。 */
function buildPayload_() {
  var ss = SpreadsheetApp.getActiveSpreadsheet();
  var results = {};
  Object.keys(TABS).forEach(function (date) {
    var sheet = ss.getSheetByName(TABS[date]);
    if (!sheet) throw new Error('タブ「' + TABS[date] + '」がありません');
    var cols = findInputColumns_(sheet);
    if (!cols) {
      throw new Error('タブ「' + TABS[date] + '」に見出し行がありません');
    }
    var lastRow = sheet.getLastRow();
    var values = sheet
      .getRange(cols.headerRow + 1, 1, lastRow - cols.headerRow, cols.time)
      .getDisplayValues();
    var pairs = [];
    values.forEach(function (row) {
      if (!/^\d+$/.test(String(row[0]).trim())) return; // No. のある行だけ
      pairs.push([
        String(row[cols.winner - 1] || '').trim(),
        String(row[cols.time - 1] || '').trim()
      ]);
    });
    results[date] = pairs;
  });
  return { v: 1, r: results };
}

/** 見出し行（A列が「No.」）と勝敗・対戦タイム列の位置を探す。 */
function findInputColumns_(sheet) {
  var head = sheet.getRange(1, 1, Math.min(10, sheet.getLastRow()), 14)
    .getDisplayValues();
  for (var i = 0; i < head.length; i++) {
    if (String(head[i][0]).trim() !== 'No.') continue;
    var winner = head[i].indexOf('勝敗') + 1;
    var time = head[i].indexOf('対戦タイム') + 1;
    if (winner > 0 && time > 0) {
      return { headerRow: i + 1, winner: winner, time: time };
    }
  }
  return null;
}

function sendDispatch_(payload) {
  var token = PropertiesService.getScriptProperties()
    .getProperty(TOKEN_PROPERTY);
  if (!token) {
    throw new Error('トークン未登録です（メニュー「初期設定」から登録）');
  }
  var res = UrlFetchApp.fetch(
    'https://api.github.com/repos/' + REPO + '/dispatches', {
      method: 'post',
      contentType: 'application/json',
      headers: {
        Authorization: 'Bearer ' + token,
        Accept: 'application/vnd.github+json',
        'X-GitHub-Api-Version': '2022-11-28'
      },
      payload: JSON.stringify({
        event_type: EVENT_TYPE,
        client_payload: payload
      }),
      muteHttpExceptions: true
    });
  var code = res.getResponseCode();
  if (code !== 204) {
    // トークン値は出さない。ステータスとGitHubのメッセージだけ。
    var msg = '';
    try { msg = JSON.parse(res.getContentText()).message || ''; } catch (e) {}
    throw new Error('GitHub dispatch 失敗: HTTP ' + code +
                    (msg ? ' (' + msg + ')' : ''));
  }
}

function hash_(text) {
  var digest = Utilities.computeDigest(
    Utilities.DigestAlgorithm.SHA_256, text, Utilities.Charset.UTF_8);
  return Utilities.base64Encode(digest);
}
