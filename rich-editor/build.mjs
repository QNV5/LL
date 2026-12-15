import { build } from 'esbuild';
import { readFile, writeFile } from 'node:fs/promises';

// The archive already loads a local copy of markdown-it before its JS modules.
const result = await build({
  stdin: {
    resolveDir: process.cwd(),
    contents: `
      import 'prosemirror-view/style/prosemirror.css';
      export { Schema, Slice } from 'prosemirror-model';
      export { EditorState } from 'prosemirror-state';
      export { EditorView } from 'prosemirror-view';
      export { MarkdownParser, MarkdownSerializer, defaultMarkdownParser, defaultMarkdownSerializer, schema } from 'prosemirror-markdown';
      export { baseKeymap, setBlockType, toggleMark, wrapIn, lift, chainCommands, exitCode } from 'prosemirror-commands';
      export { keymap } from 'prosemirror-keymap';
      export { inputRules, textblockTypeInputRule, wrappingInputRule, undoInputRule } from 'prosemirror-inputrules';
      export { history, undo, redo } from 'prosemirror-history';
      export { wrapInList, splitListItem, liftListItem, sinkListItem } from 'prosemirror-schema-list';
    `,
  },
  plugins: [{
    name: 'local-markdown-it',
    setup(build) {
      build.onResolve({ filter: /^markdown-it$/ }, () => ({ path: 'markdown-it', namespace: 'local' }));
      build.onLoad({ filter: /.*/, namespace: 'local' }, () => ({ contents: 'export default window.markdownit;' }));
    },
  }],
  bundle: true, format: 'esm', target: 'es2020', minify: true, metafile: true,
  outfile: '../web/vendor/prosemirror.js',
  banner: { js: '/*! ProseMirror and dependencies. See prosemirror.LICENSE. Build with rich-editor/build.mjs. */' },
});

const packages = new Set(Object.keys(result.metafile.inputs).filter(file => file.startsWith('node_modules/')).map(file => file.split('/')[1]));
const notices = [];
for (const name of [...packages].sort()) {
  const license = await readFile('node_modules/' + name + '/LICENSE', 'utf8');
  notices.push(name + '\n\n' + license.trim().replace(/[ \t]+$/gm, ''));
}
await writeFile('../web/vendor/prosemirror.LICENSE', notices.join('\n\n') + '\n');
