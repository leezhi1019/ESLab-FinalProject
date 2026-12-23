// Render a parsed deck JSON (from parse_beamer.py + script_notes.py) as an editable .pptx
// usage: node render_pptx.js deck.json out.pptx "deck title"   (npm install pptxgenjs jszip)
const fs = require('fs');
const pptxgen = require('pptxgenjs');
// optional: write the colour theme into the .pptx (needs an apply_theme.js helper; skipped when absent)
let applyTheme = async () => {};
try { if (process.env.PPTX_THEME_JS) applyTheme = require(process.env.PPTX_THEME_JS).applyTheme; } catch (e) { /* keep default */ }

const [, , inJson, outFile, deckTitle] = process.argv;
const deck = JSON.parse(fs.readFileSync(inJson, 'utf8'));

const FONT = 'Times New Roman';   // Latin; East Asian text uses CJK_FONT (set in the XML below)
const CJK_FONT = '標楷體';
const MONO = 'Courier New';
const INK = '232328', RED = 'C82D23', BLUE = '286EBE', QUIET = '6E6E76', GOOD = '2F8F4F';
const THEME = {
  name: 'AirTaiko', headFontFace: FONT, bodyFontFace: FONT,
  colors: { dk1: INK, lt1: 'FFFFFF', dk2: '3A3A40', lt2: 'F4F4F5', accent1: RED, accent2: BLUE,
    accent3: GOOD, accent4: 'D9A400', accent5: '8A5CC2', accent6: QUIET, hlink: BLUE, folHlink: '7A4FA0' },
};

const W = 10, H = 5.625;
const BODY = { x: 0.45, y: 0.98, w: 9.1, h: 4.15 };

// ---------------------------------------------------------------- measuring
function charW(ch) {
  const c = ch.codePointAt(0);
  if (c >= 0x2E80 || (c >= 0xFF00 && c <= 0xFFEF) || (c >= 0x3000 && c <= 0x303F)) return 1.0;
  if ('mwMW@%'.includes(ch)) return 0.82;
  if ('ilj.,:;|!\'`()[] '.includes(ch)) return 0.3;
  if (/[A-Z0-9]/.test(ch)) return 0.66;
  return 0.56;
}
function textLen(s, mono) { let n = 0; for (const ch of s) n += mono ? 0.6 : charW(ch); return n; }
function runsLines(runs) { // split runs into visual lines on br
  const lines = [[]];
  for (const r of runs) { if (r.br) lines.push([]); else lines[lines.length - 1].push(r); }
  return lines;
}
function linesNeeded(runs, widthIn, pt, k = 0.93) {
  let total = 0;
  for (const ln of runsLines(runs)) {
    let em = 0; for (const r of ln) em += textLen(r.text, r.mono);
    const capacity = Math.max(0.5, widthIn - 0.12) * 72 / pt * k; // ems per line (a little pessimistic)
    total += Math.max(1, Math.ceil(em / capacity - 0.02));
  }
  return total;
}
const LH = 1.2; // line height factor

// ---------------------------------------------------------------- run conversion
function toRuns(runs, base) {
  const out = [];
  for (const r of runs) {
    if (r.br) { if (out.length) out[out.length - 1].options.breakLine = true; continue; }
    const o = Object.assign({}, base);
    if (r.bold) o.bold = true;
    if (r.italic) o.italic = true;
    if (r.color) o.color = r.color;
    if (r.mono) o.fontFace = MONO;
    out.push({ text: r.text, options: o });
  }
  return out;
}

