const list = document.querySelector('#release-list');
try {
  const response = await fetch('/releases.json');
  if (!response.ok) throw new Error();
  const releases = await response.json();
  const articles = releases.map(({version, date, notes}, index) => {
    const article = document.createElement('article');
    article.className = 'panel';
    const heading = document.createElement('h2');
    heading.textContent = index === 0 ? `v${version}（当前版本）` : `v${version}`;
    const time = document.createElement('time');
    time.dateTime = time.textContent = date;
    const items = document.createElement('ul');
    for (const note of notes) {
      const item = document.createElement('li');
      item.textContent = note;
      items.append(item);
    }
    article.append(heading, time, items);
    return article;
  });
  list.replaceChildren(...articles);
} catch {
  list.textContent = '无法读取版本记录，请刷新重试。';
}
