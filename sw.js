// Shows the alerts that monitor/push.py sends, also when the site is closed. Only that: there is no "fetch" here, so the site is never served from an old copy.
self.addEventListener('push', e => {
  const n = e.data.json().notification;
  e.waitUntil(self.registration.showNotification(n.title, { ...n, icon: 'icon-192.png', data: n.navigate }));
});
self.addEventListener('notificationclick', e => { e.notification.close(); e.waitUntil(clients.openWindow(e.notification.data)); });
