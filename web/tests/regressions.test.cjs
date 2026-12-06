const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const ts = require('typescript');
const React = require('react');
const { renderToStaticMarkup } = require('react-dom/server');
function load(file, globals = {}, imports = require) {
  const exports = {};
  const code = ts.transpileModule(fs.readFileSync(file, 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX },
  }).outputText;
  vm.runInNewContext(code, { exports, require: imports, ...globals });
  return exports;
}
function client(token, responses) {
  const calls = [];
  const storage = new Map(token ? [['selcheck-session', token]] : []);
  const api = load('src/api.ts', {
    sessionStorage: { getItem: k => storage.get(k), setItem: (k,v) => storage.set(k,v), removeItem: k => storage.delete(k) },
    window: { Telegram: { WebApp: { ready() {}, expand() {}, initData: 'old-or-new-init-data' } } },
    FormData: class {},
    fetch: async (path) => { calls.push(path); return responses.shift(); },
  });
  return { api, calls, storage };
}
test('valid session avoids reusing expired Telegram initData', async () => {
  const c = client('valid', [{ ok: true }]);
  await c.api.login();
  assert.deepEqual(c.calls, ['/api/auth/session']);
});
test('expired session is replaced through Telegram login', async () => {
  const c = client('expired', [{ ok: false, status: 401 }, { ok: true, json: async () => ({ token: 'new' }) }]);
  await c.api.login();
  assert.deepEqual(c.calls, ['/api/auth/session', '/api/auth/telegram']);
  assert.equal(c.storage.get('selcheck-session'), 'new');
});
test('server outage preserves session and does not attempt Telegram login', async () => {
  const c = client('valid', [{ ok: false, status: 503 }]);
  await assert.rejects(c.api.login());
  assert.equal(c.storage.get('selcheck-session'), 'valid');
  assert.equal(c.calls.length, 1);
});
test('buy form restores confirmed tax base including zero', () => {
  const { Forms } = load('src/forms.tsx', {}, id => id === './api' ? {
    today: () => '2026-04-01T12:00', rub: String,
  } : id === './ozon-links' ? { OzonLinks: () => null } : id === './yandex-links' ? { YandexLinks: () => null } : id === './shipment-documents' ? { FilePicker: () => null } : require(id));
  for (const [minor, value] of [[110000, '1100'], [0, '0']]) {
    const html = renderToStaticMarkup(React.createElement(Forms, {
      kind: 'buy', item: { tax_base_minor: minor }, busy: false, save: async () => {},
      data: { accounts: [], products: [], orders: [] },
    }));
    assert.match(html, new RegExp('Подтвержденная налоговая база, ₽<input[^>]*value="' + value + '"'));
  }
});

test('new shipment uses CNY and requires separate actual RUB payment', () => {
  const { Forms } = load('src/forms.tsx', {}, id => id === './api' ? {
    today: () => '2026-10-30T12:00', rub: String,
  } : id === './ozon-links' ? { OzonLinks: () => null } : id === './yandex-links' ? { YandexLinks: () => null } : id === './shipment-documents' ? { FilePicker: () => null } : require(id));
  const html = renderToStaticMarkup(React.createElement(Forms, {
    kind: 'shipment', busy: false, save: async () => {},
    data: { accounts: [], products: [], orders: [] },
  }));
  assert.match(html, /Закупка \/ шт., ¥/);
  assert.match(html, /Фактически оплачено, ₽<input required=""[^>]*value=""/);
  assert.match(html, /Комиссия карго, %/);
  assert.match(html, /Комиссия за перевод, %/);
});

test('Avito buy form does not offer tax input', () => {
  const { Forms } = load('src/forms.tsx', {}, id => id === './api' ? {
    today: () => '2026-11-25T12:00', rub: String,
  } : id === './ozon-links' ? { OzonLinks: () => null } : id === './yandex-links' ? { YandexLinks: () => null } : id === './shipment-documents' ? { FilePicker: () => null } : require(id));
  const html = renderToStaticMarkup(React.createElement(Forms, {
    kind: 'buy', item: { account_id: 3, tax_base_minor: 279000 }, busy: false, save: async () => {},
    data: { accounts: [{id: 3, marketplace: 'avito'}], products: [], orders: [] },
  }));
  assert.doesNotMatch(html, /Подтвержденная налоговая база|Расчетный налог/);
  assert.doesNotMatch(html, /Все начисления получены/);
  assert.match(html, /деньги автоматически учитываются как полученные/);
});

test('marketplace receipt form records actual bank money without Avito or order checkboxes', () => {
  const { Forms } = load('src/forms.tsx', {}, id => id === './api' ? {
    today: () => '2026-12-06T12:00', rub: String,
  } : id === './ozon-links' ? { OzonLinks: () => null } : id === './yandex-links' ? { YandexLinks: () => null } : id === './shipment-documents' ? { FilePicker: () => null } : require(id));
  const html = renderToStaticMarkup(React.createElement(Forms, {
    kind:'marketplace_receipt',busy:false,save:async()=>{},data:{accounts:[],products:[],orders:[]},
  }));
  assert.match(html,/Поступило на счет, ₽/);
  assert.match(html,/Дата поступления/);
  assert.match(html,/Номер платежного документа/);
  assert.match(html,/Яндекс Маркет/);
  assert.match(html,/не увеличивает прибыль повторно/);
  assert.doesNotMatch(html,/Авито|type="checkbox"/);
});