// ---------------------------------------------------------------- block heights
function sizes(s) {
  return { body: s, sub: s + 1, item1: s - 1, table: Math.max(s - 1, 8), code: Math.max(Math.min(s - 2, 12), 7), q: s };
}
function blockHeight(b, w, s, imgScale) {
  const z = sizes(s);
  switch (b.type) {
    case 'para': case 'box': case 'q':
      return linesNeeded(b.runs, w - (b.type === 'box' ? 0.2 : 0), z.body) * z.body * LH / 72 + 0.06;
    case 'sub':
      return linesNeeded(b.runs, w, z.sub) * z.sub * LH / 72 + 0.03;
    case 'list': {
      let h = 0;
      for (const it of b.items) {
        if (it.type !== 'item') { h += blockHeight(it, w, s, imgScale); continue; }
        const pt = it.level ? z.item1 : z.body;
        const ind = 0.28 * (it.level + 1);
        h += linesNeeded(it.runs, w - ind, pt) * pt * LH / 72 + 0.045;
      }
      return h + 0.04;
    }
    case 'table':
      return tableRowH(b, w, z.table).reduce((a, v) => a + v, 0) + 0.08;
    case 'code': {
      const n = b.code.split('\n').length;
      return n * codePt(b, w, z) * 1.18 / 72 + 0.16 + 0.06;
    }
    case 'image': {
      const [iw, ih] = imgSize(b, w, imgScale);
      return ih + 0.08;
    }
    case 'columns': {
      let m = 0;
      const ws = colWidths(b, w);
      b.cols.forEach((c, i) => { m = Math.max(m, stackHeight(c.blocks, ws[i], s, imgScale)); });
      return m;
    }
  }
  return 0;
}
function codePt(b, w, z) {
  const longest = Math.max(...b.code.split('\n').map(l => l.length));
  const fit = (w - 0.2) * 72 / (longest * 0.6 + 1);
  return Math.max(6, Math.min(z.code, Math.floor(fit * 2) / 2));
}
const TEXTY = ['para', 'sub', 'list', 'q'];
const GROUP_PAD = 0.08;
function stackHeight(blocks, w, s, imgScale) {
  let h = 0;
  blocks.forEach((b, i) => {
    h += blockHeight(b, w, s, imgScale);
    if (TEXTY.includes(b.type) && i + 1 < blocks.length && !TEXTY.includes(blocks[i + 1].type)) h += GROUP_PAD;
  });
  return h;
}
function colWidths(b, w) {
  const gap = 0.3;
  const tot = b.cols.reduce((a, c) => a + c.width, 0);
  return b.cols.map(c => (w - gap * (b.cols.length - 1)) * c.width / tot);
}
function imgSize(b, w, imgScale) {
  let iw;
  if (b.width != null) iw = b.width * w;
  else if (b.natural_in) iw = Math.min(b.natural_in[0], w);
  else iw = w;
  iw *= imgScale;
  const ih = iw * b.px[1] / b.px[0];
  return [iw, ih];
}
function tableRowH(b, w, pt) {
  const cw = tableColW(b, w, pt);
  return b.rows.map(row => {
    let m = 1;
    row.forEach((c, i) => { m = Math.max(m, linesNeeded(c, (cw[i] || 1) - 0.22, pt, 0.84)); });
    return m * pt * 1.25 / 72 + 0.09;
  });
}
function tableColW(b, w, pt) {
  const n = Math.max(...b.rows.map(r => r.length));
  const spec = b.spec && b.spec.length === n ? b.spec : Array(n).fill('X');
  const nat = Array(n).fill(0);
  for (const row of b.rows) row.forEach((c, i) => {
    let em = 0; for (const r of c) if (!r.br) em += textLen(r.text, r.mono);
    nat[i] = Math.max(nat[i], em * pt / 72 * 1.1 + 0.22);
  });
  const ws = Array(n).fill(0);
  let fixed = 0, flex = [];
  spec.forEach((t, i) => {
    if (/^[\d.]+$/.test(t)) { ws[i] = parseFloat(t) / 2.54 * 1.5875; fixed += ws[i]; }
    else if (t === 'X' || t === 'Y') flex.push(i);
    else { ws[i] = Math.min(nat[i], w * 0.34); fixed += ws[i]; }
  });
  if (flex.length) {
    const rest = Math.max(w - fixed, 0.8 * flex.length);
    // share by natural length (sqrt) so long columns get more room
    const wt = flex.map(i => Math.sqrt(nat[i] + 0.5));
    const sw = wt.reduce((a, b) => a + b, 0);
    flex.forEach((i, k) => { ws[i] = rest * wt[k] / sw; });
  } else {
    const sc = w / fixed; ws.forEach((v, i) => { ws[i] = v * Math.min(sc, 1.6); });
  }
  const tot = ws.reduce((a, b) => a + b, 0);
  return ws.map(v => v * w / tot);
}

