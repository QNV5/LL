import { showReleaseNotice } from './release-notice.js';

let version;
let edited = false;
let prompt;
for (const event of ['input', 'change']) {
  document.addEventListener(event, () => { edited = true; }, true);
}

function offerReload() {
  if (prompt) return;
  prompt = document.createElement('aside');
  prompt.className = 'reload-notice';
  prompt.setAttribute('role', 'status');
  const button = document.createElement('button');
  button.textContent = '刷新页面';
  button.onclick = () => location.reload();
  prompt.append('页面有更新，请先保存正在编辑的内容。', button);
  document.body.append(prompt);
}

async function check() {
  try {
    const response = await fetch('/api/ui-version', {cache: 'no-store'});
    if (!response.ok) return;
    const next = await response.json();
    if (version && next.style !== version.style) {
      for (const link of document.querySelectorAll('link[rel="stylesheet"]')) {
        const url = new URL(link.href);
        url.searchParams.set('v', next.style);
        link.href = url.href;
      }
    }
    if (version && next.page !== version.page) {
      if (edited || document.querySelector('dialog[open]')) offerReload();
      else { location.reload(); return; }
    }
    version = next;
    await showReleaseNotice(next.version);
  } catch {
    // A local service restart can briefly interrupt polling.
  } finally {
    setTimeout(check, 2000);
  }
}
check();
