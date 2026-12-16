import { createMarkdown } from './markdown.js';
import {
  Schema, Slice, EditorState, EditorView, MarkdownParser, MarkdownSerializer,
  defaultMarkdownParser, defaultMarkdownSerializer, schema as base,
  baseKeymap, setBlockType, toggleMark, wrapIn, lift, chainCommands, exitCode,
  keymap, inputRules, textblockTypeInputRule, wrappingInputRule, undoInputRule,
  history, undo, redo, wrapInList, splitListItem, liftListItem, sinkListItem,
} from '../vendor/prosemirror.js';

// Use the same Markdown dialect and link restrictions as the archive reader.
// Media belongs in the media library. Never load images from pasted or model text.
const tokenizer = createMarkdown();
const link = base.spec.marks.get('link');
const cell = tag => ({
  content: 'text*', isolating: true, attrs: { align: { default: '' } },
  parseDOM: [{ tag }], toDOM: node => [tag, { style: node.attrs.align || null }, 0],
});
const schema = new Schema({
  nodes: base.spec.nodes.remove('image')
    .update('heading', { ...base.spec.nodes.get('heading'), content: 'text*' })
    .append({
      table: { group: 'block', content: 'row+', isolating: true, parseDOM: [{ tag: 'table' }], toDOM: () => ['table', ['tbody', 0]] },
      row: { content: '(th | td)+', parseDOM: [{ tag: 'tr' }], toDOM: () => ['tr', 0] },
      th: cell('th'), td: cell('td'),
    }),
  marks: base.spec.marks.update('link', {
    ...link, parseDOM: [{ tag: 'a[href]', getAttrs(dom) {
      const href = dom.getAttribute('href');
      return tokenizer.validateLink(href) ? { href, title: dom.getAttribute('title') } : false;
    } }],
    toDOM: mark => ['a', { ...mark.attrs, target: '_blank', rel: 'noopener noreferrer' }, 0],
  }).addBefore('code', 'strike', {
    parseDOM: [{ tag: 's' }, { tag: 'del' }, { style: 'text-decoration=line-through' }], toDOM: () => ['s', 0],
  }),
});
const tokens = { ...defaultMarkdownParser.tokens };
delete tokens.image;
const alignment = token => ({ align: token.attrGet('style') || '' });
const parser = new MarkdownParser(schema, tokenizer, {
  ...tokens, softbreak: { node: 'hard_break' }, s: { mark: 'strike' },
  table: { block: 'table' }, tr: { block: 'row' }, thead: { ignore: true }, tbody: { ignore: true },
  th: { block: 'th', getAttrs: alignment }, td: { block: 'td', getAttrs: alignment },
});
const serializer = new MarkdownSerializer({
  ...defaultMarkdownSerializer.nodes,
  // The archive renders soft line breaks, including the single newlines of older stories.
  hard_break(state) { state.write('\n'); },
  table(state, table) {
    const separators = { 'text-align:center': ':---:', 'text-align:right': '---:', 'text-align:left': ':---' };
    table.forEach((row, _, index) => {
      const values = [], rules = [];
      row.forEach(cell => {
        const paragraph = schema.nodes.paragraph.create(null, cell.content);
        const text = serializer.serialize(schema.nodes.doc.create(null, paragraph));
        values.push(text.replace(/\|/g, '\\|'));
        rules.push(separators[cell.attrs.align] || '---');
      });
      if (index) state.ensureNewLine();
      state.write('| ' + values.join(' | ') + ' |');
      if (!index) {
        state.ensureNewLine();
        state.write('| ' + rules.join(' | ') + ' |');
      }
    });
    state.closeBlock(table);
  },
}, {
  ...defaultMarkdownSerializer.marks,
  strike: { open: '~~', close: '~~', mixable: true, expelEnclosingWhitespace: true },
});

