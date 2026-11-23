// Keep both texts reconstructible, including original whitespace and line endings.
export function textDiff(before, after) {
  const out = [];
  let remainingCells = 750000;
  let approximate = false;
  function append(type, text) {
    if (!text) return;
    if (out.at(-1)?.type === type) out.at(-1).text += text;
    else out.push({type, text});
  }
  function compare(a, b, byLine) {
    let start = 0, endA = a.length, endB = b.length;
    while (start < endA && start < endB && a[start] === b[start]) start++;
    while (endA > start && endB > start && a[endA-1] === b[endB-1]) { endA--; endB--; }
    append('same', a.slice(0, start).join(''));
    const rows = endA-start, cols = endB-start, stride = cols+1;
    const cells = (rows+1)*stride;
    const writeChange = (oldTokens, newTokens) => {
      const oldText = oldTokens.join(''), newText = newTokens.join('');
      if (byLine && oldText && newText) compare(Array.from(oldText), Array.from(newText), false);
      else { append('remove', oldText); append('add', newText); }
    };
    if (!rows || !cols || cells > remainingCells) {
      if (rows && cols && !byLine) approximate = true;
      writeChange(a.slice(start, endA), b.slice(start, endB));
    } else {
      remainingCells -= cells;
      const lengths = new Uint32Array(cells);
      for (let i = rows-1; i >= 0; i--) {
        for (let j = cols-1; j >= 0; j--) {
          const at = i*stride+j;
          lengths[at] = a[start+i] === b[start+j] ? 1+lengths[at+stride+1] : Math.max(lengths[at+stride], lengths[at+1]);
        }
      }
      let i = 0, j = 0, oldStart = 0, newStart = 0;
      while (i < rows && j < cols) {
        if (a[start+i] === b[start+j]) {
          writeChange(a.slice(start+oldStart, start+i), b.slice(start+newStart, start+j));
          append('same', a[start+i]);
          oldStart = ++i; newStart = ++j;
        } else if (lengths[(i+1)*stride+j] >= lengths[i*stride+j+1]) i++;
        else j++;
      }
      writeChange(a.slice(start+oldStart, endA), b.slice(start+newStart, endB));
    }
    append('same', a.slice(endA).join(''));
  }
  const lines = text => text.match(/[^\r\n]*(?:\r\n|\r|\n)|[^\r\n]+$/g) || [];
  compare(lines(before), lines(after), true);
  return {parts: out, approximate};
}
