export function createMarkdown() {
  const markdown = window.markdownit({ html: false, breaks: true }).disable('image');
  markdown.validateLink = url => /^https?:\/\//i.test(url);
  return markdown;
}

const markdown = createMarkdown();
markdown.renderer.rules.table_open = () => '<div class="chat-table"><table>';
markdown.renderer.rules.table_close = () => '</table></div>';
markdown.renderer.rules.link_open = (tokens, index, opts, env, self) => {
  tokens[index].attrSet('target', '_blank');
  tokens[index].attrSet('rel', 'noopener noreferrer');
  return self.renderToken(tokens, index, opts);
};
export function renderMarkdown(text) {
  const wrapper = /^(`{3,}|~{3,})(?:markdown|md)[ \t]*\r?\n([\s\S]*)\r?\n\1$/i.exec(text.trim());
  return markdown.render(wrapper ? wrapper[2] : text);
}
