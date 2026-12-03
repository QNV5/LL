import './relationship-canvas.js';
import { wireCharacterFilters } from './character-filter.js';
export function mountGroupGraph(container, works, characters, appearances, edges) {
  const people = new Map(characters.map(person => [person.id, person]));
  const guestWorks = new Map();
  for (const appearance of appearances) {
    const titles = guestWorks.get(appearance.character_id) || [];
    titles.push(works[appearance.target]);
    guestWorks.set(appearance.character_id, titles);
  }
  function element(tag, text, className) {
    const node = document.createElement(tag);
    if (text) node.textContent = text;
    if (className) node.className = className;
    return node;
  }
  const validEdges = edges.filter(edge => people.has(edge.source_id) && people.has(edge.target_id));
  const selector = element('select');
  selector.append(new Option('全部角色', ''));
  for (const person of characters) selector.append(new Option(person.name + ' · ' + works[person.project_id], person.id));
  const label = element('label', '聚焦角色 ');
  label.append(selector);
  const plot = element('div', '', 'group-network');
  function draw() {
    const edges = validEdges.filter(e => !selector.value || [e.source_id,e.target_id].includes(selector.value));
    const ids = new Set([selector.value, ...edges.flatMap(e => [e.source_id,e.target_id])]);
    const nodes = characters.filter(n => !selector.value || ids.has(n.id)).map(n => ({
      ...n, work: works[n.project_id], guest: (guestWorks.get(n.id) || []).map(title => `登场于《${title}》`).join('、')
    }));
    const view = document.createElement('relationship-canvas');
    view.dataset.graph = JSON.stringify({groupByWork: true, nodes, edges: edges.map(e => ({...e, work: works[e.project_id]}))});
    plot.replaceChildren(view);
  }
  container.replaceChildren(label, plot);
  selector.dataset.characterSelect = '';
  wireCharacterFilters(container);
  selector.onchange = draw;
  draw();
}