const { nodes, marks } = schema;
const plugins = [
  history(),
  inputRules({ rules: [
    textblockTypeInputRule(/^(#{1,6})\s$/, nodes.heading, m => ({ level: m[1].length })),
    wrappingInputRule(/^\s*>\s$/, nodes.blockquote),
    wrappingInputRule(/^\s*[-+*]\s$/, nodes.bullet_list, { tight: true }),
    wrappingInputRule(/^(\d+)\.\s$/, nodes.ordered_list, m => ({ order: Number(m[1]), tight: true })),
  ] }),
  keymap({
    'Mod-z': undo, 'Shift-Mod-z': redo, 'Mod-y': redo, Backspace: undoInputRule,
    'Mod-b': toggleMark(marks.strong), 'Mod-i': toggleMark(marks.em),
    Enter: splitListItem(nodes.list_item), Tab: sinkListItem(nodes.list_item), 'Shift-Tab': liftListItem(nodes.list_item),
    'Shift-Enter': chainCommands(exitCode, (state, dispatch) => {
      if (!state.selection.$from.parent.type.contentMatch.matchType(nodes.hard_break)) return false;
      dispatch?.(state.tr.replaceSelectionWith(nodes.hard_break.create()).scrollIntoView());
      return true;
    }),
  }),
  keymap(baseKeymap),
];

function inside(state, type) {
  const { $from } = state.selection;
  for (let depth = $from.depth; depth > 0; depth--) {
    if ($from.node(depth).type === type) return true;
  }
  return false;
}
function list(type) {
  return (state, dispatch) => inside(state, type)
    ? liftListItem(nodes.list_item)(state, dispatch)
    : wrapInList(type, { tight: true })(state, dispatch);
}
const controls = [
  ['加粗', '<b>B</b>', toggleMark(marks.strong), marks.strong],
  ['斜体', '<i>I</i>', toggleMark(marks.em), marks.em],
  ['删除线', '<s>S</s>', toggleMark(marks.strike), marks.strike],
  ['行内代码', '&lt;/&gt;', toggleMark(marks.code), marks.code],
  ['无序列表', '• 列表', list(nodes.bullet_list), nodes.bullet_list],
  ['有序列表', '1. 列表', list(nodes.ordered_list), nodes.ordered_list],
  ['引用', '❝', (state, dispatch) => (inside(state, nodes.blockquote) ? lift : wrapIn(nodes.blockquote))(state, dispatch), nodes.blockquote],
  ['撤销', '↶', undo], ['重做', '↷', redo],
];

// The named textarea is the single form value, including when FormData is read
// immediately after typing. Merely opening a legacy record never rewrites it.
class RichEditor extends HTMLElement {
  connectedCallback() {
    this.source = this.querySelector('textarea');
    this.toolbar = document.createElement('div');
    this.toolbar.className = 'rich-tools';
    this.toolbar.setAttribute('role', 'group');
    const name = this.source.getAttribute('aria-label');
    this.toolbar.setAttribute('aria-label', name + '格式');
    this.toolbar.innerHTML = `<select aria-label="段落样式"><option value="0">正文</option>
      ${[1, 2, 3, 4, 5, 6].map(n => `<option value="${n}">标题 ${n}</option>`).join('')}</select>
      ${controls.map(([label, icon]) => `<button type="button" title="${label}" aria-label="${label}">${icon}</button>`).join('')}
      <button type="button" class="rich-mode" title="切换编辑模式">Markdown</button>`;
    this.prepend(this.toolbar);
    this.block = this.toolbar.querySelector('select');
    this.block.onchange = () => {
      const level = Number(this.block.value);
      this.run(level ? setBlockType(nodes.heading, { level }) : setBlockType(nodes.paragraph));
    };
    this.buttons = [...this.toolbar.querySelectorAll('button')];
    this.mode = this.buttons.pop();
    this.buttons.forEach((button, i) => {
      button.onmousedown = event => event.preventDefault();
      button.onclick = () => this.run(controls[i][2]);
    });
    this.mode.onclick = () => {
      this.setSourceMode(this.source.hidden);
      this.focus();
    };
    this.view = new EditorView(this, {
      state: this.parse(),
      attributes: { class: 'chat-markdown rich-surface', role: 'textbox', 'aria-multiline': 'true', 'aria-label': name, 'data-placeholder': this.source.placeholder },
      clipboardTextParser: text => Slice.maxOpen(parser.parse(text).content),
      // Keep a pasted quote wrapped even when the selection is inside a paragraph.
      transformPasted: slice => slice.content.firstChild?.type === nodes.blockquote
        ? new Slice(slice.content, 0, 0) : slice,
      dispatchTransaction: transaction => {
        const next = this.view.state.apply(transaction);
        this.view.updateState(next);
        if (transaction.docChanged) {
          this.source.value = next.doc.eq(this.initialDoc) ? this.initialText : serializer.serialize(next.doc);
          this.rendered = this.source.value;
          this.source.dispatchEvent(new Event('input', { bubbles: true }));
        }
        this.refreshTools();
      },
    });
    this.setSourceMode(false);
  }

  disconnectedCallback() {
    this.view.destroy();
    this.toolbar.remove();
  }

  parse() {
    this.initialText = this.rendered = this.source.value;
    this.initialDoc = parser.parse(this.initialText);
    return EditorState.create({ doc: this.initialDoc, plugins });
  }

  get value() { return this.source.value; }
  set value(text) {
    this.source.value = text;
    this.setSourceMode(false);
  }

  setSourceMode(sourceMode) {
    if (!sourceMode && this.rendered !== this.source.value) this.view.updateState(this.parse());
    this.source.hidden = !sourceMode;
    this.view.dom.hidden = sourceMode;
    this.mode.textContent = sourceMode ? '返回富文本' : 'Markdown';
    this.mode.setAttribute('aria-pressed', String(sourceMode));
    this.block.hidden = sourceMode;
    for (const button of this.buttons) button.hidden = sourceMode;
    if (!sourceMode) this.refreshTools();
  }

  focus() {
    if (this.source.hidden) this.view.focus();
    else this.source.focus();
  }

  run(command) {
    command(this.view.state, this.view.dispatch, this.view);
    this.view.focus();
    this.refreshTools();
  }

  refreshTools() {
    const state = this.view.state, { $from } = state.selection;
    this.block.value = String($from.parent.attrs.level || 0);
    this.buttons.forEach((button, i) => {
      const [, , command, type] = controls[i];
      if (!type) button.disabled = !command(state);
      else {
        const { empty, from, to } = state.selection;
        const active = type.isInSet
          ? (empty ? type.isInSet(state.storedMarks || $from.marks()) : state.doc.rangeHasMark(from, to, type))
          : inside(state, type);
        button.setAttribute('aria-pressed', String(Boolean(active)));
      }
    });
  }
}
customElements.define('ll-rich-editor', RichEditor);
