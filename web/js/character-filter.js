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
export function wireCharacterFilters(root) {
  for (const select of root.querySelectorAll('select:is([name="character"],[name="storyMember"],[name="mediaMember"],[data-onchange="graphFocus"],[data-onchange="reviewMember"],[data-character-select])')) {
    const label = select.closest('label');
    const title = select.getAttribute('aria-label') || label?.firstChild?.textContent.trim() || '角色';
    addTextFilter(label || select, [...select.options].filter(o=>o.value !== ''), '查找' + title);
  }
  for (const group of root.querySelectorAll('.checks:has([name="character_ids"]), [data-person-list]')) {
    addTextFilter(group, [...group.children], '筛选角色');
  }
}
