const list = document.querySelector('#release-list');
const status = document.querySelector('#release-status');
try {
  const response = await fetch('/releases.json');
  if (!response.ok) throw new Error();
  const releases = await response.json();
  const articles = releases.map(({version, date, notes}, index) => {
    const article = document.createElement('article');
    article.className = 'release-entry';
    const header = document.createElement('header');
    header.className = 'release-entry-header';
    const heading = document.createElement('h2');
    heading.textContent = `v${version}`;
    header.append(heading);
    if (index === 0) {
      const badge = document.createElement('span');
      badge.className = 'release-current';
      badge.textContent = '当前测试版';
      header.append(badge);
    }
    const time = document.createElement('time');
    time.dateTime = time.textContent = date;
    header.append(time);
    const items = document.createElement('ul');
    for (const note of notes) {
      const item = document.createElement('li');
      item.textContent = note;
      items.append(item);
    }
    article.append(header, items);
    return article;
  });
  list.replaceChildren(...articles);
  if (articles.length) status.hidden = true;
  else status.textContent = '暂无版本记录。';
} catch {
  status.textContent = '无法读取版本记录，请刷新重试。';
}
