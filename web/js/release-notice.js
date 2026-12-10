const keyFor = version => `archive-release-read:${version}`;
const renumberedVersions = new Set(['0.4.1', '0.4.0', '0.3.0', '0.2.0', '0.1.1', '0.1.0']);
const acknowledged = new Set();
let active;
function isRead(version) {
  if (acknowledged.has(version)) return true;
  try {
    if (localStorage.getItem(keyFor(version)) === '1') return true;
    return renumberedVersions.has(version) && localStorage.getItem(keyFor('1' + version.slice(1))) === '1';
  }
  catch { return false; }
}

window.addEventListener('storage', event => {
  if (active && event.key === keyFor(active.version) && event.newValue === '1') active.dialog.close();
});

export async function showReleaseNotice(version) {
  if (!version || active || isRead(version) || document.hidden || document.querySelector('dialog[open]')) return;
  const response = await fetch('/releases.json');
  if (!response.ok) return;
  const release = (await response.json()).find(item => item.version === version);
  if (!release || isRead(version) || document.hidden || document.querySelector('dialog[open]')) return;

  const dialog = document.createElement('dialog');
  dialog.className = 'release-notice';
  dialog.setAttribute('aria-labelledby', 'release-notice-title');
  dialog.innerHTML = '<h2 id="release-notice-title"></h2><ul></ul><button type="button" class="primary">确认</button>';
  dialog.querySelector('h2').textContent = `v${version} 更新内容`;
  for (const note of release.notes) {
    const item = document.createElement('li');
    item.textContent = note;
    dialog.querySelector('ul').append(item);
  }
  function confirm() {
    acknowledged.add(version);
    try { localStorage.setItem(keyFor(version), '1'); } catch {}
    dialog.close();
  }
  dialog.querySelector('button').onclick = confirm;
  dialog.oncancel = event => { event.preventDefault(); confirm(); };
  dialog.onclose = () => { active = undefined; dialog.remove(); };
  active = {version, dialog};
  document.body.append(dialog);
  dialog.showModal();
}
