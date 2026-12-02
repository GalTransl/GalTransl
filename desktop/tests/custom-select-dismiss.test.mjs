import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createElement as h } from 'react';
import { act, create } from 'react-test-renderer';
import { createTypeScriptLoader } from './helpers/load-typescript.mjs';

function fixture() {
  const listeners = new Map();
  const changes = [];
  const label = { contains: (target) => target.area === 'label' || target.area === 'trigger' };
  const container = {
    contains: (target) => target.area === 'trigger',
    closest: (selector) => selector === 'label' ? label : null,
    getBoundingClientRect: () => ({ top: 100, bottom: 148, left: 20, width: 300 }),
  };
  const panel = { contains: (target) => target.area === 'panel', querySelector: () => null };
  const load = createTypeScriptLoader({
    document: {
      body: {},
      addEventListener(type, listener, capture = false) {
        if (!listeners.has(type)) listeners.set(type, new Map());
        listeners.get(type).set(listener, capture);
      },
      removeEventListener(type, listener) { listeners.get(type)?.delete(listener); },
    },
    window: { innerHeight: 900, innerWidth: 1200, addEventListener() {}, removeEventListener() {} },
  }, {
    'react-dom': { createPortal: (children) => children },
    './UiMotion': {
      m: { div: 'div' }, useIsPresent: () => true,
      MotionConfig: ({ children }) => children, AnimatePresence: ({ children }) => children,
    },
    '../lib/useUiAnimations': { useUiAnimations: () => false },
  });
  const { CustomSelect } = load(new URL('../src/components/CustomSelect.tsx', import.meta.url));
  let view;
  act(() => {
    view = create(h('label', null, h('span', null, 'Field title'),
      h(CustomSelect, { value: 'a', onChange: (event) => changes.push(event.target.value) },
        h('option', { value: 'a' }, 'First'), h('option', { value: 'b' }, 'Second'))), {
      createNodeMock: (element) => element.props.role === 'listbox' ? panel : container,
    });
  });
  const trigger = () => view.root.findByProps({ 'aria-haspopup': 'listbox' });
  return {
    view, changes,
    expanded: () => trigger().props['aria-expanded'],
    click(area) {
      const event = { target: { area }, defaultPrevented: false, preventDefault() { this.defaultPrevented = true; } };
      for (const type of ['mousedown', 'mouseup', 'click']) {
        act(() => {
          const handlers = [...(listeners.get(type)?.entries() ?? [])];
          for (const [listener] of handlers.filter(([, capture]) => capture)) listener(event);
          if (type === 'click' && area === 'trigger') trigger().props.onClick(event);
          for (const [listener] of handlers.filter(([, capture]) => !capture)) listener(event);
        });
      }
      // Native labels forward an unprevented click on their text/padding to the associated button.
      if (area === 'label' && !event.defaultPrevented) act(() => trigger().props.onClick(event));
      return event;
    },
    dispose: () => act(() => view.unmount()),
  };
}

test('clicking the surrounding label closes an open dropdown without its forwarded click reopening it', () => {
  const f = fixture();
  try {
    f.click('trigger');
    assert.equal(f.expanded(), true);
    f.click('label');
    assert.equal(f.expanded(), false);
    assert.deepEqual(f.changes, []);
    f.click('label');
    assert.equal(f.expanded(), true);
    f.click('trigger');
    assert.equal(f.expanded(), false);
  } finally { f.dispose(); }
});

test('outside clicks dismiss the dropdown without preventing other controls from receiving the click', () => {
  const f = fixture();
  try {
    f.click('trigger');
    assert.equal(f.click('outside').defaultPrevented, false);
    assert.equal(f.expanded(), false);
    assert.deepEqual(f.changes, []);
  } finally { f.dispose(); }
});

test('clicking inside the dropdown leaves it open and choosing an option still selects and dismisses it', () => {
  const f = fixture();
  try {
    f.click('trigger');
    f.click('panel');
    assert.equal(f.expanded(), true);
    act(() => f.view.root.findAllByProps({ role: 'option' })[1].props.onClick({ preventDefault() {}, stopPropagation() {} }));
    assert.equal(f.expanded(), false);
    assert.deepEqual(f.changes, ['b']);
  } finally { f.dispose(); }
});
