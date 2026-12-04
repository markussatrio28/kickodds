const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const ts = require('typescript');
const React = require('react');

function load(relative, overrides = {}) {
  const filename = path.resolve(relative);
  const result = { exports: {} };
  const source = ts.transpileModule(fs.readFileSync(filename, 'utf8'), { compilerOptions: { module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX, esModuleInterop: true } }).outputText;
  function localRequire(id) {
    if (Object.hasOwn(overrides, id)) return overrides[id];
    if (id.startsWith('@/') || id.startsWith('.')) {
      const base = id.startsWith('@/') ? path.resolve('src', id.slice(2)) : path.resolve(path.dirname(filename), id);
      const target = ['', '.ts', '.tsx'].map((ext) => base + ext).find((p) => fs.existsSync(p));
      if (target) return load(target, overrides);
    }
    return require(id);
  }
  vm.runInThisContext(`(function(require,module,exports){${source}\n})`, { filename })(localRequire, result, result.exports);
  return result.exports;
}

function mount(file, name, props, overrides = {}) {
  const states = [];
  let cursor = 0;
  let effects = [];
  const hooks = { ...React, useState(initial) {
    const index = cursor++;
    if (!(index in states)) states[index] = typeof initial === 'function' ? initial() : initial;
    return [states[index], (value) => { states[index] = typeof value === 'function' ? value(states[index]) : value; }];
  }, useMemo: (fn) => fn(), useEffect: (fn) => { effects.push(fn); }, useRef: (value) => ({ current: value }), useId: () => 'test-tabs' };
  const Component = load(file, { ...overrides, react: hooks })[name];
  return { render() { cursor = 0; return Component(props); }, effects() { const pending = effects; effects = []; return pending.map((fn) => fn()); } };
}

function elements(tree, predicate = () => true) {
  if (Array.isArray(tree)) return tree.flatMap((node) => elements(node, predicate));
  if (!tree || typeof tree !== 'object') return [];
  return [...(predicate(tree) ? [tree] : []), ...elements(tree.props?.children, predicate)];
}
function text(tree) {
  if (Array.isArray(tree)) return tree.map(text).join('');
  if (tree == null || typeof tree === 'boolean') return '';
  return typeof tree === 'object' ? text(tree.props?.children) : String(tree);
}
const team = { id: 'home', name: 'Home', short_name: 'Home', abbreviation: 'HOM', color_primary: '#111111', color_secondary: '#ffffff', elo_rating: 1500 };
const match = { id: 'test', kickoff_utc: '2026-12-02T18:00:00Z', status: 'SCHEDULED', competition_code: 'EPL', competition_name: 'Premier League', home: team, away: { ...team, id: 'away', name: 'Away' }, prediction: null, evaluation: null, home_form: [], away_form: [], h2h: [], home_availability: [], away_availability: [], news: [], standings_context: [], prediction_history: [] };
module.exports = { load, mount, elements, text, match };
