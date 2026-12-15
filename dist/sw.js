// togyu.net Web Push 用 Service Worker
// 投票締切リマインド通知の表示と、タップ時の予想ページ遷移だけを行う。
// キャッシュはしない（ページが古いまま残らないようにするため）。

self.addEventListener("install", function (event) {
  event.waitUntil(self.skipWaiting());
});

self.addEventListener("activate", function (event) {
  event.waitUntil(self.clients.claim());
});

self.addEventListener("push", function (event) {
  var data = {};
  try {
    data = event.data ? event.data.json() : {};
  } catch (e) {
    data = { body: event.data ? event.data.text() : "" };
  }
  var title = data.title || "投票締切リマインド";
  var options = {
    body: data.body || "投票締切が近づいています。",
    icon: "/image.png",
    badge: "/image.png",
    tag: data.tag || "togyu-reminder",
    renotify: true,
    data: { url: data.url || "/vote.html" },
  };
  event.waitUntil(self.registration.showNotification(title, options));
});

self.addEventListener("notificationclick", function (event) {
  event.notification.close();
  var url = (event.notification.data && event.notification.data.url) ||
    "/vote.html";
  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true })
      .then(function (clients) {
        for (var i = 0; i < clients.length; i++) {
          var client = clients[i];
          if ("focus" in client) {
            if ("navigate" in client) client.navigate(url);
            return client.focus();
          }
        }
        if (self.clients.openWindow) return self.clients.openWindow(url);
      }),
  );
});
