export const escapeCardText = value => String(value ?? '').replace(/[&<>"']/g, character =>
  ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'})[character]
);

export function cardCover(name, url) {
  const initials = Array.from(name.trim()).slice(0, 2).join('');
  return `<div class="project-card-cover" aria-hidden="true">
    <span>${escapeCardText(initials)}</span>
    ${url ? `<img src="${escapeCardText(url)}" alt="" loading="lazy">` : ''}
  </div>`;
}

export function showCardCovers(root) {
  for (const image of root.querySelectorAll('.project-card-cover img')) {
    const show = () => { if (image.naturalWidth) image.classList.add('is-loaded'); };
    image.addEventListener('load', show, {once: true});
    if (image.complete) show();
  }
}

export function projectCard({name, cover, description, href, metadata = '', summary = '', actions, className = ''}) {
  return `<article class="panel project-card ${className}">
    ${cardCover(name, cover)}
    ${metadata}
    <h2><a href="${escapeCardText(href)}">${escapeCardText(name)}</a></h2>
    <p class="project-description">${escapeCardText(description)}</p>
    ${summary ? `<p class="muted">${escapeCardText(summary)}</p>` : ''}
    <div class="actions">${actions}</div>
  </article>`;
}
