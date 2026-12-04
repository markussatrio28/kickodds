const assert = require('node:assert/strict');
const { test } = require('node:test');
const { mount, elements, text, match } = require('./frontend-helpers.cjs');

test('visible refresh updates route, ignores hidden interval and removes listeners', () => {
  const originalWindow = global.window, originalDocument = global.document;
  const originalSet = global.setInterval, originalClear = global.clearInterval;
  const listeners = {}, removed = [];
  let tick, cleared, refreshes = 0;
  global.window = { addEventListener: (key, fn) => { listeners[key] = fn; }, removeEventListener: key => removed.push(key) };
  global.document = { visibilityState: 'hidden', addEventListener: (key, fn) => { listeners[key] = fn; }, removeEventListener: key => removed.push(key) };
  global.setInterval = fn => { tick = fn; return 42; };
  global.clearInterval = id => { cleared = id; };
  try {
    const component = mount('src/components/LiveRefresh.tsx', 'LiveRefresh', {}, { 'next/navigation': { useRouter: () => ({refresh: () => refreshes++}) } });
    component.render();
    const cleanups = component.effects();
    tick(); assert.equal(refreshes, 0);
    global.document.visibilityState = 'visible';
    tick(); listeners.focus(); listeners.visibilitychange();
    assert.equal(refreshes, 3);
    cleanups.forEach(fn => fn?.());
    assert.equal(cleared, 42);
    assert.deepEqual(removed.sort(), ['focus', 'visibilitychange']);
  } finally { global.window = originalWindow; global.document = originalDocument; global.setInterval = originalSet; global.clearInterval = originalClear; }
});


test('detail tabs support arrows, Home and End with one tab stop and labeled panel', () => {
  const component = mount('src/components/MatchDetailTabs.tsx', 'MatchDetailTabs', { match });
  const tabs = () => elements(component.render(), (node) => node.props?.role === 'tab');
  let current = tabs();
  assert.deepEqual(current.map((node) => node.props.tabIndex), [0, -1, -1, -1, -1]);
  let focused;
  const targets = current.map((_, index) => ({ focus: () => { focused = index; } }));
  const event = (key) => ({ key, preventDefault() {}, currentTarget: { parentElement: { querySelectorAll: () => targets } } });
  current[0].props.onKeyDown(event('ArrowLeft'));
  assert.equal(focused, 4);
  current = tabs();
  assert.equal(current[4].props['aria-selected'], true);
  current[4].props.onKeyDown(event('Home'));
  assert.equal(focused, 0);
  current = tabs();
  current[0].props.onKeyDown(event('End'));
  assert.equal(focused, 4);
  const panel = elements(component.render(), (node) => node.props?.role === 'tabpanel')[0];
  assert.equal(panel.props['aria-labelledby'], tabs()[4].props.id);
});

test('date filters are native pressed buttons, not incomplete ARIA tabs', () => {
  const component = mount('src/components/ScheduleClient.tsx', 'ScheduleClient', { matches: [], todayWibKey: '2026-12-02' });
  const tree = component.render();
  assert.equal(elements(tree, (node) => ['tab', 'tablist'].includes(node.props?.role)).length, 0);
  const upcoming = elements(tree, (node) => node.type === 'button' && text(node).includes('Mendatang'))[0];
  assert.equal(upcoming.props['aria-pressed'], true);
  const high = elements(tree, (node) => node.type === 'button' && text(node).includes('Keyakinan Tinggi'))[0];
  assert.equal(high.props['aria-pressed'], false);
  high.props.onClick();
  const next = elements(component.render(), (node) => node.type === 'button' && text(node).includes('Keyakinan Tinggi'))[0];
  assert.equal(next.props['aria-pressed'], true);
});

test('postponed countdown shows explicit status, never time remaining', () => {
  const component = mount('src/components/Countdown.tsx', 'Countdown', { kickoffUtc: match.kickoff_utc, status: 'POSTPONED' });
  const cleanups = component.effects();
  try { assert.equal(text(component.render()), 'Ditunda'); } finally { cleanups.forEach((fn) => fn?.()); }
});

test('upcoming filter excludes postponed and finished but retains live overnight', () => {
  const items = ['POSTPONED', 'FINISHED', 'SCHEDULED', 'LINEUP_READY', 'LIVE'].map((status) => ({ ...match, id: status, status }));
  items[4].kickoff_utc = '2026-12-01T16:00:00Z';
  const component = mount('src/components/ScheduleClient.tsx', 'ScheduleClient', { matches: items, todayWibKey: '2026-12-02' });
  const cards = elements(component.render(), (node) => !!node.props?.match);
  assert.deepEqual(cards.map((node) => node.props.match.id).sort(), ['LINEUP_READY', 'LIVE', 'SCHEDULED']);
});

test('card favorites are separate from match link and expose pressed state', () => {
  let toggled;
  const component = mount('src/components/MatchCard.tsx', 'MatchCard', { match, favTeams: ['home'], onToggleFavTeam: (id) => { toggled = id; } });
  const tree = component.render();
  const links = elements(tree, (node) => !!node.props?.href);
  assert.equal(links.length, 1);
  assert.equal(elements(links[0].props.children, (node) => node.type === 'button').length, 0, 'button nested in link');
  const buttons = elements(tree, (node) => node.type === 'button');
  assert.equal(buttons[0].props['aria-pressed'], true);
  assert.equal(buttons[1].props['aria-pressed'], false);
  buttons[1].props.onClick({});
  assert.equal(toggled, 'away');
});
