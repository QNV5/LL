// Filter in place so checked items and the selected endpoint survive searches.
export function addTextFilter(anchor, items, label = '筛选角色', text = item => item.textContent) {
  if (!items.length) return;
  const box = document.createElement('div');
  box.className = 'item-search';
  const input = document.createElement('input');
  input.type = 'search';
  input.placeholder = label;
  input.setAttribute('aria-label', label);
  const status = document.createElement('small');
  status.setAttribute('role', 'status');
  box.append(input, status);
  anchor.before(box);
  input.onkeydown = event => { if (event.key === 'Enter') event.preventDefault(); };
  input.oninput = () => {
    const term = input.value.trim().toLocaleLowerCase();
    let count = 0;
    for (const item of items) {
      const matches = text(item).toLocaleLowerCase().includes(term);
      item.hidden = !matches;
      if (matches) count++;
    }
    status.textContent = term ? `${count} 项匹配` : '';
  };
}

const positionDropdown = new WeakMap();

function followDropdown(event) {
  const popup = document.querySelector('.searchable-select-popup:popover-open');
  if (!popup || (event.target instanceof Node && popup.contains(event.target))) return;
  positionDropdown.get(popup)?.(event.target);
}

if (HTMLElement.prototype.showPopover) {
  window.addEventListener('scroll', followDropdown, {capture: true, passive: true});
  window.addEventListener('resize', followDropdown);
}

export function makeSearchable(select) {
  if (!HTMLElement.prototype.showPopover || select.hidden || !select.options.length) return;
  const label = select.closest('label');
  const title = select.getAttribute('aria-label') || label?.firstChild?.textContent.trim() || '角色';
  const field = document.createElement('div');
  field.className = label?.className || '';
  field.classList.add('searchable-field');
  if (label) {
    label.replaceWith(field);
    field.append(...label.childNodes);
  } else {
    select.before(field);
    field.append(select);
  }

  const trigger = document.createElement('button');
  trigger.type = 'button';
  trigger.className = 'searchable-select-trigger';
  const popup = document.createElement('div');
  popup.className = 'searchable-select-popup';
  popup.popover = 'auto';
  popup.setAttribute('role', 'dialog');
  popup.setAttribute('aria-label', title);
  trigger.popoverTargetElement = popup;

  const query = document.createElement('input');
  query.type = 'search';
  query.autofocus = true;
  query.placeholder = '查找' + title;
  query.setAttribute('aria-label', query.placeholder);
  const results = document.createElement('div');
  results.className = 'searchable-select-results';
  const empty = document.createElement('small');
  empty.setAttribute('role', 'status');
  empty.textContent = '没有匹配的选项';
  popup.append(query, results, empty);
  field.append(trigger, popup);
  select.hidden = true;

  function sync() {
    trigger.disabled = select.matches(':disabled');
    trigger.textContent = Array.from(select.selectedOptions, option => option.label).join('、') || '请选择';
    trigger.setAttribute('aria-label', title + '：' + trigger.textContent);
    if (select.multiple) trigger.title = trigger.textContent;
  }
  select.addEventListener('change', sync);
  sync();

  function render() {
    const term = query.value.trim().toLocaleLowerCase();
    const options = Array.from(select.options).filter(option =>
      !option.hidden && option.label.toLocaleLowerCase().includes(term)
    );
    results.replaceChildren(...options.map(option => {
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = option.label;
      button.disabled = option.matches(':disabled');
      const selectionAttribute = select.multiple ? 'aria-pressed' : 'aria-current';
      button.setAttribute(selectionAttribute, String(option.selected));
      button.onclick = () => {
        if (select.multiple) {
          option.selected = !option.selected;
          button.setAttribute(selectionAttribute, String(option.selected));
          select.dispatchEvent(new Event('change', {bubbles: true}));
          return;
        }
        const changed = !option.selected;
        select.selectedIndex = option.index;
        popup.hidePopover();
        trigger.focus();
        if (changed) select.dispatchEvent(new Event('change', {bubbles: true}));
      };
      return button;
    }));
    empty.hidden = options.length > 0;
    results.scrollTop = 0;
  }

  function position(scrollTarget) {
    const rect = trigger.getBoundingClientRect();
    const scrollBounds = scrollTarget instanceof Element && scrollTarget.contains(trigger)
      ? scrollTarget.getBoundingClientRect()
      : null;
    const top = Math.max(0, scrollBounds?.top ?? 0);
    const bottom = Math.min(innerHeight, scrollBounds?.bottom ?? innerHeight);
    if (scrollTarget && (rect.bottom <= top || rect.top >= bottom || !rect.width)) {
      popup.hidePopover();
      return;
    }
    const width = Math.min(Math.max(rect.width, 220), innerWidth - 16);
    const below = innerHeight - rect.bottom - 12;
    const above = rect.top - 12;
    const openAbove = below < 240 && above > below;
    popup.style.width = width + 'px';
    popup.style.left = Math.max(8, Math.min(rect.left, innerWidth - width - 8)) + 'px';
    popup.style.top = openAbove ? 'auto' : rect.bottom + 4 + 'px';
    popup.style.bottom = openAbove ? innerHeight - rect.top + 4 + 'px' : 'auto';
    popup.style.maxHeight = Math.max(below, openAbove ? above : 0) + 'px';
  }
  positionDropdown.set(popup, position);
  popup.addEventListener('beforetoggle', event => {
    if (event.newState !== 'open') return;
    position();
    query.value = '';
    render();
  });
  query.addEventListener('input', render);
  popup.addEventListener('keydown', event => {
    if (event.isComposing) return;
    const buttons = [...results.querySelectorAll('button:enabled')];
    const index = buttons.indexOf(document.activeElement);
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      const next = event.key === 'ArrowDown' ? buttons[index + 1] : buttons[index - 1];
      if (next) next.focus();
      else if (event.key === 'ArrowUp') query.focus();
    } else if (event.key === 'Enter' && event.target === query) {
      event.preventDefault();
      buttons[0]?.click();
    }
  });
}

export function wireCharacterFilters(root) {
  for (const select of root.querySelectorAll('select:is([name="character"],[name="storyMember"],[name="mediaMember"],[data-onchange="graphFocus"],[data-onchange="reviewMember"],[data-character-select])')) {
    makeSearchable(select);
  }
  for (const group of root.querySelectorAll('.checks:has([name="character_ids"]), [data-person-list]')) {
    addTextFilter(group, [...group.children], '筛选角色');
  }
}
