import type { ReadoutBlock, ReadoutDocument } from './document';

/** Meal descriptions, drug names and lab text are typed by people, so every string is escaped. */
export function escapeHtml(value: string): string {
  return value
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

const CSS = `
@page{margin:14mm}
body{font-family:-apple-system,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;font-size:12px;line-height:1.4;color:#000;background:#fff;margin:0}
h1{font-size:20px;margin:0 0 4px}
h2{font-size:15px;border-bottom:2px solid #ddd;padding-bottom:3px;margin:16px 0 6px;break-after:avoid;page-break-after:avoid}
h3{font-size:13px;margin:10px 0 4px;break-after:avoid;page-break-after:avoid}
p{margin:4px 0 8px}.muted{color:#555}
table{border-collapse:collapse;width:100%;margin:6px 0 10px}
thead{display:table-header-group}
tr{break-inside:avoid;page-break-inside:avoid}
th,td{border:1px solid #bbb;padding:3px 5px;font-size:11px;text-align:left;vertical-align:top}
.n{text-align:right}
ul{margin:4px 0;padding-left:18px}
`;

function blockHtml(b: ReadoutBlock): string {
  switch (b.kind) {
    case 'heading':
      return `<h3>${escapeHtml(b.text)}</h3>`;
    case 'text':
      return `<p${b.muted ? ' class="muted"' : ''}>${escapeHtml(b.text)}</p>`;
    case 'list':
      return `<ul>${b.items.map((i) => `<li>${escapeHtml(i)}</li>`).join('')}</ul>`;
    case 'table': {
      const cls = (i: number) => (b.columns[i]?.numeric ? ' class="n"' : '');
      const head = b.columns.map((c, i) => `<th${cls(i)}>${escapeHtml(c.label)}</th>`).join('');
      const rows = b.rows
        .map((r) => `<tr>${r.map((v, i) => `<td${cls(i)}>${escapeHtml(v)}</td>`).join('')}</tr>`)
        .join('');
      return `<table><thead><tr>${head}</tr></thead><tbody>${rows}</tbody></table>`;
    }
  }
}

/** The whole readout as one self-contained page, always black on white, for printing and PDF. */
export function readoutHtml(doc: ReadoutDocument): string {
  const sections = doc.sections
    .map((s) => `<h2>${escapeHtml(s.title)}</h2>${s.blocks.map(blockHtml).join('')}`)
    .join('');
  return (
    '<!doctype html><html lang="en"><head><meta charset="utf-8">' +
    '<meta name="viewport" content="width=device-width, initial-scale=1">' +
    `<title>${escapeHtml(doc.title)}</title><style>${CSS}</style></head><body>` +
    `<h1>${escapeHtml(doc.title)}</h1><p>${escapeHtml(doc.lede)}</p>${sections}</body></html>`
  );
}
