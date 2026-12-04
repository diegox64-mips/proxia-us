const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const source = fs.readFileSync(
  path.join(__dirname, 'static/pages/js/lead-ta-settings.js'),
  'utf8',
);

function makeControl() {
  const listeners = {};
  const control = {
    dataset: {
      company: '1', enabled: 'false', minutes: '', version: '0',
      canAdjust: 'true',
    },
    querySelector(selector) {
      return this.elements[selector];
    },
    elements: {
      '[data-ta-enabled]': {checked: false, disabled: false, addEventListener: (name, fn) => { listeners['enabled:' + name] = fn; }},
      '[data-ta-minutes]': {value: '5', disabled: false, addEventListener: (name, fn) => { listeners['minutes:' + name] = fn; }},
      '[data-ta-feedback]': {textContent: ''},
      '[data-ta-status]': {classList: {toggle() {}}, setAttribute() {}, title: ''},
      '[name=csrfmiddlewaretoken]': {value: 'token'},
    },
    listeners,
  };
  return control;
}

test('503 não marca o TA como salvo nem reenvia o POST', async () => {
  const control = makeControl();
  const requests = [];
  const context = {
    document: {
      hidden: false,
      activeElement: null,
      querySelectorAll: () => [control],
      addEventListener() {},
    },
    window: {
      addEventListener() {}, setInterval() {},
      setTimeout: () => 1, clearTimeout() {},
    },
    fetch: async (url, options = {}) => {
      requests.push({url, options});
      if (options.method === 'POST') return {ok: false, status: 503};
      return {ok: true, status: 200, json: async () => ({
        company_id: 1, enabled: false, minutes: null, version: 0, can_adjust: true,
      })};
    },
    URLSearchParams,
    AbortController,
    encodeURIComponent,
    Number,
  };
  vm.runInNewContext(source, context);
  control.elements['[data-ta-enabled]'].checked = true;
  await control.listeners['enabled:change']();
  assert.equal(requests.filter((item) => item.options.method === 'POST').length, 1);
  assert.equal(control.elements['[data-ta-enabled]'].checked, false);
  assert.match(control.elements['[data-ta-feedback]'].textContent, /não foi concluída/);
});
