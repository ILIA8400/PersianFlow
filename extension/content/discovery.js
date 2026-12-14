// Used by extension pages and the service worker, never by page scripts.
(function () {
  const legacy = 'http://127.0.0.1:8000';
  let pending, expires = 0, desktop;
  async function probe(port) {
    const base = 'http://127.0.0.1:' + port;
    const res = await fetch(base + '/desktop', {signal: AbortSignal.timeout(900), cache: 'no-store'});
    if (!res.ok || !(await res.json()).persianflow) throw Error('Unavailable');
    return base;
  }
  self.discoverPersianFlow = function () {
    if (!pending || Date.now() >= expires) {
      expires = Date.now() + 5000;
      pending = Promise.any([17870,17871,17872,17873].map(probe)).then(async base => {
        if (desktop !== base) {
          desktop = base;
          await self.chrome?.storage?.session?.set({pfDesktop:base});
        }
        return base;
      }, async () => {
        const stored = desktop || (await self.chrome?.storage?.session?.get('pfDesktop'))?.pfDesktop;
        return /^http:\/\/127\.0\.0\.1:1787[0-3]$/.test(stored) ? stored : legacy;
      });
    }
    return pending;
  };
})();
