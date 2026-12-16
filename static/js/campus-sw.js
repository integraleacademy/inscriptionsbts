// Private content stays on the server. No fetch interception or response cache.
self.addEventListener('push', event => {
  event.waitUntil(self.registration.showNotification('Intégrale Academy', {
    body:'Ton cours commence bientôt. Ouvre ton planning pour le rejoindre.',
    tag:'campus-cours', icon:'/espace/icone-192.png', lang:'fr'
  }));
});
self.addEventListener('notificationclick', event => {
  event.notification.close();
  event.waitUntil(self.clients.openWindow('/espace/mon-dossier'));
});
