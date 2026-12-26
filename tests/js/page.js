// Loads the real static/app.js into a minimal stand-in for a browser page.
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const SOURCE = fs.readFileSync(path.join(__dirname, '../../static/app.js'), 'utf8');

function element() {
  const listeners = {};
  return {
    listeners, dataset: {}, style: {}, value: '', scrollHeight: 0,
    classList: { add() {}, remove() {}, toggle() {}, contains: () => false },
    addEventListener(name, listener) { listeners[name] = listener; },
    setAttribute() {}, appendChild() {}, remove() {},
    querySelector: element, querySelectorAll: () => [],
    set textContent(text) {
      this.escaped = String(text).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
    },
    get innerHTML() { return this.escaped || ''; },
    set innerHTML(html) {},
  };
}

// Returns the page's global object and a function that finds its elements.
exports.loadPage = function (fetch) {
  const elements = {};
  const find = (selector) => (elements[selector] ??= element());
  const page = {
    console, fetch, setTimeout() {}, requestAnimationFrame() {},
    AbortSignal: { timeout: () => null },
    matchMedia: () => ({ matches: false, addEventListener() {} }),
    localStorage: { getItem: () => 'key', setItem() {} },
    document: {
      documentElement: { dataset: {} }, readyState: 'done',
      addEventListener() {}, querySelector: find, createElement: element,
    },
  };
  vm.runInNewContext(SOURCE, page);
  return { page, find };
};

exports.reply = (data, ok = true) => ({ ok, json: async () => data });
