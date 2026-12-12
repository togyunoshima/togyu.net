// 特定商取引法に基づく表記ページの開示請求フォーム。
// メールアドレスを Edge Function（send-tokushoho-disclosure）へ送り、
// 表示事項を記載したメールを自動送信してもらう。
// 開示内容そのものはサイト側には一切持たない。
(function () {
  var form = document.getElementById("tokushoho-form");
  if (!form) return;
  var emailInput = document.getElementById("tokushoho-email");
  var honeypot = document.getElementById("tokushoho-website");
  var button = document.getElementById("tokushoho-submit");
  var statusEl = document.getElementById("tokushoho-status");
  var sb = window.togyuSupabase;

  function setStatus(text, isError) {
    if (!statusEl) return;
    statusEl.textContent = text || "";
    statusEl.hidden = !text;
    statusEl.className = "auth-message " + (isError ? "auth-error" : "auth-ok");
  }

  function functionErrorMessage(error, fallback) {
    // Edge Function が返した { message } を拾う
    if (error && error.context && typeof error.context.json === "function") {
      return error.context.json().then(function (body) {
        return (body && body.message) || fallback;
      }, function () { return fallback; });
    }
    return Promise.resolve(fallback);
  }

  form.addEventListener("submit", function (event) {
    event.preventDefault();
    var email = emailInput ? emailInput.value.trim() : "";
    if (!email) {
      setStatus("メールアドレスを入力してください。", true);
      return;
    }
    if (!sb) {
      setStatus("送信できませんでした。しばらくしてからもう一度お試しください。", true);
      return;
    }
    var originalText = button.textContent;
    button.disabled = true;
    button.textContent = "送信中…";
    setStatus("");
    sb.functions.invoke("send-tokushoho-disclosure", {
      body: {
        email: email,
        website: honeypot ? honeypot.value : "",
      },
    }).then(function (r) {
      button.disabled = false;
      button.textContent = originalText;
      if (r.error || !r.data || !r.data.ok) {
        return functionErrorMessage(
          r.error,
          "送信に失敗しました。しばらくしてからもう一度お試しください。"
        ).then(function (msg) { setStatus(msg, true); });
      }
      form.reset();
      setStatus(
        "開示事項を記載したメールを送信しました。受信箱をご確認ください" +
        "（届かない場合は迷惑メールフォルダもご確認ください）。",
        false
      );
    }, function () {
      button.disabled = false;
      button.textContent = originalText;
      setStatus("送信に失敗しました。しばらくしてからもう一度お試しください。", true);
    });
  });
})();