// ---------------------------------------------------------------- drawing
let objId = 0;
function drawStack(slide, blocks, x, y, w, s, imgScale) {
  const z = sizes(s);
  // group consecutive text blocks into one text box
  let group = [], gh = 0, gy = y;
  const flush = () => {
    if (!group.length) return;
    const paras = [];
    for (const b of group) {
      if (b.type === 'para') {
        const rr = toRuns(b.runs, { fontSize: z.body, color: INK, fontFace: FONT });
        if (rr.length) {
          rr[0].options.align = b.align || 'left';
          rr[0].options.paraSpaceAfter = 4;
          rr[rr.length - 1].options.breakLine = true;
          paras.push(...rr);
        }
      } else if (b.type === 'sub') {
        const rr = toRuns(b.runs, { fontSize: z.sub, color: RED, bold: true, fontFace: FONT });
        rr[0].options.paraSpaceBefore = paras.length ? 4 : 0;
        rr[0].options.paraSpaceAfter = 2;
        rr[rr.length - 1].options.breakLine = true;
        paras.push(...rr);
      } else if (b.type === 'q') {
        const rr = [{ text: 'Q：', options: { fontSize: z.q, color: RED, bold: true, fontFace: FONT } },
          ...toRuns(b.runs, { fontSize: z.q, color: INK, bold: true, fontFace: FONT })];
        rr[0].options.paraSpaceBefore = paras.length ? 5 : 0;
        rr[rr.length - 1].options.breakLine = true;
        paras.push(...rr);
      } else if (b.type === 'list') {
        for (const it of b.items) {
          if (it.type !== 'item') continue;
          const pt = it.level ? z.item1 : z.body;
          const rr = toRuns(it.runs, { fontSize: pt, color: INK, fontFace: FONT });
          if (!rr.length) rr.push({ text: ' ', options: { fontSize: pt, fontFace: FONT } });
          rr[0].options.bullet = it.kind === 'number'
            ? { type: 'number', numberStartAt: it.num, indent: 16 }
            : { code: it.level ? '2013' : '25CF', indent: 14 };
          rr[0].options.indentLevel = it.level;
          rr[0].options.paraSpaceAfter = 3;
          rr[rr.length - 1].options.breakLine = true;
          paras.push(...rr);
        }
      }
    }
    if (paras.length) {
      delete paras[paras.length - 1].options.breakLine;
      slide.addText(paras, { x, y: gy, w, h: Math.max(gh, 0.3), margin: [2, 4, 2, 4], valign: 'top',
        isTextBox: true, fontFace: FONT, objectName: 'text' + (++objId) });
    }
    group = []; gh = 0;
  };
  let cy = y;
  for (const b of blocks) {
    const h = blockHeight(b, w, s, imgScale);
    if (['para', 'sub', 'list', 'q'].includes(b.type)) {
      if (!group.length) gy = cy;
      group.push(b); gh += h; cy += h; continue;
    }
    if (group.length) { flush(); cy += GROUP_PAD; }
    if (b.type === 'box') {
      slide.addText(toRuns(b.runs, { fontSize: z.body, color: INK, fontFace: FONT }),
        { x: x + 0.1, y: cy, w: w - 0.2, h: h - 0.02, fill: { color: 'F9E3E1' }, align: 'center', valign: 'middle',
          margin: 3, isTextBox: true, objectName: 'box' + (++objId) });
    } else if (b.type === 'table') {
      const cw = tableColW(b, w, z.table);
      const rows = b.rows.map((row, ri) => row.map(c => ({
        text: (c.length ? toRuns(c, { fontSize: z.table, color: INK, fontFace: FONT, bold: ri === 0 && b.header ? true : undefined })
          : [{ text: ' ', options: { fontSize: z.table, fontFace: FONT } }]),
        options: {
          fill: { color: ri === 0 && b.header ? 'F1F1F2' : 'FFFFFF' },
          border: [{ type: ri === 0 ? 'solid' : 'none', pt: 1, color: INK }, { type: 'none' },
            { type: 'solid', pt: ri === 0 || ri === b.rows.length - 1 ? 1 : 0.5, color: ri === 0 || ri === b.rows.length - 1 ? INK : 'D5D5D8' },
            { type: 'none' }],
          valign: 'top', margin: [2, 4, 2, 4],
        },
      })));
      slide.addTable(rows, { x, y: cy, w, colW: cw, rowH: tableRowH(b, w, z.table), fontFace: FONT, fontSize: z.table, autoPage: false,
        objectName: 'table' + (++objId) });
    } else if (b.type === 'code') {
      const lines = b.code.split('\n');
      const rr = [];
      lines.forEach((ln, i) => {
        const m = ln.match(/(\/\*.*$|\s#\s.*$|^#.*$)/);
        const parts = m ? [[ln.slice(0, m.index), INK], [ln.slice(m.index), GOOD]] : [[ln, INK]];
        parts.forEach(([t, col], k) => {
          const o = { fontFace: MONO, fontSize: codePt(b, w, z), color: col };
          if (k === parts.length - 1 && i < lines.length - 1) o.breakLine = true;
          rr.push({ text: t.length ? t : ' ', options: o });
        });
      });
      slide.addText(rr, { x, y: cy, w, h: h - 0.06, fill: { color: 'F6F6F7' }, line: { color: 'D5D5D8', width: 0.75 },
        margin: [4, 6, 4, 6], valign: 'top', lineSpacingMultiple: 1.0, isTextBox: true, objectName: 'code' + (++objId) });
    } else if (b.type === 'image') {
      const [iw, ih] = imgSize(b, w, imgScale);
      slide.addImage({ path: b.path, x: x + (w - iw) / 2, y: cy, w: iw, h: ih,
        altText: b.tikz ? '示意圖' : b.file, objectName: 'image' + (++objId) });
    } else if (b.type === 'columns') {
      const ws = colWidths(b, w);
      let cx = x;
      b.cols.forEach((c, i) => { drawStack(slide, c.blocks, cx, cy, ws[i], s, imgScale); cx += ws[i] + 0.3; });
    }
    cy += h;
  }
  flush();
}

// ---------------------------------------------------------------- deck
(async () => {
  const pres = new pptxgen();
  pres.layout = 'LAYOUT_16x9';
  pres.theme = { headFontFace: FONT, bodyFontFace: FONT };
  pres.title = deckTitle;
  pres.author = '李健誌、黃琮堡、莊景皓';
  const C = pres.SchemeColor;
  pres.defineSlideMaster({
    title: 'CONTENT', background: { color: 'FFFFFF' },
    objects: [
      { placeholder: { options: { name: 'title', type: 'title', x: 0.45, y: 0.22, w: 9.1, h: 0.62, fontFace: FONT,
        fontSize: 24, bold: true, color: INK, valign: 'middle', margin: [0, 4, 0, 4] }, text: '' } },
      { text: { text: 'AirTaiko', options: { x: 7.6, y: 5.3, w: 1.4, h: 0.25, fontSize: 9, color: QUIET, align: 'right', fontFace: FONT } } },
    ],
    slideNumber: { x: 9.0, y: 5.3, w: 0.55, h: 0.25, fontSize: 9, color: QUIET, fontFace: FONT, align: 'right' },
  });
  pres.defineSlideMaster({ title: 'COVER', background: { color: 'FFFFFF' }, objects: [] });

  const total = deck.slides.length;
  let fitLog = [];
  deck.slides.forEach((sd, idx) => {
    if (sd.kind === 'cover') {
      const slide = pres.addSlide({ masterName: 'COVER' });
      const paras = sd.blocks.filter(b => b.type === 'para');
      let y = 1.35;
      paras.forEach((p, i) => {
        const big = i === 0;
        const pt = big ? (plainLen(p) <= 10 ? 48 : 34) : (i === 1 && paras.length > 3 ? 20 : 15);
        const h = pt * 1.35 / 72 + (big ? 0.25 : 0.08);
        slide.addText(toRuns(p.runs, { fontSize: pt, bold: big ? true : undefined, color: big ? INK : (p.runs[0].color || INK), fontFace: FONT }),
          { x: 0.8, y, w: 8.4, h, margin: 0, valign: 'top', isTextBox: true, objectName: 'cover' + i });
        y += h + (big ? 0.1 : 0.05);
      });
      if (sd.notes) slide.addNotes(sd.notes);
      return;
    }
    const slide = pres.addSlide({ masterName: 'CONTENT' });
    slide.addText(sd.title, { placeholder: 'title' });
    // choose font size
    let s = null, scale = 1;
    for (const cand of [16, 15, 14, 13, 12, 11, 10, 9]) {
      if (stackHeight(sd.blocks, BODY.w, cand, 1) <= BODY.h) { s = cand; break; }
    }
    if (s === null) {
      s = 9;
      for (scale = 0.95; scale > 0.3; scale -= 0.05)
        if (stackHeight(sd.blocks, BODY.w, s, scale) <= BODY.h) break;
    }
    fitLog.push(`${idx + 1}:${s}${scale < 1 ? '/img' + scale.toFixed(2) : ''}`);
    drawStack(slide, sd.blocks, BODY.x, BODY.y, BODY.w, s, scale);
    if (sd.notes) slide.addNotes(sd.notes);
  });
  console.log('font sizes:', fitLog.join(' '));
  await pres.writeFile({ fileName: outFile });
  await fixParagraphProps(outFile);
  await applyTheme(outFile, THEME);
})();

function plainLen(p) { return p.runs.reduce((a, r) => a + (r.text || '').length, 0); }

// pptxgenjs writes an <a:pPr> before every run; only the first one in a paragraph is valid
async function fixParagraphProps(file) {
  const JSZip = require(require.resolve('jszip', { paths: [require.resolve('pptxgenjs'), '/opt/node-tools/node_modules', '/opt/npm-tools/node_modules'] }));
  const zip = await JSZip.loadAsync(fs.readFileSync(file));
  for (const name of Object.keys(zip.files)) {
    if (!/^ppt\/slides\/slide\d+\.xml$/.test(name)) continue;
    let xml = await zip.file(name).async('string');
    xml = xml.replace(/<a:ea typeface="[^"]*"/g, '<a:ea typeface="' + CJK_FONT + '"');
    xml = xml.replace(/<a:p>([\s\S]*?)<\/a:p>/g, (m, inner) => {
      let first = true;
      inner = inner.replace(/<a:pPr\b[^>]*?(\/>|>[\s\S]*?<\/a:pPr>)/g, (pp, _x, off) => {
        if (first && off === 0) { first = false; return pp; }
        first = false;
        return '';
      });
      return '<a:p>' + inner + '</a:p>';
    });
    zip.file(name, xml);
  }
  fs.writeFileSync(file, await zip.generateAsync({ type: 'nodebuffer', compression: 'DEFLATE' }));
}
