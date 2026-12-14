const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const settings = require('../content/settings.js');

test('discovery accepts a PersianFlow desktop and falls back to the existing CLI', async () => {
  for (const online of [true,false]) {
    const self = {};
    const fetch = async url => ({ok:true, json:async () => online && url.endsWith('17872/desktop') ? {persianflow:'0.7.0'} : {}});
    vm.runInNewContext(fs.readFileSync(require.resolve('../content/discovery.js'), 'utf8'), {self,fetch,AbortSignal});
    assert.equal(await self.discoverPersianFlow(), 'http://127.0.0.1:'+(online ? 17872 : 8000));
  }
});

test('history is opt-in and timing corrections are bounded', () => {
  assert.equal(settings.validateSettings({history:'false'}).history, false);
  assert.equal(settings.validateSettings({history:true}).history, true);
  assert.equal(settings.validateSettings({delayMs:99999}).delayMs, 10000);
  assert.equal(settings.validateSettings({delayMs:-1234}).delayMs, -1234);
});

test('a desktop restart does not silently switch to the legacy server', async () => {
  const session = {get: async () => ({pfDesktop:'http://127.0.0.1:17871'})};
  const self = {chrome:{storage:{session}}};
  const fetch = async () => { throw Error('offline'); };
  vm.runInNewContext(fs.readFileSync(require.resolve('../content/discovery.js'), 'utf8'), {self,fetch,AbortSignal});
  assert.equal(await self.discoverPersianFlow(), 'http://127.0.0.1:17871');
});
