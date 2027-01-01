"use strict";
// Postings are untrusted, so everything is built as DOM nodes with text content, never as HTML strings.

const $ = (id) => document.getElementById(id);
let state = null;
// When this browser kept the state on screen, while that's the copy from last time rather than the server's latest.
let keptAt = null;
let openJobId = null;
// The address before a job's panel took it over, as #job-56, which closing the panel puts back.
let hashBeforeJob = "";
// The address the page is at, as it last followed or wrote it. One that says something else is a move still to be followed.
let addressAt = "";
// What that step of the browser's history is marked with, if a job was opened over a company's page (companies.js).
let addressStep = null;
let refreshWatch = null;
// The longest text each box takes, as server.py refuses longer: a note with an update, your notes and the next step.
const LIMITS = { note: 2000, notes: 5000, nextStep: 300, bonus: 120, equity: 160 };
// The demo starts no runs, so every button that would start one is disabled up front and says why, rather than
// being pressed and then refused.
const DEMO_NO_RUNS = "Not in the demo, which starts no runs.";
const inDemo = () => Boolean(state && state.demo);
const demoTitle = () => (inDemo() ? DEMO_NO_RUNS : null);

function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "class") el.className = value;
    else if (key === "onclick") el.addEventListener("click", value);
    // Through the CSSOM, which the page's CSP allows; a style attribute would need 'unsafe-inline'.
    else if (key === "style") el.style.cssText = value;
    else el.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children.flat(Infinity)) {
    if (child === null || child === undefined || child === false) continue;
    el.append(child.nodeType ? child : document.createTextNode(String(child)));
  }
  return el;
}

const fill = (el, ...children) => { el.replaceChildren(...children.flat().filter(Boolean)); return el; };

const safeHref = (url) => (/^https?:\/\//i.test(url || "") ? url : null);

// A bare date means that calendar day. new Date() would read it as midnight UTC, which is the day before anywhere west of Greenwich.
const toDate = (iso) => new Date(/^\d{4}-\d{2}-\d{2}$/.test(iso) ? `${iso}T00:00:00` : iso);

function ago(iso) {
  if (!iso) return "";
  const hours = (Date.now() - toDate(iso).getTime()) / 3.6e6;
  if (hours < 1 / 60) return "just now";
  if (hours < 1) return `${Math.floor(hours * 60)}m ago`;
  if (hours < 24) return `${Math.floor(hours)}h ago`;
  const days = Math.floor(hours / 24);
  return days === 1 ? "yesterday" : `${days}d ago`;
}

// The same in whole words, for a sentence that's read out.
function agoWords(iso) {
  const [, count, unit] = /^(\d+)([mhd]) ago$/.exec(ago(iso)) || [];
  return unit ? `${plural(Number(count), { m: "minute", h: "hour", d: "day" }[unit])} ago` : ago(iso);
}

const shortDate = (iso) => (iso ? toDate(iso).toLocaleDateString(undefined, { month: "short", day: "numeric", year: toDate(iso).getFullYear() === new Date().getFullYear() ? undefined : "numeric" }) : "");

// The day you applied, as it was where you sent it (store.day_applied): the stamp is in UTC, and falls on another day read
// in another time zone. One from before the day was kept goes by its stamp. Jobs are still put in order by the stamp.
const appliedDay = (job) => job.applied_day || job.applied_at;
// The day of anything else stamped on a job, such as a line in its timeline: the one kept for the application or the closing
// (store.DAY_OF) where it was made with either, and otherwise its own. A board check closes a job without keeping the day, so
// one further off than time zones are was an earlier closing's. The spreadsheet's is companies.day_came().
function jobDay(job, stamp) {
  const madeWith = (at) => stamp && at && Math.abs(toDate(stamp) - toDate(at)) <= 5000;
  if (madeWith(job.applied_at)) return appliedDay(job);
  const kept = madeWith(job.closed_out_at) && job.closed_out_day;
  return kept && Math.abs(Date.parse(kept) - Date.parse(job.closed_out_at.slice(0, 10))) <= 86400000 ? kept : stamp;
}

function daysAgo(days) {
  if (days === null || days === undefined) return "";
  if (days <= 0) return "today";
  if (days === 1) return "yesterday";
  return days < 60 ? `${days}d ago` : `${Math.round(days / 30)}mo ago`;
}

const pill = (tone, label, why) => h("span", { class: `pill ${tone}`, title: why }, label);

// A ready draft with warnings, marked wherever drafts to send are listed, so it doesn't look like any other (#582). It
// passed, and can be sent: the mark says only that its panel has something to read first. Read aloud whole, as
// "Worth a look: 2 warnings from the assay".
const WORTH_A_LOOK_MEANS = "The assay passed this draft, with warnings to read under Worth a look in its panel before you send it.";
// Who has something worth a look, of the drafts to send: "It has", "Both have", "All 3 have" or "2 of them have", as To
// do's Send group says it (pagestate._warned_words).
const warnedWords = (warned, of) => (of === 1 ? "It has" : warned === of ? (of === 2 ? "Both have" : `All ${of} have`)
  : `${warned} of them ${warned === 1 ? "has" : "have"}`);
const worthLookPill = (count) => (count ? h("span", { class: "pill warn worth-a-look", title: WORTH_A_LOOK_MEANS },
  `Worth a look: ${count}`, h("span", { class: "visually-hidden" }, count === 1 ? " warning from the assay" : " warnings from the assay")) : null);

// Each status's icon from the fire assay, as the funnel names them. Every one is drawn at 24 and 48 px by art/icons/build.py.
const STAGE_ICONS = {
  new: "pan", shortlisted: "anvil", needs_fix: "anvil", ready: "streak", applied: "furnace", responded: "crucible",
  interviewing: "balance", offer: "cupel", accepted: "cupel", rejected: "tarnished", ghosted: "tarnished", withdrawn: "tarnished", passed: "tarnished", closed: "tarnished",
};
// Decoration only: the words beside it always say the same, so it has no alt text.
const stageIcon = (name, size = 24, extra = "") => (name
  ? h("img", { class: `stage-icon${extra ? ` ${extra}` : ""}`, src: `/static/icons/${name}-${size}.png`, alt: "", width: size, height: size }) : null);
// A view with nothing in it: the icon of what would be here, and a line saying why it's empty.
const emptyState = (icon, text, tag = "div", attrs = {}) => h(tag, { ...attrs, class: "empty-state" }, stageIcon(icon, 48), h("span", {}, text));
const capitalized = (text) => text.charAt(0).toUpperCase() + text.slice(1);

// Text as a search compares it: lower case, without accents, so "creme" finds Crème and "angstrom" finds Ångström. NFKD
// splits a letter from its accent and a ligature into its letters. A few letters that don't split are spelled out.
const SPELLED_OUT = { ß: "ss", æ: "ae", œ: "oe", ø: "o", ł: "l", đ: "d", ð: "d", þ: "th", ı: "i" };
const searchText = (text) => String(text || "").normalize("NFKD").replace(/\p{M}+/gu, "").toLowerCase()
  .replace(/[ßæœøłđðþı]/g, (ch) => SPELLED_OUT[ch]);

// Long text cut to fit a card or a table cell, at the end of a word. The job panel always shows all of it.
function clip(text, limit) {
  if (!text || text.length <= limit) return text || "";
  return `${text.slice(0, limit).replace(/\s+\S*$/, "").replace(/[,;:]$/, "")}…`;
}

// Text with `backticked` words, such as a command to run, shown with those words as code. The rest stays plain text.
function withCode(text) {
  return String(text || "").split(/(`[^`\n]+`)/).filter(Boolean)
    .flatMap((part) => (/^`[^`]+`$/.test(part) ? [h("code", {}, part.slice(1, -1))] : withDocs(part)));
}

// A heading's address as GitHub writes it, so a link the guide makes to one of its own headings finds it here too:
// "Adding companies" is adding-companies.
const headingSlug = (text) => String(text).replace(/\[([^\]]*)\]\([^)]*\)/g, "$1").replace(/[*_`]/g, "").trim().toLowerCase()
  .replace(/[^\p{L}\p{N}\s-]/gu, "").replace(/\s/g, "-");

// Each page of the guide the dashboard names, "docs/mail.md" or 'See "Adding companies" in docs/prospects.md', is a
// link to that page of Help, and to the heading when one is named.
const DOC_REF = /(?:(?:"([^"\n]{1,80})"|“([^”\n]{1,80})”) in )?docs\/([a-z0-9-]+)\.md/g;
// A page the dashboard names by its title rather than its file, as its link reads (round 3's QA, bug 14).
const DOC_TITLES = { privacy: "What leaves this computer" };

function withDocs(text) {
  const nodes = [];
  let at = 0;
  for (const m of String(text).matchAll(DOC_REF)) {
    if (m.index > at) nodes.push(text.slice(at, m.index));
    const heading = m[1] || m[2];
    nodes.push(h("a", { href: `#help/${m[3]}${heading ? `/${headingSlug(heading)}` : ""}` }, !heading && DOC_TITLES[m[3]] || m[0]));
    at = m.index + m[0].length;
  }
  if (at < text.length) nodes.push(text.slice(at));
  return nodes;
}

// Markdown as Claude writes it in notes.md: headings, lists, tables, quotes and paragraphs, with bold, italic, code and
// links inside them. It's built from elements and text, never parsed as HTML, so nothing in the file can add markup or
// script, and a link goes only to an http or https address.
const MD_INLINE = /(`[^`\n]+`)|!\[([^\]\n]*)\]\([^)\s]+\)|\*\*(.+?)\*\*|__(.+?)__|(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])|(?<![\w_])_(?!\s)(.+?)(?<!\s)_(?![\w_])|\[([^\]\n]+)\]\(([^)\s]+)\)|(https?:\/\/[^\s<>()]*[^\s<>().,;:!?'"*_])/g;

// `opts.link` turns a link that isn't to a website into an address on this page, or null to leave it as text, as Help
// does for one page of the guide linking another. A picture is shown as its description, in brackets.
function mdInline(text, opts = {}) {
  const nodes = [];
  let at = 0;
  for (const m of String(text).matchAll(MD_INLINE)) {
    if (m.index > at) nodes.push(text.slice(at, m.index));
    const [whole, code, picture, bold, bold2, em, em2, label, href, bare] = m;
    const local = label && !safeHref(href) && opts.link ? opts.link(href) : null;
    if (code) nodes.push(h("code", {}, code.slice(1, -1)));
    else if (picture !== undefined) nodes.push(picture ? h("span", { class: "muted" }, `[${picture}]`) : "");
    else if (bold || bold2) nodes.push(h("strong", {}, mdInline(bold || bold2, opts)));
    else if (em || em2) nodes.push(h("em", {}, mdInline(em || em2, opts)));
    else if (local) nodes.push(h("a", safeHref(local) ? { href: local, target: "_blank", rel: "noopener noreferrer" } : { href: local }, mdInline(label, opts)));
    else if (label) nodes.push(safeHref(href) ? h("a", { href, target: "_blank", rel: "noopener noreferrer" }, mdInline(label, opts)) : whole);
    else if (bare) nodes.push(h("a", { href: bare, target: "_blank", rel: "noopener noreferrer" }, bare));
    at = m.index + whole.length;
  }
  if (at < text.length) nodes.push(text.slice(at));
  return nodes;
}

const mdCells = (line) => line.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((cell) => cell.trim());
const MD_LIST = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/;
const MD_TABLE_RULE = /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/;

// `opts.below` is how many levels the file's headings start under, 3 by default, as the job panel has an h3 over the
// notes, `opts.link` is as mdInline's, and `opts.inline` draws the text inside a line instead of mdInline. Each heading
// carries its address in data-heading.
// A resume's heading as it reads: a field with nothing in it, as a role with no place has, goes with its separator.
const plainHeading = (text) => text.replace(/\|\s+(?=\|)/g, "").replace(/\s*\|\s*$/, "");

function markdown(text, opts = {}) {
  const below = opts.below ?? 3;
  const inline = opts.inline || ((part) => mdInline(part, opts));
  const lines = String(text || "").replace(/\r\n?/g, "\n").split("\n");
  const blocks = [];
  let i = 0;
  const startsBlock = (n) => !lines[n].trim() || /^(#{1,6}\s|>|```)/.test(lines[n]) || MD_LIST.test(lines[n])
    || /^\s*([-*_])(\s*\1){2,}\s*$/.test(lines[n]) || (lines[n].includes("|") && MD_TABLE_RULE.test(lines[n + 1] || ""));
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) { i += 1; continue; }
    const heading = line.match(/^(#{1,6})\s+(.*?)\s*#*\s*$/);
    if (heading) {
      blocks.push(h(`h${Math.min(6, heading[1].length + below)}`, { "data-heading": headingSlug(heading[2]) }, inline(plainHeading(heading[2]))));
      i += 1;
    } else if (/^```/.test(line)) {
      const code = [];
      for (i += 1; i < lines.length && !/^```/.test(lines[i]); i += 1) code.push(lines[i]);
      blocks.push(h("pre", {}, h("code", {}, code.join("\n"))));
      i += 1;
    } else if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(line)) {
      blocks.push(h("hr"));
      i += 1;
    } else if (line.includes("|") && MD_TABLE_RULE.test(lines[i + 1] || "")) {
      const head = mdCells(line);
      const rows = [];
      for (i += 2; i < lines.length && lines[i].includes("|") && lines[i].trim(); i += 1) rows.push(mdCells(lines[i]));
      blocks.push(h("div", { class: "md-table" }, h("table", {},
        h("thead", {}, h("tr", {}, head.map((cell) => h("th", {}, inline(cell))))),
        h("tbody", {}, rows.map((row) => h("tr", {}, head.map((_, n) => h("td", {}, inline(row[n] || "")))))))));
    } else if (/^>/.test(line)) {
      const quote = [];
      for (; i < lines.length && /^>/.test(lines[i]); i += 1) quote.push(lines[i].replace(/^>\s?/, ""));
      blocks.push(h("blockquote", {}, markdown(quote.join("\n"), opts)));
    } else if (MD_LIST.test(line)) {
      const ordered = /^\s*\d/.test(line);
      const items = [];
      for (; i < lines.length; i += 1) {
        const item = lines[i].match(MD_LIST);
        if (item) items.push(item[3]);
        // A line indented under an item carries on that item.
        else if (lines[i].trim() && /^\s+/.test(lines[i]) && items.length) items[items.length - 1] += ` ${lines[i].trim()}`;
        else break;
      }
      blocks.push(h(ordered ? "ol" : "ul", {}, items.map((item) => h("li", {}, inline(item)))));
    } else {
      const para = [line.trim()];
      for (i += 1; i < lines.length && !startsBlock(i); i += 1) para.push(lines[i].trim());
      blocks.push(h("p", {}, inline(para.join(" "))));
    }
  }
  return blocks;
}

// A resume or a letter as the document reads, from the few marks tools/build_resume.py knows: a name, headline, contact
// line, headings, group labels, bullets and **bold**. Any other line is a paragraph of its own, as written, since that's
// how it prints: Markdown's other marks would hide a stray one here and leave it in the PDF. Notes and citations, which
// don't print, are shown muted. Every word of the file is there, and none of it can be a link or markup (#711).
const RESUME_INLINE = /(\*\*.+?\*\*|<!--.{0,500}?-->|\[#[a-z0-9][a-z0-9-]{0,40}\])/;
const resumeInline = (text, bold = true) => text.split(RESUME_INLINE).filter(Boolean).map((part) => (
  bold && /^\*\*.+\*\*$/.test(part) ? h("strong", {}, resumeInline(part.slice(2, -2), false))
    : /^(<!--.*-->|\[#.*\])$/.test(part) ? h("span", { class: "muted" }, part) : part));

function resumeDrawn(text, opts = {}) {
  const blocks = [];
  let list = null;
  // A note over several lines is one piece, so nothing inside it is drawn as part of the document.
  const pieces = String(text || "").split(/^([^\S\n]*<!--(?:(?!-->)[^]){0,5000}-->)/m)
    .flatMap((piece, at) => (at % 2 ? [piece.trim()] : piece.split(/\r\n|[\n\r\v\f\x85\u2028\u2029]/).map((line) => line.trim())));
  for (const line of pieces) {
    const [, mark, rest] = /^(#{1,4}|[=@~*+-])\s+(.+)$/.exec(line) || [];
    const bullet = "*+-".includes(mark || "none");
    if (bullet && !list) blocks.push(list = h("ul"));
    if (!bullet) list = null;
    if (bullet) list.append(h("li", {}, resumeInline(rest)));
    // Closed with a mark of its own, which markdown() takes off, so the one in "C#" stays.
    else if (mark && mark[0] === "#") blocks.push(...markdown(`${line} #`, { ...opts, inline: (part) => resumeInline(part, false) }));
    else if (mark === "=" || mark === "~") blocks.push(h("p", {}, h("em", {}, resumeInline(rest, false))));
    else if (mark) blocks.push(h("p", {}, resumeInline(rest, false)));
    else if (line) blocks.push(h("p", {}, line.startsWith("<!--") && line.endsWith("-->") ? h("span", { class: "muted" }, line) : resumeInline(line)));
  }
  return blocks;
}

// A company or title as a table cell shows it: three lines at most, however long a board made it. The panel has all of it.
const clamped = (text) => h("span", { class: "clamp" }, text);

// Pay as a table can show it: "$255,850.00-361,200.00 USD" reads as $256k–$361k, "€95.000 - €115.000" as €95k–€115k,
// "EUR 60,000 - 80,000" as EUR 60k–80k and "$45 - $60 an hour" as $45–$60/hr, each figure read as pay.parse reads it.
// Anything it can't read is shown as the posting wrote it.
const PAY_CODES = "USD|CAD|AUD|NZD|EUR|GBP|CHF|SGD|INR|JPY|MXN|HKD|BRL|SEK|NOK|DKK|ISK|PLN|CZK|HUF|RON|BGN|RSD|UAH|ILS|AED|QAR|ZAR|NGN|KES|EGP|CNY|TWD|KRW|MYR|THB|IDR|VND|PKR|BDT|LKR|ARS|CLP|COP|UYU";
function shortPay(comp) {
  const text = (comp || "").trim();
  // "160,000", "60.000" or "55.000,00", "120'000" or "60 000", or plain digits, never the start of a longer figure.
  const amount = String.raw`(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?(?![\d.])`
    + String.raw`|\d{1,3}(?:['’ \u202f\u00a0]\d{3})+(?:[.,]\d{1,2})?(?![\d%])|\d+(?:\.\d+)?(?!\d|['’ \u202f\u00a0]\d{3}(?![\d%])))\s?([kKmM](?![a-z]))?`;
  const to = String.raw`\s*(?:-|–|—|to)\s*`;
  const codes = `(?:${PAY_CODES})`;
  // A figure a sign or code after a range opens instead, as pay.py's _OPENS reads it.
  const opens = String.raw`(?!\d|[^\S\n]?[$€£]?[^\S\n]?(?:\d{1,3}[,.'’ \u202f\u00a0]\d{3}(?!\d)`
    + String.raw`|(?!(?:19|20)\d\d(?!\d|\s*(?:-|–|—|to)\s*\d))\d{4}|\d{1,3}\s?[kK](?![a-zA-Z])`
    + String.raw`|\d{1,4}(?:[.,]\d{1,2})?\s*(?:\/\s*(?:hr|hour|h|day|wk|week|mo|month)\b|(?:[Pp]er|[Aa]n?)\s+(?:hour|day|week|month)\b|[Hh]ourly\b)))`;
  // The sign first, as "$45 - $60" or "CA$250K", the code first, as "EUR 60,000 - 80,000", or either after the figures,
  // as "60.000 € - 80.000 €" or "90,000 - 110,000 EUR", unless it opens the next figure, as the next range's sign does. The
  // one that starts first is the range.
  const forms = [
    [new RegExp(String.raw`(?<![A-Za-z])([A-Z]{1,2})?([$€£])\s?${amount}(?:${to}(?:[A-Z]{1,2})?[$€£]?\s?${amount})?`),
      (m) => ({ country: m[1], symbol: m[2], low: m[3], lowScale: m[4], high: m[5], highScale: m[6] })],
    [new RegExp(String.raw`(?<![A-Za-z])(${codes})\s?${amount}(?:${to}(?:${codes}\s?)?${amount})?`),
      (m) => ({ code: m[1], low: m[2], lowScale: m[3], high: m[4], highScale: m[5] })],
    [new RegExp(String.raw`(?<![\w.,'’$€£])(?<!\d[ \u202f\u00a0])(?:${amount}(?:\s?[$€£])?${to})?${amount}\s?(?:([$€£])|(${codes})(?![\w-]))${opens}`),
      (m) => ({ ...(m[1] ? { low: m[1], lowScale: m[2], high: m[3], highScale: m[4] } : { low: m[3], lowScale: m[4] }),
        symbol: m[5], code: m[6] })],
  ];
  let read = null;
  let at = Infinity;
  for (const [pattern, take] of forms) {
    const found = text.match(pattern);
    if (found && found.index < at) [read, at] = [take(found), found.index];
  }
  if (!read) return text;
  const { country, symbol, low, lowScale, high, highScale } = read;
  // US$ is the plain dollar. CA$ and A$ stay as they are.
  const prefix = country && country !== "US" ? country : "";
  const scale = { k: 1e3, m: 1e6 };
  const value = (written, unit, other) => {
    unit = (unit || other || "").toLowerCase();
    let digits = written.replace(/['’ \u202f\u00a0](?=\d{3})/g, "");
    // No pay is written to a tenth of a cent, so "€194.390" is €194,390 and "€55.000,00" is €55,000. "$1.25M" keeps its point.
    if (/^\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?$/.test(digits) && !(unit && !digits.includes(",") && digits.split(".").length === 2)) {
      digits = digits.replace(/\./g, "").replace(",", ".");
    } else if (/^[^,]*,\d{1,2}$/.test(digits)) {
      digits = digits.replace(",", ".");
    }
    return Number(digits.replace(/,/g, "")) * (scale[unit] || 1);
  };
  // "$150-200k" means thousands at both ends.
  const values = [value(low, lowScale, highScale), ...(high ? [value(high, highScale, lowScale)] : [])];
  const per = /\b(hour|hourly|hr)\b|\/\s*h(?:ou)?r\b/i.test(text) ? "/hr"
    : /\b(day|daily)\b/i.test(text) ? "/day"
    : /\b(week|weekly|wk)\b/i.test(text) ? "/wk" : /\b(month|monthly|mo)\b/i.test(text) ? "/mo" : "";
  const code = read.code || (text.match(new RegExp(String.raw`\b(${PAY_CODES})\b`)) || [])[1];
  const brief = (n, unit) => `${n < 10 ? n.toFixed(1).replace(/\.0$/, "") : Math.round(n)}${unit}`;
  const figure = (n) => (n >= 1e6 ? brief(n / 1e6, "M") : n >= 1e3 ? brief(n / 1e3, "k") : Number.isInteger(n) ? n : n.toFixed(2));
  if (!symbol) return `${code} ${[...new Set(values.map(figure))].join("–")}${per}`;
  const shown = [...new Set(values.map((n) => `${prefix}${symbol}${figure(n)}`))].join("–");
  // A dollar amount in another country's dollars says which. A euro or pound sign already does.
  return `${shown}${per}${symbol === "$" && !prefix && code && code !== "USD" ? ` ${code}` : ""}`;
}

// A state takes the server seconds to work out, and longer while it works out another, so one asked for before a change
// can come back after it. Drawn, it would put a job you just moved back where it was. These count the changes the
// server has made for this page and the states asked for and drawn, so refresh() can leave such an answer out.
let changesMade = 0;
let stateAsked = 0;
let stateDrawn = 0;

// A browser that hasn't been given Pyrite's key gets nothing from the server, so the page says, once and over
// everything, how to get it: the launcher or `pyrite open` on this computer, or the link `pyrite key` prints. The demo,
// which the server says it is, printed its own link when it started, and that's the one to open.
//
// Nothing of the search stays behind it, on the page or in the browser's storage (#825). Only what you typed and hadn't
// saved is still there, in the notice, to copy.
function showKeyNeeded(demo) {
  if ($("key-needed")) return;
  const words = wordsUnsaved();
  emptyPage();
  if (words.length) drafts.set("key-needed", words);  // So closing the tab still asks.
  document.body.append(h("div", { id: "key-needed", class: "key-needed", role: "alertdialog", "aria-labelledby": "key-needed-title" },
    h("div", { class: "panel" },
      h("h2", { id: "key-needed-title" }, "This browser needs Pyrite's key"),
      demo ? h("p", {}, "Started with ", h("code", {}, "pyrite demo"), "? Open the link it printed in its window, the one with ",
        h("code", {}, "?key="), " in it. It carries the key, and this page then opens.") : null,
      h("p", {}, "Nothing can be shown or changed until it has it. On this computer, open Pyrite from its launcher or run ",
        h("code", {}, "pyrite open"), ". For a phone or another computer, run ", h("code", {}, "pyrite key"),
        " on this computer and open the link it prints there, once."),
      words.length ? [h("p", {}, "What you typed here isn't saved. Copy it before you close or reload this page."),
        words.map((text) => {
          const box = h("textarea", { readonly: true, rows: "4", "aria-label": "What you typed, not saved" });
          box.value = text;
          return box;
        })] : null)));
}

// The boxes you've typed in, for those that keep no draft, such as Profile's and Add a posting's.
const typedIn = new WeakSet();
document.addEventListener("input", (e) => typedIn.add(e.target), true);

// Every text typed and not saved, wherever it is. Not a day, a time or a pick from a list, nor a search or a filter.
function wordsUnsaved() {
  const profile = profileTextOpen() || profilePending || profileTyping() || profileAnswersHeld();
  const saved = (box) => (box.closest("#view-settings") && !dirtyParts.size) || (box.closest("#view-profile") && !profile);
  const boxes = [...document.querySelectorAll("textarea, input:is(:not([type]), [type=text], [type=url])")]
    .filter((box) => typedIn.has(box) && !box.dataset.draft && !box.closest("#view-radar, #palette") && !saved(box));
  const kept = [...drafts.values()].flatMap((fields) => Object.entries(fields)).filter(([field]) => !/(?:kind|role|per)$/i.test(field));
  return [...new Set([...kept.map(([, text]) => text), ...boxes.map((box) => box.value), ...profileWordsHeld()])]
    .filter((text) => text.trim() && !/^\d{4}-\d{2}-\d{2}(?:T[\d:]+)?$|^\d{2}:\d{2}$/.test(text));
}

// The page as the server sends it, before anything of the search is drawn.
const EMPTY_PAGE = [...document.body.children].filter((el) => el.tagName !== "SCRIPT").map((el) => el.cloneNode(true));

function emptyPage() {
  dropKept();
  state = null;
  keptAt = null;
  openJobId = null;
  // What was asked for before this, and answered after it, isn't drawn.
  stateDrawn = stateAsked += 1;
  panelAsked += 1;
  clearTimeout(sayTimer);
  saying = [];
  // The empty one first, since what listens for focus leaving looks for its own part of the page.
  const drawn = [...document.body.children].filter((el) => el.tagName !== "SCRIPT");
  document.body.prepend(...EMPTY_PAGE.map((el) => el.cloneNode(true)));
  drawn.forEach((el) => el.remove());
  // Its buttons do nothing, so a keyboard goes to the notice over them.
  [...document.body.children].forEach((el) => { el.inert = true; });
  document.title = APP_NAME;
}

const NO_ANSWER = "Pyrite didn't answer";
// What sends something and saves nothing: a preview, or a check of what's typed.
const ONLY_ASKS = /\/(?:preview|test-board|draft-check|jobs\/read|suggest-(?:facts|picks)|profile\/(?:draft|import-resume|backup\/there)|gaps\/chat)$/;

async function api(path, body) {
  let res;
  let data;
  try {
    res = await fetch(path, body ? {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    } : undefined);
    data = await res.json();
  } catch (err) {
    // A TypeError is no answer, or half of one, so whether a save went through isn't known (#938). It has no status.
    if (err instanceof TypeError) {
      throw new Error(body && !ONLY_ASKS.test(path) ? `${NO_ANSWER}, so this may not be saved. Look again once it's back.` : `${NO_ANSWER}.`);
    }
    const none = new Error(`The server gave no usable answer (${res.status}).`);
    none.status = res.status;
    throw none;
  }
  if (res.status === 401 && data.key_needed) showKeyNeeded(Boolean(data.demo));
  if (!res.ok) {
    // 428 means the change needs a code: data says what for. The caller decides what to do with it.
    const err = new Error(data.error || (res.status === 428 ? "This change needs a code." : `Request failed (${res.status})`));
    err.status = res.status;
    err.data = data;
    if (data.signed_out) signedOutHere();
    throw err;
  }
  if (body) changesMade += 1;
  // A save that changed facts.md can change what's ready to send, so the state is read again now, not at the next poll.
  if (body && data && data.facts_changed) factsSaved(path, data.rechecked);
  // What was just recorded on a job may be what you logged by hand under Work search, which would count it twice.
  if (body && data && data.logged_too) toastWithNext(data.logged_too);
  return data;
}

// After a save that changed facts.md: read the state again, and say which ready drafts the change moved to Blocked,
// once the state can name them. Confirming a line says so in its own panel, so it's left to that.
async function factsSaved(path, rechecked) {
  await refresh();
  const dropped = (rechecked && rechecked.dropped) || [];
  if (!dropped.length || path === "/api/facts/confirm-line") return;
  const names = dropped.map((id) => ((state && state.jobs.find((job) => job.id === id)) || {}).company || "one draft");
  const one = names.length === 1;
  toast(`Saved. With that change to your fact bank, ${one ? `the ${names[0]} draft` : `${names.length} ready drafts (${names.join(", ")})`} `
    + `no longer ${one ? "passes" : "pass"} the assay, so ${one ? "it's" : "they're"} under Blocked on To do now.`);
}

// The status each kind of reply moves a job to, as HEARD_BACK in server.py has it.
const HEARD_BACK = { reply: "responded", interview: "interviewing", offer: "offer", rejected: "rejected" };

// Where an action moves a job, when the page can tell before the server's next state: "" when it can't or it stays.
function movesTo(job, body) {
  if (body.action === "status") return body.status;
  // Another reply on a job that heard back already leaves it where it is.
  if (body.action === "heard_back") {
    const to = HEARD_BACK[body.kind] || "";
    return to === job.status || (body.kind === "reply" && ["interviewing", "offer"].includes(job.status)) ? "" : to;
  }
  if (body.action === "accept") return "accepted";
  if (body.action === "posting_gone") return "closed";
  if (body.action === "reopen" && job.status === "accepted") return "offer";
  if (body.action === "tailor_next") return ["new", "passed", "closed"].includes(job.status) ? "shortlisted" : "";
  return "";
}

// Which move this window last made of each job, as the server named it, for its Undo to take back that one and not one
// another window has made since. Null where its last press moved nothing, as when another window had done it already.
const moveMade = new Map();

// Sends one action for a job. One that moves it to another stage moves it on the page as soon as the server has done
// it, since the state that says so takes seconds to come: until then the job stayed where it was, and I applied or
// Got a reply looked as if it had done nothing. `stage` is the status the button's own page showed, which every button
// that moves a job gives: one that would take back what another window did since is refused.
async function jobAction(id, body, stage = null) {
  const job = state && state.jobs.find((j) => j.id === id);
  const status = job ? movesTo(job, body) : "";
  const answer = await sendAction(id, stage ? { ...body, stage } : body);
  if (answer && "move" in answer) moveMade.set(id, answer.move);
  if (status) moveNow(id, status, body.date || (body.action === "status" && job.kept_on) || "");
  else settleNow(id, body);
  return answer;
}

// What else the page can tell once the server has done it, with the job where it was: a draft kept as it is after a gap
// you answered, and a note sent today, which answers a follow-up that was due and moves the reminder on, as
// store.log_outreach does.
function settleNow(id, body) {
  const job = state && state.jobs.find((j) => j.id === id);
  if (!job) return;
  if (body.action === "gap_seen") {
    job.rework = null;
    offTodo((o) => o.job_id === id && o.kind === "Rework");
    for (const o of [...state.orders, ...(state.inbox || []).flatMap((group) => group.orders)]) {
      if (o.job_id !== id || typeof o.rework !== "string") continue;
      ["detail", "own"].forEach((words) => { if (o[words]) o[words] = o[words].replace(o.rework, "").trim(); });
      o.rework = null;
    }
  } else if (body.action === "reached_out" && (!body.date || body.date === localToday()) && job.status === "applied"
    && job.chase === "due" && job.next_action === "Follow up") {
    Object.assign(job, { reached_out: true, chase: "", step_due: false, next_action_date: localToday((state.run && state.run.follow_up_days) || 7) });
    offTodo((o) => o.job_id === id && o.kind === "Follow up");
  } else return;
  render();
}

// Takes items off To do, in the list and in the groups it's laid out in.
function offTodo(gone) {
  state.orders = state.orders.filter((o) => !gone(o));
  if (state.inbox) state.inbox = state.inbox.map((group) => ({ ...group, orders: group.orders.filter((o) => !gone(o)) })).filter((group) => group.orders.length);
}

// I applied is asked which was sent when the job's sent/ holds a copy that isn't this draft and nothing recorded, then
// sent again with the answer (#673, #694). Not answered, nothing is recorded.
async function sendAction(id, body) {
  const applied = body.action === "applied_without_draft" || (body.action === "status" && body.status === "applied");
  try {
    return await sendAsked(id, body);
  } catch (err) {
    // No answer, or half of one, leaves it unknown whether the server had recorded it by then (#734).
    if (!applied || err.status || err.cancelled) throw err;
    throw new Error(`${NO_ANSWER}, so this may not be recorded. Look at the job once it's back.`);
  }
}

async function sendAsked(id, body) {
  const path = `/api/job/${id}/action`;
  // Where the edit began, worked out as it's sent: a save that waited for the one before it began from that one's text.
  if (typeof body.was === "function") body = { ...body, was: body.was() };
  try {
    return await api(path, body);
  } catch (err) {
    if (!err.data || !err.data.which_sent) throw err;
    const keep = await askWhichSent(id, err.data.which_sent, err.data.kept_on);
    if (!keep) throw Object.assign(new Error("Nothing was recorded."), { cancelled: true });
    return api(path, { ...body, keep });
  }
}

// "draft", "sent" or "" for neither.
function askWhichSent(id, files, keptOn) {
  const { app_folder: folder } = (state && state.jobs.find((j) => j.id === id)) || {};
  return new Promise((done) => {
    let keep = "";
    const pick = (label, value, cls = "btn") => h("button", { class: cls, type: "button", onclick: () => { keep = value; box.close(); } }, label);
    const box = h("dialog", { class: "dialog which-sent", "aria-labelledby": "which-sent-title" },
      h("h2", { id: "which-sent-title" }, "Which did you send?"),
      h("p", {}, "This job's folder already has a copy in sent/ that isn't this draft, and nothing on record says it was sent."),
      h("ul", {}, files.map((file) => h("li", {}, folder
        ? h("a", { href: fileHref(`${folder}/sent/${file}`), target: "_blank", rel: "noopener" }, file) : file))),
      h("p", { class: "muted" }, `Your pick is kept as the record of what you sent. Nothing is deleted.${keptOn
        ? ` The copy in sent/ is recorded as sent on ${shortDate(keptOn)}, the day Pyrite kept it, and this draft as sent today.` : ""}`),
      h("div", { class: "row" }, pick("This draft", "draft"), pick("The copy in sent/", "sent"), pick("Cancel", "")));
    box.addEventListener("close", () => { box.remove(); done(keep); });
    document.body.append(box);
    box.showModal();
  });
}

// The statuses a job is still in play at, as ACTIVE in store.py has them. The rest are under Closed.
const ACTIVE = ["new", "shortlisted", "needs_fix", "ready", "applied", "responded", "interviewing", "offer"];

// Each job as it was when you closed it here, by job.
const wholeRows = new Map();

// A job at a new status on the page, with what store.set_status changes with it: the dates it stamps and the follow-up
// it sets or clears. It leaves the to-do list, whose items were for where it was, and is counted at its new stage. An
// offer you take is the one the Offer page wraps up after. The next state brings the rest.
// `day` is the one given for an application, which is today's otherwise.
function moveNow(id, status, day = "") {
  const job = state && state.jobs.find((j) => j.id === id);
  if (!job || job.status === status) return;
  // The state has a closed job never sent as a short row, which no other view can draw (#801). Undo puts back the row it
  // was here. One closed before the page loaded waits where it is for the next state.
  if (job.short && ACTIVE.includes(status)) {
    if (!wholeRows.has(id)) return;
    delete job.short;
    Object.assign(job, wholeRows.get(id));
  } else if (!job.short && !ACTIVE.includes(status)) wholeRows.set(id, { ...job });
  const now = new Date().toISOString();
  const heard = ["responded", "interviewing", "offer", "accepted"].includes(status);
  const open = ACTIVE.includes(status);
  if (status === "applied") {
    const on = (!job.applied_at && day) || localToday();
    if (!job.applied_at) Object.assign(job, { applied_at: on === localToday() ? now : `${on}T12:00:00+00:00`, applied_day: on, days_since_applied: -daysUntil(on) });
    Object.assign(job, { next_action: "Follow up", next_action_date: localToday(((state.run && state.run.follow_up_days) || 7) + daysUntil(on)) });
  }
  if (heard || (status === "rejected" && job.applied_at)) job.response_at = job.response_at || now;
  if ((heard && job.next_action === "Follow up") || !open) Object.assign(job, { next_action: "", next_action_date: null });
  if (status === "interviewing") job.interview_at = job.interview_at || now;
  if (status === "offer" || status === "accepted") job.offer_at = job.offer_at || now;
  Object.assign(job, { status, status_changed_at: now, closed_out_at: open ? null : now, closed_out_day: open ? null : localToday(), chase: "",
    step_due: Boolean(job.next_action_date && job.next_action_date <= localToday()) });
  if (status === "accepted") state.taken = id;
  else if (state.taken === id) state.taken = null;
  offTodo((item) => item.job_id === id);
  for (const stage of state.funnel) {
    const statuses = stage.stage === "Prospects" ? ["new"] : (COLUMNS.find((c) => c.title === stage.stage) || {}).statuses;
    if (statuses) stage.count = state.jobs.filter((j) => statuses.includes(j.status)).length;
    if (stage.stage === "Prospects" && state.stats) state.stats.to_triage = stage.count;  // The rail's.
  }
  render();
}

// A change that loosens the fact check needs a code Pyrite sends to this computer's notifications. `send` sends the
// change again with a request id and code (both null to ask for a fresh code), and `cancelled` puts the form back.
let codePrompts = 0;
function codePrompt(first, send, cancelled) {
  let current = first;
  const digits = (value) => value.replace(/\D/g, "");
  const list = h("ul", { class: "code-changes" });
  const note = h("p", {});
  const fallback = h("p", { class: "muted" });
  const id = `code-input-${++codePrompts}`;
  const input = h("input", { id, class: "code-input", inputmode: "numeric", autocomplete: "one-time-code", maxlength: "7",
    placeholder: "000 000" });
  const error = h("p", { class: "error", role: "alert" });
  const ok = h("button", { class: "btn primary", type: "button", disabled: true }, "Confirm");
  // Windows labels the notification with the app that shows it, Windows PowerShell, so say so. Once closed, it's gone.
  const where = /Windows/.test(navigator.userAgent)
    ? " It pops up in the corner of the screen, from Windows PowerShell. If you've closed it, choose Send a new code."
    : "";
  const label = h("label", { class: "code-label", for: id });
  const show = (fresh) => {
    current = fresh;
    fill(list, current.changes.map((change) => h("li", {}, `It will ${change}.`)));
    // On Linux the notification only says a code is waiting, since other accounts can read what it says.
    const inNotification = current.sent && current.shows_code !== false;
    // No `pyrite` command is on the PATH of someone who starts Pyrite from its launcher, so the server says what runs it.
    const run = `Run \`${current.code_command || "pyrite code"}\` in a terminal on this computer to see the code`;
    note.textContent = inNotification
      ? `Pyrite just sent a 6-digit code to this computer's notifications.${where} Type it in the box below and choose Confirm. It works once, for this change only, for 2 minutes.`
      : `${current.sent ? "Pyrite has a 6-digit code waiting." : "The notification didn't go through."} ${run}, then type it in the box below and choose Confirm. It works once, for this change only, for 2 minutes.`;
    fallback.textContent = inNotification ? `No notification? ${run}.` : "";
    fallback.hidden = !inNotification;
    label.textContent = inNotification ? "Code from the notification" : "Code from the terminal";
    input.value = "";
    ok.disabled = true;
  };
  const restart = async () => {
    try {
      await send(null, null);
    } catch (err) {
      if (err.status !== 428) throw err;
      show(err.data);
    }
  };
  input.addEventListener("input", () => { ok.disabled = digits(input.value).length !== 6; });
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !ok.disabled) ok.click();
    if (e.key === "Escape") cancel.click();
  });
  ok.addEventListener("click", async () => {
    error.textContent = "";
    ok.disabled = true;
    try {
      await send(current.request_id, digits(input.value));
    } catch (err) {
      if (err.status === 428) show(err.data);
      error.textContent = err.message;
      ok.disabled = digits(input.value).length !== 6;
      input.focus();
    }
  });
  const resend = h("button", { class: "btn", type: "button", onclick: async () => {
    error.textContent = "";
    try {
      show(await api("/api/profile/code", { action: "resend", request_id: current.request_id }));
    } catch (err) {
      // That code had ended, so make the change again for a new one.
      try {
        await restart();
      } catch (again) {
        error.textContent = again.message;
      }
    }
    input.focus();
  } }, "Send a new code");
  const cancel = h("button", { class: "btn", type: "button", onclick: async () => {
    try {
      await api("/api/profile/code", { action: "cancel", request_id: current.request_id });
    } catch (err) {
      // Nothing was waiting. Either way, nothing was changed.
    }
    cancelled();
  } }, "Cancel");
  show(first);
  setTimeout(() => input.focus(), 0);
  return h("div", { class: "code-prompt", role: "group", "aria-label": "Confirm with a code" },
    h("p", { class: "code-title" }, "This change lets drafts say more, so it needs a code"), list, note,
    label,
    h("div", { class: "part-actions" }, input, ok, resend, cancel), fallback, error);
}

// ---- Top of page ----

// Mail is checked with the boards and listed with them on the Sources tab, but a failing inbox is named apart.
const isMail = (source) => /^inbox:/.test(source.source_key || "");
// How many failing sources the status popover names before it says how many more.
const FAILING_NAMED = 3;
// A source as the popover names it: the company, the kind of board, and what went wrong, cut short.
const sourceLabel = (source) => {
  const kind = (source.source_key || "").split(":")[0];
  return `${source.company || source.source_key}${kind ? ` (${capitalized(kind)})` : ""}: ${clip(source.said || source.last_error, 120)}`;
};
const openSourcesLink = () => h("button", { class: "linkish", type: "button",
  onclick: () => { toggleStatus(false); showTab("sources"); } }, "Open Sources");
// A link to where a connector is mended, as the server names it. Only an http or https address becomes a link.
const outsideLink = (link) => (link && safeHref(link.href)
  ? h("a", { class: "btn small", href: link.href, target: "_blank", rel: "noopener noreferrer" }, link.label) : null);
// What to do when Gmail's connector needs you, under its error on the Sources tab: the steps, where to take them,
// and a check to run once they're done. A check reads the boards too, as every mail check does.
function connectorHelp(help) {
  const busy = ((state.tasks || {}).sweep || {}).state === "running";
  const why = notReady("sweep");
  return h("div", { class: "source-help" },
    h("p", {}, help.steps),
    h("div", { class: "part-actions" }, outsideLink(help.link),
      h("button", { class: "btn small", type: "button", disabled: busy || Boolean(why), title: why || sweepTitle(),
        onclick: () => startRun("sweep") }, busy ? "Checking…" : "Check mail and boards")));
}
// ---- Signing in to Claude ----
// One control wherever Claude being signed out shows: To do, the status pop-up, the mail row on Sources and Settings ›
// Claude. It opens Claude's own approval page in the browser of the computer Pyrite runs on, and the page waits with you.
const signInNow = () => (state && !keptAt && state.sign_in) || null;
const signInWaits = () => Boolean(signInNow() && signInNow().state === "waiting");
const onThisComputer = () => ["localhost", "127.0.0.1", "[::1]"].includes(location.hostname);

let signingIn = false;  // Not the button's own disabled, which would lose the keyboard's place on it.
async function signIn() {
  if (signingIn) return;
  signingIn = true;
  try {
    state.sign_in = (await api("/api/sign-in", {})).sign_in;
    if (!$("toast").hidden && $("toast").querySelector(".sign-in")) toast(signInOpened());
  } catch (err) {
    toast(err.message);
  } finally {
    signingIn = false;
  }
  await refresh();
}

// Draws a box that may hold the button, with the keyboard's place kept on the button when it was there.
function fillKeepingSignIn(box, ...what) {
  const on = document.activeElement;
  const had = on && box.contains(on) && on.matches(".sign-in");
  fill(box, ...what);
  const button = had && box.querySelector(".sign-in");
  if (button) button.focus();
}

function signInButton(label = "Sign in to Claude") {
  return h("button", { class: "btn small sign-in", type: "button", title: "Opens Claude's approval page in the browser. Pyrite sees no password.",
    onclick: signIn }, label);
}

const signInOpened = () => (onThisComputer() ? "Approve the page that opened in your browser." : "Approve the page that opened on the computer Pyrite runs on.");

// How a sign-in that ended without you signed in is said.
const signInFailed = (now) => (now.stopped ? now.said : `Claude wasn't signed in${now.said ? `: ${now.said}` : ""}.`);

function signInControl(now, command = true) {
  if (now.state === "waiting") {
    return h("div", { class: "sign-in-box says" }, h("span", {}, signInOpened()),
      signInButton("Open the page again"));
  }
  if (now.state !== "failed") return h("div", { class: "sign-in-box" }, signInButton());
  return h("div", { class: "sign-in-box says" }, h("span", {}, signInFailed(now)), signInButton(),
    command && !now.stopped ? h("span", { class: "muted" }, "Or run this in a terminal: ", h("code", {}, now.command)) : null);
}

// A button was refused since Claude is signed out: the way to sign in, there and then. toast() gives it the button.
const SIGNED_OUT_SAID = "Claude is signed out.";
const saysSignedOut = (text) => String(text || "").includes(SIGNED_OUT_SAID);
let signedOutMet = false;
function signedOutHere() {
  signedOutMet = true;
  toast(SIGNED_OUT_SAID);
}

// Once Claude is signed in, by whichever way, what buttons said of it before goes.
function signedOutOver() {
  if (keptAt || (signInNow() && signInNow().out)) return;
  signedOutMet = false;
  if (saysSignedOut(runError)) runError = "";
  if (saysSignedOut(claudeRefused)) claudeRefused = "";
  const refused = $("refresh-error");  // In the job's panel, while one is open.
  if (refused && saysSignedOut(refused.textContent)) fill(refused);
  if (!$("toast").hidden && $("toast").querySelector(".sign-in")) toastDone();
}

// Says how a sign-in ended, once, by the look that first sees it, and has Settings › Claude ask again.
let signInWas = "";
function signInMoved() {
  if (keptAt) return;
  profileCanDoMoved();
  const now = signInNow();
  const at = now ? now.state : "";
  const was = signInWas;
  signInWas = at;
  if (was === at) return;
  if (was === "waiting" && at === "done") {
    toastInTurn([`Signed in to Claude${now.account ? ` as ${now.account}` : ""}.`, now.again.includes("mail") ? "Checking mail again." : "",
      now.again.includes("run") ? "Starting today's daily run." : ""].filter(Boolean).join(" "));
  } else if (was === "waiting" && at === "failed") toastInTurn(signInFailed(now));
  if (settingsStatusBoxes.claude && settingsStatusBoxes.claude.isConnected) loadSettingsStatus(at === "done");
}

// What it means when a board's feed says there's no board at its address, under its error on the Sources tab, and the
// way to Profile › Companies, where it's changed or no longer watched.
const toCompanies = () => h("div", { class: "part-actions" },
  h("button", { class: "btn small", type: "button", onclick: () => profileGo("companies") }, "Open Companies to watch"));
const boardGone = (hint) => h("div", { class: "source-help" }, h("p", {}, hint), toCompanies());

function renderSweep() {
  const run = state.last_run;
  const failed = state.sources.filter((s) => s.last_error && !isMail(s));
  const mailFailed = state.sources.filter((s) => s.last_error && isMail(s));
  const parts = [];
  if (run) {
    const reposted = run.stats.reposted ? `, ${run.stats.reposted} reposted` : "";
    parts.push(`Boards checked ${ago(run.finished_at)}: ${run.stats.postings.toLocaleString()} postings read across ${plural(run.stats.sources, "source")}, ${run.stats.new} new${reposted}.`);
    // "0 new" reads the same on a quiet day as when every title misses the role types, so what the filters leave out is said with why.
    if (run.left_out) parts.push(`Your filters leave out ${run.left_out.toLocaleString()} of them: ${run.left_out_why}.`);
    // A Workday site whose jobs near you were read only in part: its searches still ran.
    if ((run.stats.near_unread || []).length) parts.push(`Not every job near you at ${run.stats.near_unread.join(", ")} could be read. The next check tries again.`);
    // Without the Census list, places were judged by name alone, so a town near home may be among those left out.
    // A check from before the reason was made a sentence may have kept it without its full stop.
    if (run.stats.unmeasured) parts.push(`${String(run.stats.unmeasured).replace(/([^.!?…])\s*$/, "$1.")} Places were judged by name alone, and the next check tries again.`);
    // What a wider filter, or a change to Pyrite's own rules, had this check read again.
    if (run.again) parts.push(run.again);
    // A sweep after an update that changed scoring rescores prospects first. What that left out is named, and is under Closed.
    const r = run.stats.rescored;
    // One from before the scores that moved were counted has only how many were kept.
    const moved = r ? r.moved ?? r.kept : 0;
    const rescored = [moved ? `${plural(moved, "prospect")} got new scores` : "",
      r && r.dropped ? `${r.dropped} that no longer ${r.dropped === 1 ? "passes was" : "pass were"} left out: ${r.removed.join("; ")}` : ""].filter(Boolean);
    if (rescored.length) parts.push(`Scoring changed, so ${rescored.join(" and ")}.`);
    if (run.stats.rescore_put_off) parts.push(run.stats.rescore_put_off);
  } else {
    parts.push("The boards haven't been checked yet.");
  }
  const nodes = [parts.join(" ")];
  // Once the health checks can judge the pan against its schedule they say when it's overdue, so this older warning
  // only stands in while they can't: before they're sent, while paused, or with no schedule they can see.
  const panHealth = healthCheck("pan");
  if (run && (!panHealth || panHealth.state === "off") && Date.now() - toDate(run.finished_at).getTime() > 30 * 3.6e6) nodes.push(" ", h("span", { class: "alert" }, "Out of date: see Settings › Daily run."));
  if (failed.length) {
    // Named here, so a failing board doesn't take a trip to the Sources tab to find. The tab has them all.
    const named = failed.slice(0, FAILING_NAMED).map(sourceLabel);
    const more = failed.length > FAILING_NAMED ? `, and ${failed.length - FAILING_NAMED} more` : "";
    // A failure in words already ends its sentence, so the line doesn't add a second full stop.
    const line = `${plural(failed.length, "source")} failing: ${named.join("; ")}${more}`;
    nodes.push(" ", h("span", { class: "alert" }, /[.!?…]$/.test(line) ? line : `${line}.`), " ", openSourcesLink());
  }
  if (mailFailed.length) {
    nodes.push(" ", h("span", { class: "alert" }, mailFailed.every((s) => s.partly) ? "Some mail couldn't be read: see the Sources tab."
      : "Mail couldn't be checked: see the Sources tab."));
    if (!failed.length) nodes.push(" ", openSourcesLink());
  }
  fill($("sweep"), nodes);
}

// A board check you started reports the same numbers as the line above once it's done, so it isn't said twice.
const sweepShownAbove = (task) => Boolean(task.state === "done" && !task.by_you && state.last_run && state.last_run.finished_at
  && toDate(state.last_run.finished_at).getTime() >= toDate(task.started_at).getTime());

// The key numbers, on one line beside To do. Each one's detail is in its tooltip.
function renderKpis() {
  const s = state.stats;
  // A space between the number and its words, so a screen reader reads "1 ready to send", not "1ready" (r4 QA 10).
  const stat = (value, label, sub, hot) => h("span", { class: `stat${hot ? " hot" : ""}`, title: sub }, h("b", {}, value), " ", label);
  fill($("kpis"),
    // What To do lists under Send: a draft to check again isn't ready to send until it passes again (#525).
    stat(s.to_send, "ready to send", ["Passed the fact check as it is now, with the posting still up",
      s.to_send_warned ? `${warnedWords(s.to_send_warned, s.to_send)} something worth a look in ${s.to_send_warned === 1 ? "its" : "their"} panel` : ""].filter(Boolean).join(". ") + ".", s.to_send > 0),
    // The rest of what the rail counts under Ready to send, each only when there is one, so the two add up (#546).
    s.ready_recheck ? stat(s.ready_recheck, "to check again", "Files or sources changed since the assay passed it") : null,
    s.ready_rewriting ? stat(s.ready_rewriting, "being rewritten", "Its new verdict isn't in yet") : null,
    s.ready_closed ? stat(s.ready_closed, s.ready_closed === 1 ? "posting down" : "postings down", "Passed the fact check, but the posting came down") : null,
    stat(s.applied, "applied", `${s.applied_week} in the last 7 days`),
    stat(s.awaiting, "awaiting reply", s.follow_ups ? `${s.follow_ups} follow-up${s.follow_ups > 1 ? "s" : ""} due` : "No follow-ups due", s.follow_ups > 0),
    // Replies only: a rejection is counted beside it, not inside it, so the rate isn't flattering.
    stat(s.reply_rate === null || s.reply_rate === undefined ? "–" : `${s.reply_rate}%`, "reply rate",
      s.applied ? [`${s.replied} of ${s.applied} replied`, s.rejected ? `${s.rejected} rejected` : "", s.ghosted ? `${s.ghosted} ghosted` : "",
        s.median_days_to_reply !== null ? `median ${s.median_days_to_reply}d` : ""].filter(Boolean).join(", ") : "Nothing sent yet"),
    stat(s.interviews, s.interviews === 1 ? "interview" : "interviews", ["Reached interview stage or has a round booked", s.offers ? plural(s.offers, "offer") : "",
      s.accepted ? `${s.accepted} accepted` : ""].filter(Boolean).join(", ")));
}

// Fill a box that may hold a fold, keeping it open, and focus on it, since the page draws itself again every few seconds
// while a run goes (#600).
function refillFold(box, ...parts) {
  const was = box.querySelector("details");
  const open = Boolean(was && was.open);
  const focused = Boolean(was && was.querySelector("summary") === document.activeElement);
  fill(box, ...parts);
  const now = box.querySelector("details");
  if (now && open) now.open = true;
  if (now && focused) now.querySelector("summary").focus({ preventScroll: true });
}

// A report's words, with each job your dealbreakers held back a press from its panel (#606).
function reportWords(text) {
  const held = state.briefing.held;
  let at = held ? text.indexOf(held.line) : -1;
  if (at < 0) return [text];
  const parts = [];
  let done = 0;
  for (const { id, name } of held.jobs) {
    at = text.indexOf(name, at);
    if (at < 0) break;
    parts.push(text.slice(done, at), state.jobs.some((job) => job.id === id)
      ? h("button", { class: "linkish", type: "button", "data-held": id, onclick: () => openJob(id, held.jobs.map((job) => job.id)) }, name) : name);
    at += name.length;
    done = at;
  }
  return [...parts, text.slice(done)];
}

// Draw the report, keeping focus on a job it links.
function renderBriefing() {
  const had = document.activeElement;
  const id = $("briefing").contains(had) ? had.dataset.held : null;
  drawBriefing();
  const now = id && $("briefing").querySelector(`[data-held="${id}"]`);
  if (now) now.focus({ preventScroll: true });
}

// The report names jobs as they stood when it was written. Once you've applied or passed since, fold it away and say so.
// The field report, which names jobs as they stood when the run ended. Once a job it names has moved on, or To do's
// Send first is another draft, it folds away under what's changed and the draft to send first now (#547), so the
// report and the list below never disagree without saying so.
function drawBriefing() {
  const b = state.briefing;
  if (!b) return fill($("briefing"));
  const since = b.since || {};
  const moved = [since.applied ? `applied to ${plural(since.applied, "job")}` : "", since.passed ? `passed on ${since.passed}` : ""].filter(Boolean);
  // Pyrite's own passes, which aren't put down to you.
  const itself = [since.expired ? `${since.expired} whose closing ${since.expired === 1 ? "date has" : "dates have"} gone by` : "",
    since.judged ? `${since.judged} it judged a skip` : ""].filter(Boolean);
  const done = [moved.length ? `you ${moved.join(" and ")}` : "", itself.length ? `Pyrite passed on ${itself.join(" and ")}` : ""].filter(Boolean);
  const changed = b.changed || [];
  const parts = [done.length ? `since then ${done.join(", and ")}` : "",
    changed.length === 1 ? `${changed[0].name} is ${changed[0].now} now`
      : changed.length ? `${changed.length} jobs it names have moved on: ${changed.map((c) => `${c.name}, ${c.now}`).join("; ")}` : ""].filter(Boolean);
  const pick = !b.pick ? "" : b.pick.now ? ` Send ${b.pick.now} first now${b.pick.read_first ? ` ${b.pick.read_first}` : ""}${b.pick.was ? `, not ${b.pick.was}` : ""}.` : " Nothing is ready to send now.";
  const why = parts.length ? parts.join("; ") : "its draft to send first has changed";
  // A run that failed leads with one marked line and the step that fits its cause. The long detail is folded, and said
  // nowhere else (#600).
  if (b.failed) {
    return refillFold($("briefing"), h("span", { class: "when" }, `Field report, ${ago(b.ts)}`),
      h("div", { class: "callout bad failed-report" }, h("strong", {}, b.failed.line), h("p", {}, b.failed.next),
        b.failed.detail ? h("details", {}, h("summary", {}, `What the run did${parts.length || pick ? `. Out of date: ${why}.${pick}` : ""}`),
          h("p", {}, reportWords(b.failed.detail))) : null));
  }
  // What a run lost to Claude's failures is marked above the rest of its report, out of date or not (#622).
  const lost = b.lost ? h("div", { class: "callout bad failed-report lost-report" }, h("strong", {}, b.lost.line), h("p", {}, b.lost.next)) : null;
  const body = reportWords(b.lost ? b.lost.detail : b.body);
  // A space after when it was, so a screen reader reading the report it's focused on says "just now Judged", not
  // "nowJudged". It's in that line, since at the start of the next one it shows.
  if (!parts.length && !pick) return fill($("briefing"), h("span", { class: "when" }, `Field report, ${ago(b.ts)} `), lost, ...body);
  return refillFold($("briefing"), lost, h("details", { class: "stale-report" },
    h("summary", {}, `Field report from ${ago(b.ts)} is out of date: ${why}.${pick} The list below is current.`),
    h("p", {}, body)));
}

// Checking again rebuilds the documents, which can take a minute each. One is checked while the page waits. Several are
// the server's to check in turn, so closing the page doesn't stop it (#571).
let recheckProgress = "";

// The runs that check drafts: Check all, and the one Pyrite starts by itself after an update to the check or lines added to
// facts.md.
const CHECKS = ["check", "recheck"];

// How far a check of drafts has got, from this page, another one or by itself, or "".
function checkingNow() {
  const tasks = (state && state.tasks) || {};
  const run = CHECKS.map((kind) => tasks[kind]).find((task) => task && task.state === "running");
  if (!run) return recheckProgress;
  return run.detail.startsWith("Checking") ? run.detail : "Checking…";
}

async function recheckAll(ids) {
  recheckProgress = "Checking…";
  renderOrders();
  renderStage();
  try {
    if (ids.length > 1) runsStarted.check = (await api("/api/run", { kind: "check", ids })).id;
    else await api(`/api/job/${ids[0]}/action`, { action: "recheck" });
  } catch (err) {
    toast(ids.length > 1 ? err.message : `Couldn't check that draft again: ${err.message}`);
  }
  recheckProgress = "";
  await refresh();
}

// What the last check of drafts came to, over the list its drafts are in or left, for as long as a run's result shows.
function renderCheckSaid() {
  const tasks = state.tasks || {};
  const ended = CHECKS.filter((kind) => tasks[kind] && tasks[kind].finished_at && tasks[kind].state !== "cleared");
  const kind = ended.sort((a, b) => toDate(tasks[b].finished_at) - toDate(tasks[a].finished_at))[0];
  const run = tasks[kind];
  const recent = run && Date.now() - toDate(run.finished_at).getTime() < RUN_RESULT_SHOWN_FOR;
  $("check-said").hidden = !recent;
  if (recent) $("check-said").textContent = run.state === "failed" ? runFailedSaid(kind, run) : run.detail;
}

// A draft flagged after you answered a gap it lists: keep it as it is.
async function gapSeen(id, button) {
  button.disabled = true;
  try {
    await jobAction(id, { action: "gap_seen" });
    await refresh();
  } catch (err) {
    button.disabled = false;
    toast(err.message);
  }
}

// A tab as the rail names it, from its address: "radar" is Prospects. One the rail doesn't list keeps its address.
function railLabel(address) {
  const base = String(address).split("/")[0];
  const tab = tabs.find((t) => t.dataset.tab === base);
  return tab ? tab.querySelector(".rail-label").textContent : `${base[0].toUpperCase()}${base.slice(1)}`;
}

// What the Send first tag on To do means, as pipeline.send_order puts them.
const sendFirstMeans = () => `The one to send first of the drafts that can go: ${closeDeadline()} goes first, then postings that look live, then strong fits before good and stretch, then priority. One that's closed to where you live goes last.`;

// How close a deadline has to be to go first in the order to send, as it's set now, and where to change it (#607).
function closeDeadline() {
  const days = state && state.run ? state.run.decide_days : null;
  return `a deadline ${Number.isFinite(days) ? `within ${plural(days, "day")}` : "close by"} (Settings › Dashboard › Closing soon within)`;
}

// A group you fold or open stays that way in this browser. Storage can be switched off, so a failed read or write is
// ignored and each group starts as it would.
const INBOX_STORE = "pyrite.inbox-folds";
// A group longer than this starts folded, so a busy morning shows each kind of thing once. A group the server gives an
// open_up_to of its own, such as Send, starts open up to that many.
const INBOX_OPEN_UP_TO = 3;

function inboxFolds() {
  try {
    return JSON.parse(localStorage.getItem(INBOX_STORE) || "{}") || {};
  } catch (err) {
    return {};
  }
}

function foldGroup(kind, folded) {
  const folds = inboxFolds();
  folds[kind] = folded;
  try { localStorage.setItem(INBOX_STORE, JSON.stringify(folds)); } catch (err) { /* Then it isn't remembered. */ }
  renderOrders();
  // The list is drawn again, so the heading you pressed takes focus back.
  const toggle = [...document.querySelectorAll("#orders .group-toggle")].find((el) => el.dataset.kind === kind);
  if (toggle) toggle.focus();
}

// A copy of the page an older Pyrite kept has no groups, so each item is a group of its own until the server answers.
const inboxGroups = () => state.inbox || state.orders.map((o) => ({ kind: o.kind, cause: null, action: o.action || null, orders: [o] }));

// The jobs on the list as it's laid out, each once, for J and K to walk in the job panel.
const inboxJobIds = () => [...new Set(inboxGroups().flatMap((g) => g.orders.flatMap((o) => (o.jobs ? o.jobs.map((job) => job.id) : [o.job_id]))).filter(Boolean))];

// The jobs a group names, as a folded group sums them up. An item for a job or a mail starts with its company or its
// sender. One for neither, such as a Finish setup item, is a whole sentence, so those are counted, not run together.
function groupNames(orders) {
  const named = orders.filter((o) => o.job_id || o.alert_id || o.jobs);
  const names = [...new Set(named.flatMap((o) => (o.jobs ? o.jobs.map((job) => job.company) : [o.text.split(": ")[0]])))];
  const unnamed = orders.length - named.length;
  if (!names.length) return `${plural(unnamed, "thing")} to do`;
  const more = Math.max(names.length - 3, 0) + unnamed;
  if (more) return `${names.slice(0, 3).join(", ")} and ${more} more`;
  return names.length < 3 ? names.join(" and ") : `${names[0]}, ${names[1]} and ${names[2]}`;
}

// An item's job, on the panel's tab the item names, such as Documents for an interview's prep brief (#535) or for
// where a blocked draft's fix is (#533), and otherwise Overview, where most items' actions are, rather than whichever
// tab an earlier item left open. One for a round that's over brings that round's How it went into view, and one for a
// round coming up whose brief is written opens the brief.
async function openOrder(o, sluiceIds) {
  drawerTab = o.drawer || "overview";
  replyOpened = o.reply ? { id: o.job_id, line: o.reply } : null;
  // One to send asks you to read its draft, so it opens on that (#711).
  if (o.kind === "Send" && !o.drawer) drawerTab = "documents";
  // An interview with no day opens at the form that asks for it (#754).
  if (o.focus === "round") return void await askRoundDay(o.job_id, sluiceIds, true);
  // An interview with a prep brief opens the brief itself, unfolded, on Documents (#544).
  if (o.focus === "prep" && o.job_id) briefsOpen.add(o.job_id);
  const opened = await openJob(o.job_id, sluiceIds, true);
  if (opened && o.focus === "prep") {
    const summary = $("drawer").querySelector("#prep-brief .prep-brief-text summary");
    if (summary) {
      summary.scrollIntoView({ block: "start" });
      summary.focus();
    }
    return;
  }
  // A next step opens at its box, and an offer's answer day at the button that opens its terms (#754).
  const sets = opened && { step: "#next-step input", terms: "#offer-terms button" }[o.focus];
  if (sets) {
    const box = $("drawer").querySelector(sets);
    if (box) {
      box.scrollIntoView({ block: "center" });
      box.focus({ preventScroll: true });
    }
    return;
  }
  // One with no brief yet opens at the button that has Claude write it, which still asks first, or at the note that it's
  // being written (#604).
  if (opened && o.kind === "Upcoming") {
    const start = $("drawer").querySelector("#prep-brief .prep-going, .prep-start:not(:disabled)");
    if (start) {
      start.scrollIntoView({ block: "center" });
      start.focus({ preventScroll: true });
    }
    return;
  }
  // One that asks for a note opens at Reaching out, where it's drafted and logged (#229).
  const reaching = opened && o.focus === "note" && $("drawer").querySelector("#reaching-out");
  if (reaching) {
    reaching.scrollIntoView({ block: "start" });
    reaching.querySelector("h3").focus();
    return;
  }
  if (!opened || !o.round_id || o.kind !== "How it went") return;
  const round = $("drawer").querySelector(`[data-round="${Number(o.round_id)}"]`);
  const button = round && [...round.querySelectorAll("button")].find((b) => b.textContent === "How it went");
  if (!button) return;
  round.scrollIntoView({ block: "center" });
  button.focus();
}

// An item on To do, the same from one drawing of the list to the next, so focus can find it again.
// A possible reply is one email, whichever jobs it's still on.
const orderKey = (o) => (o.pair ? `${o.kind}|${o.pair.join("|")}` : o.reply ? `${o.kind}|${o.reply}` : [o.kind, o.job_id || (o.jobs ? o.jobs[0].id : ""), o.round_id || (o.focus === "terms" ? "terms" : ""), o.alert_id || "", o.tab || ""].join("|"));

// Where focus was in the list before it's drawn again, as the item's key, its place and the control's words.
function focusInOrders() {
  const had = document.activeElement;
  const li = had && $("orders").contains(had) ? had.closest("li[data-key]") : null;
  if (!li) return null;
  const all = [...$("orders").querySelectorAll("li[data-key]")];
  return { key: li.dataset.key, index: all.indexOf(li), main: had.classList.contains("order"), label: had.textContent };
}

// Put focus back where it was once the list is drawn again (#551): on the same control of the same item, such as Run
// Claude now's item, now saying the run is going; on that item's own line where the control is gone; or, where the
// item itself is gone, on the one that took its place. Never left on the page itself.
function refocus(was) {
  if (!was) return;
  const all = [...$("orders").querySelectorAll("li[data-key]")];
  const li = all.find((el) => el.dataset.key === was.key) || all[Math.min(was.index, all.length - 1)];
  if (!li) return;
  const controls = [...li.querySelectorAll("button, summary, a[href]")].filter((el) => !el.closest(".group-items") || li.closest(".group-items"));
  const same = !was.main && controls.find((el) => !el.classList.contains("order") && !el.disabled && el.textContent === was.label);
  const target = same || li.querySelector("button.order") || controls[0];
  if (target) target.focus();
}

// The Send items whose whole reason you opened on a narrow window, by job, so a refresh doesn't cut them again (#609).
const reasonsOpen = new Set();

// Shows the whole of what put a draft at its place, in place. A narrow window cuts it to two lines; a wide one never
// does, and hides this.
function wholeReason(o) {
  const label = () => (reasonsOpen.has(o.job_id) ? "Less" : "Full reason");
  return h("button", { class: "linkish reason-toggle", type: "button", title: `What put ${o.text} at its place`, onclick: (e) => {
    if (!reasonsOpen.delete(o.job_id)) reasonsOpen.add(o.job_id);
    e.currentTarget.textContent = label();
    e.currentTarget.closest("li").classList.toggle("reason-open", reasonsOpen.has(o.job_id));
  } }, label());
}

function renderOrders() {
  renderBriefing();
  const was = focusInOrders();
  const kindClass = (kind) => `kind kind-${kind.toLowerCase().replace(/\s+/g, "-")}`;
  const groups = inboxGroups();
  const sluiceIds = inboxJobIds();
  const folds = inboxFolds();
  const checkButton = (ids, label) => h("button", { class: "btn dismiss", type: "button", disabled: Boolean(checkingNow()),
    title: "Rebuilds the documents and runs the assay again. Takes up to a minute each.", onclick: () => recheckAll(ids) }, checkingNow() || label);
  // In a group of several, the kind and what they share are said once over them, so each line keeps only its own words.
  const item = (o, grouped) => {
    // A Judge item whose button was just refused says why, which pressing it again would only meet again.
    const refused = o.action === "run-claude" && claudeRefused ? `It couldn't start: ${claudeRefused}` : "";
    const why = refused || (o.reply ? replyDetailShown(o.detail) : grouped && o.own !== undefined ? o.own : o.detail);
    // A Send item with nothing of its place to open has its few words whole at any width, since nothing would open them.
    return h("li", { "data-key": orderKey(o), class: o.action === "pick-resume" || o.reply || (o.kind === "Send" && !o.whole) ? "whole-reason reason-open"
        : o.whole ? `whole-reason${reasonsOpen.has(o.job_id) ? " reason-open" : ""}` : null },
      // A job opens its drawer, and a setup item opens the Profile section or tab that fixes it. One with nowhere to
      // go is fixed in a file, so it's text, not a button that does nothing.
      h(o.job_id || o.tab ? "button" : "div", { class: "order", type: o.job_id || o.tab ? "button" : null,
        title: o.tab ? `Opens the ${railLabel(o.tab)} tab` : null,
        onclick: () => (o.job_id ? openOrder(o, sluiceIds) : o.show ? showProspects(o.show) : o.tab ? showTab(o.tab, true) : null) },
        grouped ? null : h("span", { class: kindClass(o.kind) }, o.kind),
        // A scam warning may name no job. Its sender and subject are the mail's own words, kept as text. The draft to
        // send first says so, as the field report names it.
        h("span", {}, h("span", { class: "what" }, o.text, o.first ? [" ", pill("good", "Send first", sendFirstMeans()), o.read_first ? h("span", { class: "read-first" }, ` ${o.read_first}`) : null] : null,
          o.worth_a_look ? [" ", worthLookPill(o.worth_a_look)] : null,
          o.rework ? [" ", pill("warn", "Rework", "Refresh resume rewrites it with your answer, or Got it keeps it as it is.")] : null),
          why ? h("span", { class: "why" }, why) : null,
          o.jobs && o.jobs.length > 1 ? replyJobs(o.reply, o.jobs, "", sluiceIds) : null)),
      o.alert_id ? h("button", { class: "btn dismiss", type: "button", onclick: () => dismissAlert(o.alert_id) }, "Dismiss") : null,
      o.reply ? orderDismiss(o) : null,
      o.pair && !state.demo ? twiceButtons(o.pair, o.can_join, "btn dismiss") : null,
      o.mail_text ? mailFold(orderKey(o), o.mail_text) : mailRead(orderKey(o), o.mail, "mail-read mail-fold"),
      o.whole && why ? wholeReason(o) : null,
      o.action === "recheck" && !state.demo ? checkButton([o.job_id], "Check again") : null,
      (o.rework || o.action === "gap_seen") && !state.demo ? h("button", { class: "btn dismiss", type: "button",
        title: o.rework ? "Keeps this draft as it is and takes the Rework mark off." : "Keeps this draft as it is and takes it off the list.",
        onclick: (e) => gapSeen(o.job_id, e.currentTarget) }, "Got it") : null,
      o.action === "run-claude" && !state.demo ? runClaudeHere() : null,
      // Once it's pressed, the item's own words say so.
      o.kind === "Judge" && o.busy && ((state.tasks || {}).claude || {}).stoppable ? runStop("claude") : null,
      o.action === "sign-in" && state.sign_in ? signInControl(state.sign_in) : null,
      o.action === "pick-resume" ? h("button", { class: "btn primary dismiss", type: "button", onclick: profilePickResume }, "Pick a resume…") : null);
  };
  const items = groups.map((group, index) => {
    if (group.orders.length === 1) return item(group.orders[0], false);
    const folded = folds[group.kind] ?? group.orders.length > (group.open_up_to || INBOX_OPEN_UP_TO);
    const id = `inbox-group-${index}`;
    const recheck = group.action === "recheck" && !state.demo ? group.orders.map((o) => o.job_id) : [];
    const count = String(group.orders.length);
    const what = folded ? groupNames(group.orders) : group.cause || `${count} of these`;
    // Its name keeps the count apart from the words beside it, and says it once: "Send, 2: Drafts that passed…" (#591).
    const named = `${group.kind}, ${what.startsWith(`${count} `) ? "" : `${count}: `}${sentence(what)}${folded && group.cause ? ` ${group.cause}` : ""}`;
    return h("li", { class: `order-group${folded ? " folded" : ""}`, "data-key": `group|${group.kind}` },
      h("div", { class: "group-head" },
        h("button", { class: "order group-toggle", type: "button", "aria-expanded": String(!folded), "aria-controls": id, "data-kind": group.kind, "aria-label": named,
          title: folded ? "Shows each of them" : "Folds them into this line", onclick: () => foldGroup(group.kind, !folded) },
          h("span", { class: kindClass(group.kind) }, group.kind, " ", h("span", { class: "group-count" }, count)),
          h("span", {}, h("span", { class: "what" }, what),
            folded && group.cause ? h("span", { class: "why" }, group.cause) : null),
          h("span", { class: "group-chevron", "aria-hidden": "true" })),
        recheck.length ? checkButton(recheck, `Check all ${recheck.length} again`) : null),
      h("ol", { class: "group-items", id, hidden: folded }, group.orders.map((o) => item(o, true))));
  });
  // Once the required sections are set, what setup leaves, such as the optional run notes, isn't all there is to do.
  const leftovers = items.length && !(state.guide && state.guide.active) && groups.every((g) => g.kind === "Finish setup");
  fill($("orders"), !items.length ? firstSteps() || emptyState("mark", "Nothing needs you right now.", "li")
    : leftovers ? [...items, firstSteps(true)].filter(Boolean) : items);
  refocus(was);
}

// Run Claude now beside the postings waiting to be judged (#527). It presses the status line's own button, so it asks
// first and says what it costs, as that one does, and isn't drawn while that one can't be pressed.
function runClaudeHere() {
  const button = $("run-claude");
  return button && !button.disabled
    ? h("button", { class: "btn dismiss", type: "button", title: button.title, onclick: () => button.click() }, RUNS.claude.idle) : null;
}

// Whether you watch any company's board, for what's said of the next check of them.
const watchesBoards = () => state.sources.some((s) => !isMail(s));

// To do with nothing on it, or nothing but setup's leftovers (`after`), in a search that hasn't got a job past
// Prospects yet: what happens next, rather than "Nothing needs you", which reads as if nothing will.
function firstSteps(after = false) {
  if (inDemo() || state.jobs.some((j) => j.status !== "new" && j.status !== "passed")) return null;
  const guide = h("a", { href: "#help/first-week" }, "Your first week");
  const press = (id, label) => {
    const button = $(id);
    const held = id === RUNS.claude.button ? runHeld("claude") : "";
    return button && !button.disabled ? h("button", { class: "btn small", type: "button", "aria-disabled": held ? "true" : null, title: held || null,
      onclick: () => button.click() }, `${label}${held ? LIMIT_REACHED : ""}`) : null;
  };
  const kept = state.jobs.filter((j) => j.status === "new").length;
  // Boards that failed when nothing was read: that's no connection or a wrong address, not filters leaving postings out.
  const unread = state.last_run && !state.last_run.stats.postings
    ? state.sources.filter((s) => s.last_error && !isMail(s)).length : 0;
  const boards = watchesBoards();
  // Said only of a run that's known to be set up, on and not paused. Where the schedule can't be read, nothing is promised.
  const runsDaily = (id) => !state.paused && (state.health?.checks || []).some((c) => c.id === id && c.timer);
  const said = !boards && !kept
    ? [`${after ? "" : "Nothing needs you yet. "}You watch no company's board, so add the postings you find.`,
      h("button", { class: "btn small", type: "button", onclick: () => $("add-open").click() }, "Add a posting")]
    : !state.last_run && boards
    ? [`${after ? "" : "Nothing needs you yet. "}The boards haven't been checked, so there are no postings to look at. Check the boards `
      + `now reads every company you watch and keeps the postings that fit${runsDaily("pan") ? ", as the morning run will each day" : ""}.`,
    press("run-sweep", "Check the boards now")]
    : kept
      ? [`Prospects has ${plural(kept, "posting")}. Run Claude now judges ${kept === 1 ? "it" : "them"} and writes `
        + `drafts for the best${runsDaily("run") ? ", or the morning run will" : ""}. Tailor on one writes it first. Each draft shows under Ready to `
        + "send, and here when it needs you.",
      h("button", { class: "btn small", type: "button", onclick: () => showTab("radar") }, "Open Prospects"), press("run-claude", "Run Claude now")]
      : unread
        ? [`The last board check couldn't read ${unread === 1 ? "the board" : `${unread} of the boards`} you watch, and `
          + "found no postings. Sources says what went wrong with each, and the next check tries again.",
        h("button", { class: "btn small", type: "button", onclick: () => showTab("sources") }, "Open Sources")]
      : ["The last board check kept no postings. The status line says what your filters left out and why, and Roles "
        + "you want and Where you'll work show what a change would let in.",
      h("button", { class: "btn small", type: "button", onclick: () => showTab("profile/roles") }, "Open Roles you want")];
  const [text, ...buttons] = said;
  return h("li", { class: "empty-state first-steps" }, stageIcon("pan", 48),
    h("div", { class: "stack" }, h("span", {}, text), h("div", { class: "row" }, ...buttons.filter(Boolean)),
      h("small", { class: "muted" }, guide, " in Help says what comes after.")));
}

// What the To do badge counts, as the server marks each item (#559): `now`, what needs a decision now, in its number,
// and `setup`, what Finish setup still lists once drafts exist, in a mark of its own beside it. An item that only says
// what's going on, such as a run under way, counts in neither. A copy of the page from before the marks counts all.
function todoCounts() {
  const badge = (o) => (o.badge === undefined ? "now" : o.badge);
  return { now: state.orders.filter((o) => badge(o) === "now").length, setup: state.orders.filter((o) => badge(o) === "setup").length };
}

// A rail button named by its view, with what's counted beside it, if anything.
function railNamed(button, counted) {
  button.setAttribute("aria-label", [button.querySelector(".rail-label").textContent, counted].filter(Boolean).join(", "));
}

// The rail's counts, and each pipeline stage under Pipeline with how many jobs are at it now, each counted once. A
// stage opens its own page.
function renderRail() {
  const count = (id, value, tone = "", why = null) => {
    const el = $(id);
    el.textContent = value ? value.toLocaleString() : "";
    el.className = `rail-count${tone ? ` ${tone}` : ""}`;
    el.title = why || "";
    // Named as "Prospects, 12", since the two run together in the button's own words.
    railNamed(el.closest("button"), el.textContent);
  };
  const todo = todoCounts();
  const setupSaid = todo.setup ? `${plural(todo.setup, "setup item")} under Finish setup` : "";
  count("count-todo", todo.now, "hot", setupSaid ? `${todo.now === 1 ? "1 thing that needs" : `${todo.now} things that need`} you now, and ${setupSaid}` : "Things that need you");
  // Setup apart: a dot beside the number, named for a screen reader as for the pointer.
  const setupMark = $("count-todo-setup");
  setupMark.hidden = !todo.setup;
  setupMark.title = todo.setup ? (todo.now ? `And ${setupSaid}` : `Nothing needs you now but ${setupSaid}`) : "";
  if (todo.setup) railNamed(setupMark.closest("button"), `${todo.now ? `${todo.now.toLocaleString()}, and ` : ""}${setupSaid}`);
  count("count-radar", state.stats.to_triage, "", `${state.stats.fresh} new, ${plural(state.stats.possible_ghosts, "possible ghost")}`);
  // Only what's new where one of you is interested, since Prospects counts the rest.
  const calling = (state.companies || []).filter((c) => c.unseen && (c.they_want || c.you_want));
  const callingNew = calling.reduce((sum, c) => sum + c.unseen, 0);
  count("count-companies", callingNew, "", callingNew ? `${plural(callingNew, "posting")} you haven't looked at, at ${plural(calling.length, "company", "companies")} one of you is interested in` : null);
  const closed = (state.closed || []).reduce((sum, c) => sum + c.count, 0);
  count("count-archive", closed, "", closedLine());
  // This week's work search against the rule, once a rule and the start of your claim are set.
  const work = state.work_search;
  count("count-worksearch", work ? `${work.count}/${work.needed}` : "", "", work ? `This week: ${work.line}` : null);
  // Off for someone not claiming benefits (#553): Settings › Work search brings it back, with everything logged.
  document.querySelector('.rail-nav button[data-tab="worksearch"]').hidden = state.work_search_on === false;
  const failing = state.sources.filter((s) => s.last_error).length;
  count("count-sources", failing, failing ? "bad" : "", failing ? `${plural(failing, "source")} failing` : null);
  // While a new workspace is set up, Profile shows how many of its required sections are set.
  profileRailCount(state.guide);
  profileAnnounce(state.guide);
  // The funnel's first stage is Prospects, which has its own place in the rail. The rest line up with the board's columns.
  const stages = state.funnel.filter((f) => f.stage !== "Prospects");
  fill($("rail-stages"), stages.map((f, index) => h("button", {
    class: `rail-stage${f.count ? "" : " none"}`, type: "button", title: `${f.stage}: ${f.count}`, "aria-label": `${f.stage}, ${f.count.toLocaleString()}`, "data-stage": COLUMNS[index].slug,
    "aria-current": stageOnShow() === COLUMNS[index].slug ? "page" : null,
    onclick: () => showTab(`pipeline/${COLUMNS[index].slug}`) },
  stageIcon(f.icon), h("span", { class: "rail-label" }, f.stage), h("span", { class: "rail-count" }, f.count.toLocaleString()))));
}

// The stage whose page is on show, or "" on the board or any other view.
const stageOnShow = () => ($("view-stage").hidden ? "" : stageAt);

// The top bar's one line of status: what's running, else when the boards were last read and how many things are wrong.
// The paragraphs it sums up, and the run buttons, open from it.
let statusSaid = "";  // What it last said, without how long ago.

function renderStatus(error = "") {
  const tasks = state ? state.tasks || {} : {};
  const busy = Object.keys(RUNS).find((kind) => tasks[kind] && tasks[kind].state === "running");
  const problems = $("status-pop").querySelectorAll(".alert").length + (error ? 1 : 0);
  const run = state && state.last_run;
  let text;
  // The kept copy's runs and problems are as they were then, so it says only what it is.
  const kept = keptAt ? `This is what was here ${ago(keptAt)}.` : "";
  if (error) text = kept ? `${error} ${kept}` : error;
  else if (kept) text = `Loading the latest. ${kept}`;
  else if (busy) text = RUNS[busy].busy;
  else text = run ? `Boards checked ${ago(run.finished_at)}` : "Boards not checked yet";
  // A run that may be stuck is one of them while it's going, and nothing else would say so (#915).
  const stuck = ["pan", "run", "jobs"].some((id) => mayBeStuck(healthCheck(id)));
  const wrong = problems && (!busy || stuck);
  if (!error && !kept && wrong) text += ` · ${plural(problems, "problem")}`;
  // A scheduled run waiting its turn hasn't started, and would otherwise look as if it never will (#345).
  if (!error && !kept) text += waitingRuns().map((kind) => ` · ${RUNS[kind].name} waiting`).join("");
  // A pause is set in Settings, so it's said here too, or a held search reads as a broken one.
  const paused = !error && !kept && state && state.paused;
  if (paused) text += paused.until ? ` · Daily runs paused until ${dayName(paused.until)}` : " · Daily runs paused";
  // Written only when it changes: it's a live region, and the same words written again are read again (#576). How long
  // ago the boards were read changes by the minute and is no news, so that alone is written without being said (#591).
  if ($("status-text").textContent !== text) {
    const news = text.replace(/ (?:just now|yesterday|\d+[mhd] ago)/, "");
    $("status-text").setAttribute("aria-live", news === statusSaid ? "off" : "polite");
    statusSaid = news;
    $("status-text").textContent = text;
  }
  $("status-icon").src = `/static/icons/${wrong ? "tarnished" : busy === "sweep" ? "pan" : busy ? "anvil" : "pan"}-24.png`;
  $("status").classList.toggle("problem", Boolean(wrong));
  $("status").title = problems ? "Something needs a look. Click for the details." : "Click for the details and the run buttons.";
}

function toggleStatus(open = $("status-pop").hidden) {
  $("status-pop").hidden = !open;
  $("status").setAttribute("aria-expanded", String(open));
}

// Jobs that left the pipeline, so the stages above don't hide where the rest went.
function closedLine() {
  const closed = state.closed || [];
  return closed.length ? `Closed: ${closed.map((c) => `${c.count} ${c.label}`).join(", ")}.` : "Nothing closed yet.";
}

// ---- Pipeline ----

// Each column is also a stage's own page, at #pipeline/ and its slug, which stages.js draws.
const COLUMNS = [
  { slug: "tailoring", title: "Being tailored", statuses: ["shortlisted", "needs_fix"], batch: true },
  { slug: "ready", title: "Ready to send", statuses: ["ready"], hint: "Read, then apply on the company's site" },
  { slug: "waiting", title: "Waiting to hear", statuses: ["applied"], hint: "Applied, nothing back yet" },
  { slug: "replied", title: "Replied", statuses: ["responded"] },
  { slug: "interviewing", title: "Interviewing", statuses: ["interviewing"] },
  { slug: "offer", title: "Offer", statuses: ["offer"] },
];

// `hints` adds the weakest signal, the Workday "-1" link, which only the Prospects table and the job panel have room for.
function freshnessPills(job, hints = true) {
  const pills = [];
  if (job.they_want && !job.applied_at) pills.push(pill("info", "Interested in you", `You logged that ${job.company} is interested in you. It raises priority, not the score.`));
  if ((job.scam_signs || []).length && !job.applied_at) pills.push(pill("bad", "Possible scam", postingScam(job)));
  if (job.is_new && !job.applied_at) pills.push(pill("good", "New", `Posted ${daysAgo(job.age_days)}`));
  if (!job.applied_at) for (const name of job.promoted) pills.push(pill("info", name, "A city or industry you asked to rank higher. It raises priority, not the score."));
  if (job.reposts) pills.push(pill(job.reposts > 1 ? "bad" : "warn", `Reposted ${job.reposts}×`, "The same job came back under a new listing, or after being taken down"));
  if (job.redates) pills.push(pill("warn", `Re-dated ${job.redates}×`, "The board moved this listing's posted date forward"));
  if (job.ghost_risk) pills.push(pill("bad", "Possible ghost", `${capitalized(job.ghost_reason)}. A prompt to look closer, not proof.`));
  if (job.unconfirmed && !job.applied_at) pills.push(pill("warn", "Listing not rechecked", "The last board check didn't see this listing: its board failed, left your watch list or didn't answer. It may be down."));
  if (job.may_be_repost && hints) pills.push(pill("muted", "May be a repost", "This Workday link ends in -1 or similar, which often means the requisition has more than one posting. A hint only."));
  return [...pills, ...judgedPills(job, hints)];
}

// Pay, rarity and asks nobody could meet: Pyrite's read of what the posting is worth, before you've sent it.
// `hints` adds the quietest of them, a wide pay range, which only the Prospects table and the job panel have room for.
function judgedPills(job, hints = true) {
  if (job.applied_at) return [];
  const pills = [];
  for (const sign of job.pay_signs || []) {
    if (sign.tone !== "muted" || hints) pills.push(pill(sign.tone, sign.label, sign.detail));
  }
  if (job.rare) pills.push(pill("info", "Rare near you", `${capitalized(job.rare_reason)}. There may not be another soon.`));
  if (job.turned_down) pills.push(pill("warn", "Turned you down before", `This employer turned you down ${job.turned_down_reason}. It has already said no to this resume once.`));
  const impossible = (job.skill_asks || []).filter((ask) => ask.impossible);
  if (impossible.length) {
    pills.push(pill("info", "Asks the impossible", `${impossible.map((ask) => ask.said).join("\n")}\n\nNot your gap: nobody has that much. Whoever screens it is looking for the skill.`));
  }
  return pills;
}

const FIT_TONE = { strong: "good", good: "good", stretch: "warn", skip: "bad" };
// The fit Claude gave a job, whose hint says what it means and then `why`, where the page doesn't show the reason (#572).
const fitPill = (job, why = "") => h("span", { class: `pill ${FIT_TONE[job.fit] || "muted"}`,
  "data-means": [(state.means || {})[job.fit], why].filter(Boolean).join("\n\n") || null }, job.fit === "skip" ? "Skip" : `${capitalized(job.fit)} fit`);
// How much of a fit reason a card's tooltip and the Closed table show. The job panel shows all of it.
const CARD_REASON = 300;
const TABLE_REASON = 160;
const NOT_SENT = ["new", "shortlisted", "needs_fix", "ready"];
// With its year when that isn't this one, as shortDate has it, so a day typed with the wrong year doesn't look right.
const dayName = (iso) => toDate(iso).toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric", year: toDate(iso).getFullYear() === new Date().getFullYear() ? undefined : "numeric" });

// A day gone by that the posting gives in words that may not be its closing date, as "accepted through" is.
const tookUntil = (job) => `The posting takes applications until ${dayName(job.deadline)}, and that has passed, so it may close any day. Check it's still up.`;

// The day after its closing date that a posting says it still takes applications until, beside the first, which is the one to go by.
const laterDay = (job) => (job.deadline_later ? ` It also says it takes applications until ${dayName(job.deadline_later)}.` : "");

// Both days once the first has gone by, and once the later one has too (deadline.both_gone).
const bothDaysGone = (job) => Boolean(job.deadline_later) && job.deadline_later_days < 0;
const bothDays = (job) => `The posting took applications until ${dayName(job.deadline)}, then until ${dayName(job.deadline_later)}, and both have passed.`;
const firstDayGone = (job) => `${job.deadline_put_off ? "its deadline was" : "it took applications at least until"} ${dayName(job.deadline)}, and it also says it takes applications until ${dayName(job.deadline_later)}`;

// What the next board check does about a firm closing date gone by: nothing while a board you watch still lists the job, as the
// server says (discover.kept_past), or passes on it.
const pastNext = (job) => (job.deadline_kept ? "You kept it anyway, so no board check passes on it."
  : job.kept_past || "The next board check passes on it for that. Undo the pass if it's still up.");

// When the posting stops taking applications. Only worth showing until you've sent one.
function deadlinePill(job) {
  const days = job.days_to_deadline;
  if (!NOT_SENT.includes(job.status)) return null;
  // No date read, though its words may give one (closehint.py).
  if (job.deadline_hint) return pill("warn", job.deadline_hint.short, job.deadline_hint.text);
  if (days === null || days === undefined) return null;
  const on = shortDate(job.deadline);
  if (bothDaysGone(job)) {
    const next = job.deadline_firm === false ? "No board check passes on it for that. Check it's still up." : pastNext(job);
    return pill("muted", `Deadline ${shortDate(job.deadline_later)} passed`, `${bothDays(job)} ${next}`);
  }
  if (days < 0 && job.deadline_later) return pill(job.decide_soon ? "warn" : "muted", "May close any day", `${capitalized(firstDayGone(job))}.`);
  if (days < 0 && job.deadline_unsure) return pill("muted", "May close any day", tookUntil(job));
  if (days < 0 && job.deadline_gone) {
    return pill("muted", `Deadline ${on} passed`, "The posting's stated deadline has passed. It gives no year, so no board check passes on it. Check it's still up.");
  }
  if (days < 0 && job.deadline_firm === false) {
    return pill(job.decide_soon ? "warn" : "muted", "May close any day", `It took applications at least until ${dayName(job.deadline)}. That's a floor, not a closing date, so it's still open, but not for long.`);
  }
  if (days < 0) return pill("muted", `Deadline ${on} passed`, `The posting's stated deadline has passed. ${pastNext(job)}`);
  // A floor to come, such as a priority date, isn't when it closes, so it isn't "Apply by" and never turns red.
  if (job.deadline_firm === false) {
    return pill(job.decide_soon ? "warn" : "muted", `Open until at least ${on}`,
      `It takes applications at least until ${dayName(job.deadline)}. That's a floor, not a closing date: it may stay open after it, so applying by then is safest.${laterDay(job)}`);
  }
  const label = days === 0 ? "Apply today" : days === 1 ? "Apply by tomorrow" : `Apply by ${on}`;
  // Red when it's urgent, amber while there's still time to tailor before it closes, which is when to decide.
  return pill(days <= 2 ? "bad" : job.decide_soon ? "warn" : "muted", label,
    `The posting gives ${dayName(job.deadline)} as its deadline.${laterDay(job)}${job.decide_soon ? " Decide now: tailor it or pass." : ""}`);
}

// Your limit on applications at one company, which doesn't count where they asked for more.
const sentLimit = (job) => (job.they_want ? "They're interested in you, so your limit doesn't count here." : `Your limit is ${job.company_limit} at a time.`);

// What you've already sent this employer, so a second listing of the same job or one application too many is caught before it goes out.
function historyPills(job) {
  if (job.applied_at) return [];
  const pills = [];
  const same = job.same_title_applied;
  if (same) pills.push(pill("bad", "Same title sent", `You applied for ${same.title} here on ${shortDate(appliedDay(same))}. This may be another listing of it.`));
  if (job.applied_here) {
    pills.push(pill(job.over_limit ? "warn" : "muted", `${job.applied_here} sent here`,
      `Applications already sent to ${job.company}. ${sentLimit(job)}`));
  }
  return pills;
}

// A thing to settle before applying, as its short label. The job's panel has the whole reason.
const blockerLabel = (job, blocker) => (job.blocker_labels || {})[blocker] || blocker;

// Where your dealbreakers are set, as a link for a sentence.
const toDealbreakers = (cls = "linkish") => h("button", { class: cls, type: "button", onclick: () => showTab("settings/dealbreakers") }, "Settings › Dealbreakers");

// Whether every dealbreaker a job has is a flag, which Before you apply quotes, so its box says both (#665).
const heldByFlags = (job) => (job.dealbreakers || []).length > 0 && job.dealbreakers.every((hit) => hit.rule === "flags");
const heldMeans = (job) => h("p", {}, `The daily run leaves it alone unless you press ${dealbreakerOverride(job)}. Change these in `, toDealbreakers(), ".");

// A job panel's word on its dealbreakers: which of yours it has, and what that means for it.
function dealbreakerBlock(job) {
  const hits = job.dealbreakers || [];
  if (!hits.length || heldByFlags(job)) return null;
  return h("div", { class: `callout${job.priority ? "" : " bad"}` },
    h("strong", {}, job.priority ? "Your pick overrides your dealbreakers" : "Held back by your dealbreakers"),
    h("ul", {}, hits.map((hit) => h("li", {}, hit.short || hit.label))),
    job.priority
      ? h("p", {}, "You picked it, so the daily run judges and tailors it anyway.")
      : heldMeans(job));
}

// The button that picks a job, which overrides its dealbreakers: a prospect's panel names it differently.
const dealbreakerOverride = (job) => (job.status === "new" ? "Tailor a resume next"
  : job.status === "needs_fix" && job.blocked_fix ? "Retry on the next run" : tailorFirstLabel(job));

// Your dealbreakers, on a job a run could still judge or write. Picking the job overrides them, which the pill says.
function dealbreakerPill(job) {
  const hits = job.dealbreakers || [];
  if (!hits.length) return null;
  const lines = hits.map((hit) => `- ${hit.label}`).join("\n");
  return job.priority
    ? pill("muted", "Dealbreaker overridden", `You picked it, which goes ahead of your dealbreakers:\n${lines}`)
    : pill("bad", "Dealbreaker", `Your dealbreakers keep the daily run from judging or tailoring it:\n${lines}\n\n${dealbreakerOverride(job)} overrides them.`);
}

// Red is for what Pyrite works out itself. What a draft's notes say to settle first is under Before you apply, not a tag
// here: nearly every draft has something, and which of it is serious is yours to say (#868).
const urgentPills = (job) => [deadlinePill(job), dealbreakerPill(job), ...historyPills(job)].filter(Boolean);

// What each number measures, said once for the card, its title and the job panel (#554).
const SCORE_MEANS = "Score: how well the posting matches what you asked for in Roles you want, out of 100.";
const FIT_MEANS = "Fit: Claude's read of your record against the posting.";
// The order to send is a ready draft's alone (#638).
const priorityMeans = (job) => "Priority: the Score plus or minus points for how new the posting is, being in your area, your preferred cities and industries, and what Pyrite reads in it, such as pay and reposts."
  + (job.status === "ready" ? ` Of the drafts ready to send, ${closeDeadline()} goes first, then the best fit, then the highest priority.` : "");

// A Priority's tooltip: what it is, its arithmetic, and what it decided in the order to send (#548).
const priorityTitle = (job) => [priorityMeans(job), [`Score ${job.score}`, ...(job.freshness_reasons || [])].join(" · "), job.send_why || ""]
  .filter(Boolean).join("\n\n");

// A posting you added yourself isn't a pick: only Tailor this one first makes one (#539). Said while it still waits for
// a run, where it decides the order, and not once a draft is written, where every card would carry it.
const ADDED_MEANS = "You added this posting yourself. A run judges it ahead of the boards' postings, and its Score, pay and "
  + "deadline don't hold it back. A stretch fit still goes after the better ones, and your dealbreakers still hold it back.";
const addedPill = (job) => (job.added && !job.priority && ["new", "shortlisted", "needs_fix"].includes(job.status)
  ? pill("muted", "Added by you", ADDED_MEANS) : null);

// The posting's own sentence behind a flag, quoted, or the place it gives for Outside your area. Nothing when it has none.
const OUTSIDE = "Outside your area";
const flagQuote = (job, flag) => ((job.flag_quotes || {})[flag] ? `The posting says: “${job.flag_quotes[flag]}”`
  : flag === OUTSIDE && job.location ? `The posting gives its place as “${clip(job.location, CARD_REASON)}”.` : undefined);

// A warning when it costs points or is a dealbreaker of yours, as the server says, or has no points to go by, as Outside
// your area. One that adds is good news, and one at 0 is grey: it says something and leaves what to make of it to you.
function flagTone(job, flag) {
  const points = (job.flag_points || {})[flag] ?? 1;
  return points > 0 || (job.flag_warns || []).includes(flag) ? "warn" : points < 0 ? "good" : "muted";
}
const flagPills = (job, flags = job.flags || []) => flags.map((flag) => pill(flagTone(job, flag), flag, flagQuote(job, flag)));
const outsidePills = (job) => flagPills(job, (job.flags || []).filter((flag) => flag === OUTSIDE));

// What happens next to a job under Being tailored, in To do's words (#575). It's said once on its card, the column
// counts its cards by it, and the stage's page goes by the same. A job past the next run's share waits for a later one,
// and all of them are only in line when a run writes none. In the order the column counts them.
const TAILOR_NEXT = ["Being rewritten", "Next run", "Later run", "In line", "Held by your limit", "Held back", "Left to you",
  "Stopped retrying", "Deadline passed"];
const TAILOR_SKIPPED = { dealbreaker: "Held back", edited: "Left to you", build: "Left to you", check: "In line", stuck: "Stopped retrying",
  expired: "Deadline passed", scam: "Held back" };
// What Tailor this one first is called on a job with no line to be first in: one your dealbreakers, its passed deadline
// or a scam's tells hold back, which it has written anyway. A panel's own record has no place in line, so it's read from the state's.
const inLine = (job) => state.jobs.find((j) => j.id === job.id) || job;
const tailorFirstLabel = (job) => (["dealbreaker", "expired", "scam"].includes(inLine(job).queue_skip) ? "Tailor it anyway" : "Tailor this one first");
// The first in line has nothing to go ahead of, so nothing offers to put it first.
const firstInLine = (job) => inLine(job).queue_place === 1;
function tailorNext(job) {
  if (refreshing(job)) return "Being rewritten";
  if (!job.queue_place) return TAILOR_SKIPPED[job.queue_skip] || "Left to you";
  if (runHeld("claude")) return "Held by your limit";
  const perDay = state.run ? state.run.tailor_per_day : 0;
  return !perDay ? "In line" : job.queue_place <= perDay ? "Next run" : "Later run";
}

// Next run 2 · Held back 1, each kept whole where the line wraps.
function tailorNextCounts(jobs) {
  const said = jobs.map(tailorNext);
  const counts = TAILOR_NEXT.map((next) => [next, said.filter((one) => one === next).length]).filter(([, count]) => count);
  return counts.map(([next, count], i) => [i ? " · " : "", h("span", { class: "nowrap" }, `${next} ${count}`)]);
}

// A step whose day has come. The one an interview left behind on an application still unanswered is a follow-up again.
const stepDuePill = (job) => (job.step_due
  ? pill("warn", job.next_action === "Follow up" || (job.chase === "due" && job.round_step) ? "Follow up" : "Next step due", job.next_action || null) : null);

// A card shows what you'd act on. Once a job is sent, its score, fit and listing history no longer matter, so only the exceptions stay.
function cardMeta(job) {
  const sent = !NOT_SENT.includes(job.status);
  const meta = [...urgentPills(job)];
  if (job.possible_reply) meta.push(pill("warn", "Possible reply"));
  if (job.scam_alert) meta.push(pill("bad", "Possible scam", scamSaid(job)));
  if (job.priority && !sent) meta.push(pill("info", "Your pick", "You asked for this one next"));
  else if (!sent && addedPill(job)) meta.push(addedPill(job));
  if (job.score && !sent) meta.push(h("span", { class: "score", title: SCORE_MEANS }, `Score ${job.score}`));
  // Send goes by fit, then Priority, so a draft in line names its Priority where it isn't the Score: otherwise a Score 70
  // card above a Score 75 one has no visible reason (#548).
  if (job.status === "ready" && job.send_place && Number.isFinite(job.rank) && job.rank !== job.score) {
    meta.push(h("span", { class: "score", title: priorityTitle(job) }, `Priority ${job.rank}`));
  }
  if (job.fit && !sent) meta.push(fitPill(job, clip(job.fit_reason, CARD_REASON)));
  if (job.refresh && job.refresh.state === "running") meta.push(pill("info", rewriteOf(job).running.replace("…", "")));
  if (job.prep && job.prep.state === "running") meta.push(pill("info", "Writing interview prep"));
  if (job.status === "needs_fix") meta.push(pill("bad", "Blocked"));
  if (job.status === "ready" && job.worth_a_look) meta.push(worthLookPill(job.worth_a_look));
  if (job.changed_since_check && job.changed_since_check.length) meta.push(pill("bad", "Changed since checked", job.changed_said));
  if (job.changed_after_sending && job.changed_after_sending.length) meta.push(pill("bad", "Changed after sending", `${noLongerMatch(job.changed_after_sending)} the sent copy`));
  if (job.posting_closed_at) meta.push(pill("bad", "Posting down"));
  const due = stepDuePill(job);
  if (due) meta.push(due);
  if (job.chase === "quiet") meta.push(pill("warn", "Gone quiet"));
  if (job.reached_out && sent) meta.push(pill("info", "Reached out"));
  if (job.days_since_applied !== null && job.status === "applied") meta.push(h("span", {}, `Applied ${daysAgo(job.days_since_applied)}`));
  if (job.location_kind === "local") meta.push(h("span", {}, job.miles !== null && job.miles !== undefined ? `Local, ${milesAway(job.miles)}` : "Local"));
  if (job.location_kind === "remote") meta.push(h("span", {}, remoteWhere(job)));
  meta.push(...flagPills(job));
  return [...meta, ...(sent ? [] : freshnessPills(job, false))];
}

// Sent jobs wait oldest first, since those are the next to need a follow-up. Ready drafts go in the order to send them,
// the server's send_place, as To do's Send items and the field report's "send first" do, with any whose posting came
// down after them. Everything else keeps the server's order.
const sendPlace = (job) => job.send_place || Number.MAX_SAFE_INTEGER;
const columnOrder = (col, jobs) => (col.statuses.includes("applied")
  ? [...jobs].sort((a, b) => (a.applied_at || "").localeCompare(b.applied_at || ""))
  : col.statuses.includes("ready") ? [...jobs].sort((a, b) => sendPlace(a) - sendPlace(b)) : jobs);

// A word in a sentence that does something here, as a link would.
const inWords = (text, onclick) => h("button", { class: "linkish", type: "button", onclick }, text);

function renderBoard() {
  if (!state.jobs.some((j) => COLUMNS.some((col) => col.statuses.includes(j.status))) && ((state.tasks || {}).tailor || {}).state !== "running") {
    fill($("board"), emptyState("pan", [`Nothing here ${state.jobs.some((j) => j.status !== "new") ? "now" : "yet"}. A job appears once Claude judges it a fit or you pick it on `,
      inWords("Prospects", () => showTab("radar")), "."]));
    return;
  }
  const batchWhy = tailorWhy();
  const batchHeld = batchWhy ? "" : runHeld("tailor");
  fill($("board"), COLUMNS.map((col) => {
    const jobs = columnOrder(col, state.jobs.filter((j) => col.statuses.includes(j.status)));
    const task = (state.tasks || {}).tailor;
    const busy = Boolean(task && task.state === "running");
    // An empty column shrinks to its heading, so the columns with work in them get the room.
    return h("div", { class: `column${jobs.length || busy ? "" : " empty"}`, "data-column": COLUMNS.indexOf(col) },
      h("h3", { tabindex: "-1" }, stageIcon(STAGE_ICONS[col.statuses[0]]), h("span", { class: "column-title" }, col.title),
        // Read as "Ready to send, 5", not "Ready to send5", now that a run's end can put focus here (#576).
        h("span", { class: "visually-hidden" }, ", "), h("span", { class: "column-count" }, jobs.length)),
      col.hint || (col.batch && jobs.length) ? h("div", { class: "column-hint" }, col.hint || tailorNextCounts(jobs)) : null,
      col.batch && (jobs.length || busy) ? h("div", { class: "row" }, h("button", {
        id: "run-tailor", class: "btn primary", type: "button", disabled: busy || Boolean(batchWhy),
        "aria-disabled": batchHeld && !busy ? "true" : null, title: batchWhy || batchHeld || `Have Claude write ${tailorNowSaid()}. Uses your Claude plan.`,
        onclick: () => startRun("tailor") }, busy ? RUNS.tailor.busy : `${RUNS.tailor.idle}${batchHeld ? LIMIT_REACHED : ""}`)) : null,
      h("div", { class: "cards" }, jobs.map((job) => h("button", { class: "card", type: "button", "data-id": job.id, onclick: () => {
        replyOpened = null;
        if (job.possible_reply) drawerTab = "overview";  // Where the mail its mark speaks of is, whichever tab was open last.
        openJob(job.id, jobs.map((j) => j.id));
      } },
        h("span", { class: "co clamp" }, job.company), h("span", { class: "ti clamp" }, job.title),
        col.batch ? h("span", { class: "next-up" }, tailorNext(job)) : null, h("span", { class: "meta" }, cardMeta(job))))));
  }));
}

// ---- Radar ----

const byDeadline = (job) => (job.days_to_deadline === null || job.days_to_deadline === undefined || job.days_to_deadline < 0 ? Infinity : job.days_to_deadline);
const RADAR_SORTS = {
  priority: (a, b) => b.rank - a.rank,
  deadline: (a, b) => byDeadline(a) - byDeadline(b) || b.rank - a.rank,
  newest: (a, b) => (a.age_days ?? Infinity) - (b.age_days ?? Infinity) || b.rank - a.rank,
  score: (a, b) => b.score - a.score || b.rank - a.rank,
  // Nearest first. A posting with no distance, such as a remote one, goes after every one with a distance.
  nearest: (a, b) => (a.miles ?? Infinity) - (b.miles ?? Infinity) || b.rank - a.rank,
};
const RADAR_SHOWS = {
  "": () => true,
  unseen: (j) => !j.seen,
  new: (j) => j.is_new,
  promoted: (j) => j.promoted.length,
  clean: (j) => !j.reposts && !j.redates,
  "no-ghost": (j) => !j.ghost_risk && !j.unconfirmed && !(j.scam_signs || []).length,
  // A pick overrides its dealbreakers, so it counts as without one.
  "no-dealbreaker": (j) => !(j.dealbreakers || []).length || Boolean(j.priority),
  dealbreaker: (j) => (j.dealbreakers || []).length && !j.priority,
  "no-text": (j) => j.judge_skip === "text" && Boolean(j.judge_said),
};

// What a job manages, by manages.py's word for it. A track is a subject, so it holds engineers and their managers alike.
const MANAGES = { own: "Individual contributor", people: "People manager", work: "Product or other manager" };
// Said under the track for a manager's job alone: most are an individual contributor's, and a line on every row says nothing.
const managesTag = (j) => (j.manages && j.manages !== "own" ? MANAGES[j.manages] : "");

// The Prospects filters every group shares, as you last used them, kept in this browser only. Each group's own limits
// are views/prospects.js's.
const RADAR_FILTERS = ["radar-track", "radar-manages", "radar-show", "radar-sort", "radar-hide-places"];
const RADAR_STORE = "pyrite.radar-filters";
// How many of each group All lists before a press shows the rest, so a long group doesn't bury the next.
const GROUP_SHOWN = 10;
// Whether the table lists the postings the limits hide, in place of the ones they let through. Never remembered.
let radarOut = false;

function restoreRadarFilters() {
  const saved = radarKept();
  for (const id of RADAR_FILTERS) {
    const value = saved[id];
    if (typeof value !== "string") continue;
    // The track list is built from the jobs, so it has no options until the first render, which picks this up.
    if (id === "radar-track") $(id).dataset.saved = value;
    else if ($(id).tagName !== "SELECT") $(id).value = value;
    else if ([...$(id).options].some((o) => o.value === value)) $(id).value = value;
  }
  restoreProspects();
}

// A figure as the Pay at least box takes it: "120k", "$120,000" or "1.2M", and a bare number under 1,000 as thousands,
// since nobody means a year's pay of $120. Null for an empty box and NaN for one that isn't a figure.
function payFigure(text) {
  const plain = text.replace(/[$€£,\s]/g, "");
  if (!plain) return null;
  const found = plain.match(/^(\d+(?:\.\d+)?)([kKmM]?)$/);
  if (!found) return NaN;
  const value = Number(found[1]) * ({ k: 1e3, m: 1e6 }[found[2].toLowerCase()] || 1);
  if (!value) return null;  // Nothing pays under nothing, so 0 sets no bar.
  return found[2] || value >= 1000 ? value : value * 1e3;
}

const asWhole = (text) => (text.trim() === "" || !Number.isFinite(Number(text)) ? null : Math.round(Number(text)));
// A remote job's place on a row, with the country its board files it under where it gives one, set off by a no-break space
// (score.with_country).
const remoteWhere = (job) => `Remote${(/\u00a0\([^()]+\)$/.exec(job.location || "") || [""])[0]}`;
// The places a posting lists, as shortPlace splits them.
const placesOf = (location) => (location || "").split(/\s*[|;]\s*/).filter(Boolean);
// A year's pay in the currency [pay] compares in, as $120k or €1.2M.
function briefPay(n) {
  const code = state.pay_currency || "USD";
  const sign = { USD: "$", EUR: "€", GBP: "£" }[code] || `${code} `;
  return n >= 1e6 ? `${sign}${+(n / 1e6).toFixed(1)}M` : `${sign}${+(n / 1e3).toFixed(1)}k`;
}

// A place's name as it's compared, the same as normalize() in nearby.py: plain letters in lower case, with St., Ft. and
// Mt. written one way.
const placeKey = (name) => name.normalize("NFKD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/[.'’`]/g, "")
  .replace(/[^\p{L}\p{N}]+/gu, " ").trim().replace(/\bsaint\b/g, "st").replace(/\bft\b/g, "fort").replace(/\bmt\b/g, "mount");

// A state's letters, from them or its name, or undefined for any other place.
function stateLetters(name) {
  const plain = placeKey(name).replace(/ state$/, "");
  return Object.keys(state.states).find((code) => code.toLowerCase() === plain || state.states[code].toLowerCase() === plain);
}

// The places Hide places names, each with what it's read as: a state, by its name or its letters; a town in the state
// that follows it; or any other words. `name` is that reading, so the line on what's hidden says what is.
function hiddenPlaces(text) {
  if (!state.states) return [];  // A page newer than its server, until that restarts. Nothing is hidden, or said to be.
  const found = [];
  const town = (name, at) => found.push({ name: `${name} (${at})`, state: at, town: placeKey(name) });
  for (const group of text.split(/[;\n&]|\s(?:or|and)\s/i)) {
    const typed = group.split(",").map((name) => name.trim().replace(/^state of\s+/i, "")).filter(placeKey);
    for (let i = 0; i < typed.length; i += 1) {
      const at = stateLetters(typed[i]);
      const next = typed[i + 1] && stateLetters(typed[i + 1]);
      const code = next && placeKey(typed[i + 1]).replace(" ", "").length === 2;
      // "Austin TX", "Austin Texas" and "Austin (TX)": the town, then its state, with no comma between. In small
      // letters, "in", "or" and the like are more often words. "Port Washington" and "New Mexico" are names of their own.
      const [, before, after] = [/^(.*\S)\s*\((\w\w)\)$/, /^(.*\S)\s+(\S+\s\S+)$/, /^(.*\S)\s+(\S+)$/]
        .map((ends) => typed[i].match(ends)).find((ends) => ends && stateLetters(ends[2])) || [];
      const spelled = after && !/^(in|or|me|hi|ok)$/.test(after) && /[\p{L}.]$/u.test(before)
        && !/^(port|fort|mount|lake|new|north|south|east|west|remote|usa?)$/i.test(before);
      if (/^(nyc|new york city)$/.test(placeKey(typed[i]))) {
        town("New York", "NY");
        if (next === "NY") i += 1;
      } else if (next && placeKey(typed[i]).length > 2 && !/^(remote|canada|mexico|usa|united states)$/i.test(typed[i])
        // New York, NY and Washington, DC are towns, where "Texas, WI" is two states.
        && (!at || at === next || next === "DC") && (code || at || !townElsewhere(typed[i], next))) {
        town(typed[i], next);
        i += 1;
      } else if (at) {
        const called = state.states[at];
        found.push({ name: ["NY", "WA"].includes(at) ? `${called} state` : called, state: at });
      } else if (spelled) town(before, stateLetters(after));
      else found.push({ name: typed[i], words: typed[i] });
    }
  }
  return found;
}

// Whether your postings know a town, but only in other states: "Seattle, Texas" is then two places you hide, where
// "Burlington, Vermont" is one.
function townElsewhere(name, code) {
  const key = placeKey(name);
  const known = new Set(state.jobs.flatMap((job) => job.places || []).filter((place) => place.town && place.town.includes(key)).map((place) => place.state));
  return known.size > 0 && !known.has(code);
}

// Whether a place you hide covers one a posting lists. Two letters, as in ON, count only in capitals, since "on" is a word.
function hides(each, place) {
  if (each.words) {
    const short = /^\p{L}{2}$/u.test(each.words);
    return short ? new RegExp(`(?<![\\p{L}\\p{N}])${each.words.toUpperCase()}(?![\\p{L}\\p{N}])`, "u").test(place.text)
      : ` ${placeKey(place.text)} `.includes(` ${placeKey(each.words)} `);
  }
  // A town and a code read as a country's, as you typed it: "Berlin, DE".
  if (!place.state) return Boolean(each.town) && placeKey(place.text) === `${each.town} ${each.state.toLowerCase()}`;
  return place.state === each.state && (!each.town
    || place.town.includes(each.town));
}

// Each limit that hides a posting, as a short label and the sentence its tooltip gives. None when it clears them all.
function limitReasons(job, limits) {
  const why = [];
  if (limits.score !== null && (job.score || 0) < limits.score) {
    why.push({ label: `Score under ${limits.score}`, detail: `Its score is ${job.score || 0}, under the ${limits.score} you set.` });
  }
  if (limits.priority !== null && job.rank < limits.priority) {
    why.push({ label: `Priority under ${limits.priority}`, detail: `Its priority is ${job.rank}, under the ${limits.priority} you set.` });
  }
  // Only a range in the currency [pay] compares in. One in another currency, or none at all, says nothing about this.
  if (limits.pay !== null && job.pay_high && job.pay_currency === state.pay_currency && job.pay_high < limits.pay) {
    why.push({ label: `Pay under ${briefPay(limits.pay)}`,
      detail: `Even the top of its range, ${briefPay(job.pay_high)} a year, is under the ${briefPay(limits.pay)} you set.` });
  }
  // Only a posting measured within the miles you set stays. A remote one, or a place Pyrite couldn't find, has no distance.
  if (limits.miles !== null && !(job.miles !== null && job.miles !== undefined && job.miles <= limits.miles)) {
    const far = job.miles !== null && job.miles !== undefined;
    why.push({ label: far ? `${milesAway(job.miles)} away` : job.location_kind === "remote" ? "Remote" : "Distance unknown",
      detail: far ? `The nearest place it lists is ${milesAway(job.miles)} from home, past the ${limits.miles} you set.`
        : job.location_kind === "remote" ? "A remote role names no place to measure from home."
          : "None of the places it lists is one Pyrite could find on the Census list, or no home is set under Where you'll work." });
  }
  // Every place it lists has to be one you hide. One in no state you named keeps it on show.
  const places = limits.places.length ? job.places || [] : [];
  const hits = places.map((place) => limits.places.find((each) => hides(each, place)));
  if (places.length && hits.every(Boolean)) {
    const names = [...new Set(hits.map((each) => each.name))];
    why.push({ label: `In ${listed(names)}`, detail: `Every place it lists is one you hide: ${[...new Set(places.map((place) => place.text))].join("; ")}.` });
  }
  if (limits.close) why.push(...moveReasons(job));
  return why;
}

// Clear takes off what the fold holds: the limits of the group on show, the places you hide and, on a phone, the rest.
function clearRadarLimits() {
  const boxes = [...(radarNarrow.matches ? RADAR_PICKS : []), "radar-hide-places"];
  boxes.forEach((id) => { $(id).value = ""; });
  const change = Object.fromEntries(boxes.map((id) => [id, ""]));
  if (prospectGroup) {
    groupLimits[prospectGroup] = {};
    change.limits = { ...limitsKept(radarKept()), [prospectGroup]: {} };
  }
  if (prospectGroup === "elsewhere") change.closeOnly = closeOnly = false;
  radarOut = false;
  radarKeep(change);
  fillLimitBoxes();
  renderRadar();
}

function showFilteredOut(on) {
  radarOut = on;
  renderRadar();
}

// The filters that leave postings out, with the word the count line uses for each. Sorting hides nothing.
const RADAR_NARROWING = [["radar-search", "search"], ["radar-track", "role type"], ["radar-manages", "IC or manager"], ["radar-show", "listing"]];

// On a phone the filters are one fold beside Sort, with the filters by role type, IC or manager and listing and the line on
// Priority in it too, so the first job isn't two-thirds of a screen down (#691). Moved rather than drawn twice, so each
// box keeps its value and what listens to it.
const RADAR_PICKS = ["radar-track", "radar-manages", "radar-show"];
// A short window, such as a laptop's at 200% zoom or a phone on its side, is the same. style.css has this query too.
const radarNarrow = matchMedia("(max-width: 640px), (max-height: 480px) and (max-width: 1000px)");
function placeRadarFilters() {
  const narrow = radarNarrow.matches;
  const bar = document.querySelector("#view-radar .filters");
  const fold = $("radar-limits");
  const held = bar.contains(document.activeElement) || fold.contains(document.activeElement) ? document.activeElement : null;
  $("radar-picks").hidden = !narrow;
  // The group's name and count need the room there more than "Sort" does, which the box's own name says.
  [...$("radar-sort").options].forEach((one) => { one.textContent = one.textContent.replace(/^(Sort b|B)y /, narrow ? "By " : "Sort by "); });
  nameClear();
  if (narrow) {
    $("radar-picks").append(...RADAR_PICKS.map($));
    bar.insertBefore(fold, $("radar-count"));
  } else {
    RADAR_PICKS.forEach((id) => bar.insertBefore($(id), $("radar-sort")));
    bar.after(fold);
  }
  // Moving a box drops focus from it, so zooming in or turning a phone would lose your place in the filters.
  // One that's now in a shut fold hands it to the fold's own line.
  if (held) (held.checkVisibility() ? held : fold.querySelector("summary")).focus({ preventScroll: true });
}

function showAllProspects() {
  RADAR_NARROWING.forEach(([id]) => { $(id).value = ""; });
  radarKeep(Object.fromEntries(RADAR_NARROWING.map(([id]) => [id, ""])));
  renderRadar();
}

// Prospects on the postings a To do item counts, in whichever group each is. Your own filters and limits are set aside
// rather than overwritten, so every one it counts is listed, and Back to your filters has them as they were.
function showProspects(show) {
  if (prospectsAside === null) prospectsAside = $("radar-search").value;
  [...RADAR_NARROWING.map(([id]) => id), "radar-hide-places"].forEach((id) => { $(id).value = ""; });
  $("radar-show").value = show;
  prospectGroup = "";
  groupLimits = noLimits();
  radarOut = false;
  prospectsOn = "list";
  fillLimitBoxes();
  renderRadar();
  showTab("radar", true);
}

function backToYourFilters() {
  [...RADAR_NARROWING.map(([id]) => id), "radar-hide-places"].forEach((id) => { $(id).value = ""; });
  $("radar-search").value = prospectsAside || "";
  radarOut = false;
  restoreRadarFilters();
  renderRadar();
}

// What Prospects says with nothing to list: that there's nothing yet and what fills it, that you've been through them
// all, or that what you've set hides them (#634).
function noProspects(prospects, out) {
  if (prospects.length) return out.length ? "Your filters hide every posting here." : "No prospects match.";
  if (state.jobs.length) {
    // The groups and their filters go with the last prospect, so this says where they went and what the map still has.
    const held = state.jobs.filter((job) => IN_HAND.includes(job.status)).length;
    return [`No postings left to look at. ${watchesBoards() ? "The next board check adds any new ones. They" : "New ones"} come in groups by place, each with filters of its own.`,
      ...(held && prospectsOn === "list" ? [" ", inWords("The map", () => prospectView("map")), ` shows ${held === 1 ? "the one" : `the ${held}`} you have in hand.`] : [])];
  }
  return ["No postings yet. ", inWords("Add one", () => $("add-open").click()), ", or ",
    inWords("choose companies", () => showTab("profile/companies")), " to watch and check their boards."];
}

const OTHER_TITLES = "Other titles near you";  // score.OTHER_TRACK.

function renderRadar() {
  // One you added whose title is under none of your role types has "Added by you" in its place (score.ADDED_TRACK), which is none to pick.
  // The one for titles no role type of yours takes goes after those that are yours.
  const tracks = [...new Set(state.jobs.map((j) => j.track).filter((name) => name && name !== "Added by you"))]
    .sort((a, b) => (a === OTHER_TITLES) - (b === OTHER_TITLES) || a.localeCompare(b));
  const trackSel = $("radar-track");
  const picked = trackSel.value || trackSel.dataset.saved || "";
  delete trackSel.dataset.saved;
  fill(trackSel, h("option", { value: "" }, "Any role type"), tracks.map((t) => h("option", { value: t }, t)));
  trackSel.value = tracks.includes(picked) ? picked : "";

  const query = searchText($("radar-search").value.trim());
  const manages = $("radar-manages").value;
  const prospects = state.jobs.filter((j) => j.status === "new");
  // The filters every group shares. Each group's own limits then split what they leave into what it lists and what it hides.
  const keeps = (j) => (!query || searchText(`${j.company} ${j.title} ${j.location || ""}`).includes(query))
    && (!trackSel.value || j.track === trackSel.value)
    && (!manages || j.manages === manages)
    && RADAR_SHOWS[$("radar-show").value](j);
  const places = hiddenPlaces($("radar-hide-places").value);
  const groups = prospectGroups(prospects, keeps, places, RADAR_SORTS[$("radar-sort").value]);
  const onShow = groups.filter((group) => !prospectGroup || group.id === prospectGroup);
  const all = (part) => onShow.flatMap((group) => group[part]);
  if (!all("out").length) radarOut = false;
  // With one group alone there's nothing to tell apart, so it has no heading, and nothing to hold back for, unless it has a
  // limit on, which its heading says.
  const some = groups.filter((group) => group.all.length);
  const headed = !prospectGroup && (some.length > 1 || some.some(limitsOn));
  const capped = some.length > 1 && !prospectGroup && !query && prospectsAside === null && !radarOut;
  const drawn = onShow.map((group) => {
    const rows = radarOut ? group.out : group.rows;
    return { group, rows, shown: rows.slice(0, capped && rows.length > GROUP_SHOWN + 2 ? GROUP_SHOWN : 300) };
  });
  const rows = drawn.flatMap((part) => part.rows);
  const ids = drawn.flatMap((part) => part.shown.map((j) => j.id));
  const why = new Map(onShow.flatMap((group) => [...group.why]));
  const mine = all("all");
  const unseen = mine.filter((j) => !j.seen).length;
  renderGroups(groups);
  renderInHand();
  // A remembered filter outlives the visit that set it, so the count says when one is hiding postings, and which.
  const narrowing = RADAR_NARROWING.filter(([id]) => $(id).value.trim());
  RADAR_NARROWING.forEach(([id]) => $(id).classList.toggle("filtered", Boolean($(id).value.trim())));
  [...GROUP_LIMITS, "radar-hide-places"].forEach((id) => $(id).classList.toggle("filtered", Boolean($(id).value.trim())));
  $("radar-pay-error").textContent = Number.isNaN(payFigure($("radar-min-pay").value)) ? "Pay at least takes a figure, such as 120k or 120,000." : "";
  // A filter that's folded away, or a group's own, is a chip beside the count, with a press to take it off.
  const folded = radarNarrow.matches ? RADAR_PICKS.filter((id) => $(id).value) : [];
  const clearBox = (id) => () => { $(id).value = ""; radarKeep({ [id]: "" }); renderRadar(); };
  const chips = [...(prospectGroup ? limitChips(onShow[0]) : []),
    ...(places.length ? [chip(`Hiding ${listed(places.map((p) => p.name))}`, clearBox("radar-hide-places"))] : []),
    ...folded.map((id) => chip($(id).selectedOptions[0].textContent, clearBox(id)))];
  $("radar-limits").classList.toggle("filtered", chips.length > 0);
  // Beside Sort on a phone there's room for how many are set.
  $("radar-limits-on").textContent = radarNarrow.matches && chips.length ? ` (${chips.length})` : "";
  const total = rows.length < mine.length ? `${rows.length} of ${plural(mine.length, "posting")}` : plural(rows.length, "posting");
  const cut = !capped && ids.length < rows.length;
  const count = cut ? `Showing ${ids.length} of ${plural(rows.length, "posting")}` : total;
  const by = narrowing.length ? `, filtered by ${listed(narrowing.map(([, name]) => name))}` : "";
  const small = (label, onclick) => h("button", { class: "btn small", type: "button", onclick }, label);
  const showAll = narrowing.length ? [" ", small("Show all", showAllProspects)] : [];
  const back = prospectsAside !== null ? [" ", small("Back to your filters", backToYourFilters)] : [];
  const out = all("out").length;
  if (radarOut) {
    fill($("radar-count"), `${count}${by}, hidden by your filters.`, " ", small("Back to the rest", () => showFilteredOut(false)), showAll, back, chips);
  } else {
    fill($("radar-count"), `${count}${by}.${out ? ` ${out} more filtered out.` : ""}${unseen ? ` ${unseen} not looked at yet.` : ""}`,
      out ? [" ", small("Show the filtered out", () => showFilteredOut(true))] : [], showAll, back, chips);
  }
  // Tailor and Pass act straight from the row, so a quick no never needs the panel.
  const quick = (j, label, action, cls) => h("button", { class: cls, type: "button",
    onclick: (e) => {
      e.stopPropagation();
      const button = e.currentTarget;
      button.disabled = true;
      triage(j, action, false).finally(() => { button.disabled = false; });
    } }, label);
  // What hid it comes first, since that's what the filtered-out list is for.
  const signals = (j, cls) => h("span", { class: cls }, why.get(j.id).map((w) => pill("warn", w.label, w.detail)), urgentPills(j),
    // Its group says it's outside your area, so a mark for that would only say it twice.
    flagPills(j, (j.flags || []).filter((flag) => flag !== OUTSIDE || (!headed && !prospectGroup))), freshnessPills(j));
  // Ticks outlive a redraw, but only for postings still in the list on show.
  [...radarTicked].forEach((id) => { if (!ids.includes(id)) radarTicked.delete(id); });
  const tickAll = h("input", { type: "checkbox", "aria-label": "Select all postings on show" });
  tickAll.checked = ids.length > 0 && ids.every((id) => radarTicked.has(id));
  tickAll.indeterminate = !tickAll.checked && ids.some((id) => radarTicked.has(id));
  tickAll.addEventListener("change", () => {
    ids.forEach((id) => (tickAll.checked ? radarTicked.add(id) : radarTicked.delete(id)));
    renderRadar();
    $("radar").querySelector("thead th.tick input").focus();
  });
  const tick = (j) => {
    const box = h("input", { type: "checkbox", "aria-label": `Tick ${j.company}: ${j.title}` });
    box.checked = radarTicked.has(j.id);
    box.addEventListener("click", (e) => e.stopPropagation());
    box.addEventListener("change", () => {
      if (box.checked) radarTicked.add(j.id);
      else radarTicked.delete(j.id);
      renderRadar();
      // The table is drawn anew, so focus goes to the same tick in it, letting the keyboard tick one after another.
      const again = $("radar").querySelector(`tr[data-id="${j.id}"] td.tick input`);
      if (again) again.focus();
    });
    return h("td", { class: "tick", onclick: (e) => e.stopPropagation() }, box);
  };
  const row = (j) => {
    const posted = daysAgo(j.age_days);
    // One you added with no date of its own says the day you added it, marked as that, not the employer's (#539).
    const added = !posted && j.added && j.first_seen ? `Added ${shortDate(j.first_seen)}` : "";
    const postedOn = added ? "The day you added it. The posting's own date isn't known." : shortDate(j.first_posted_at || j.posted_at);
    return h("tr", { "data-id": j.id, class: j.seen ? "" : "unseen", onclick: () => openJob(j.id, ids, true) },
      tick(j),
      h("td", { class: "num" }, j.rank),
      h("td", { class: "num muted" }, j.score),
      h("td", {}, clamped(j.company)),
      // In a narrow frame the role type, the signals and the age fold in under the title, so the pinned buttons never
      // cover them. Only one copy of each shows at a time.
      h("td", {}, h("button", { class: "linkish clamp", type: "button", title: j.title }, j.title),
        j.seen ? null : h("span", { class: "visually-hidden" }, "Not opened yet"),
        moveLine(j),
        h("span", { class: "fold-track muted" }, [j.track, managesTag(j)].filter(Boolean).join(" · ")),
        h("span", { class: "fold-posted muted", title: postedOn }, posted ? `Posted ${posted}` : added || "Posting date unknown"),
        signals(j, "signals fold-signals")),
      h("td", {}, h("span", { class: "place", title: j.location || "" }, rowPlace(j)), milesTag(j)),
      h("td", { class: "col-track" }, j.track, managesTag(j) ? h("small", { class: "manages muted" }, managesTag(j)) : null),
      payCell(j.comp, j.pay_home),
      h("td", { class: "col-posted nowrap", title: postedOn }, posted || added || "Unknown"),
      h("td", { class: "col-signals" }, signals(j, "signals")),
      h("td", { class: "row-actions" }, quick(j, "Tailor", "tailor_next", "btn small"), quick(j, "Pass", "pass", "btn small")));
  };
  const across = 11;  // Columns, for a row that says something of the whole list.
  // A group in All with nothing to list keeps its heading while its own filters are why, so nothing is hidden unsaid.
  const bodies = drawn.filter(({ group, shown }) => shown.length || (headed && group.out.length && !radarOut)).map(({ group, rows: whole, shown }) => h("tbody", {},
    headed ? groupHead(group, across) : null,
    shown.map(row),
    headed && !shown.length ? h("tr", { class: "place-none" }, h("td", { colspan: across, class: "muted" }, groupEmpty(group))) : null,
    headed && shown.length < whole.length ? h("tr", { class: "place-more" }, h("td", { colspan: across },
      small(`Show all ${whole.length} ${group.more}`, () => pickGroup(group.id)))) : null));
  renderRadarBulk();
  fill($("radar"),
    h("thead", {}, h("tr", {},
      h("th", { class: "tick" }, h("label", {}, tickAll, h("span", {}, "Select all"))),
      h("th", { class: "num", title: "Score plus points for a recent posting, for one in your area, for a preferred city or industry and for a company either of you is interested in, minus a penalty for each repost" }, "Priority"),
      h("th", { class: "num", title: SCORE_MEANS }, "Score"),
      ["Company", "Title", "Location"].map((c) => h("th", {}, c)),
      // As wide as the names under it, on two lines over short ones, so the heading never folds the column sooner.
      h("th", { class: "col-track" }, h("span", { style: "display: block; width: min-content; min-width: 100%; white-space: normal" }, "Role type")),
      h("th", {}, "Pay"),
      h("th", { class: "col-posted" }, "Posted"),
      h("th", { class: "col-signals" }, "Signals"),
      h("th", {}, h("span", { class: "visually-hidden" }, "Actions")))),
    bodies.length ? bodies : h("tbody", {}, h("tr", {}, emptyState("pan",
      prospects.length && prospectGroup ? groupEmpty(onShow[0]) : noProspects(prospects, all("out")), "td", { colspan: across }))));
  const none = !prospects.length;
  document.querySelectorAll("#view-radar :is(.filters, .radar-limits, thead, #radar-groups)").forEach((el) => { el.hidden = none; });
  // The jobs in hand on the map go by the same search, role type and IC or manager. The listing filter is of prospects alone.
  renderProspectMap(groups, why, (j) => (!query || searchText(`${j.company} ${j.title} ${j.location || ""}`).includes(query))
    && (!trackSel.value || j.track === trackSel.value) && (!manages || j.manages === manages));
  fitRadar();
}

// ---- Many prospects at once ----

// The postings ticked on Prospects. Pass and Tailor above the table act on all of them, with one Undo for the lot.
const radarTicked = new Set();

function renderRadarBulk() {
  const bar = $("radar-bulk");
  const count = radarTicked.size;
  bar.hidden = count === 0;
  if (!count) return;
  const go = (label, action) => h("button", { class: "btn small", type: "button", onclick: (e) => manyAtOnce(action, [...radarTicked], e.currentTarget) }, label);
  fill(bar, h("strong", {}, `${plural(count, "posting")} ticked`), go("Tailor these next", "tailor"), go("Pass on these", "pass"),
    h("button", { class: "btn small", type: "button", onclick: () => { radarTicked.clear(); renderRadar(); } }, "Clear ticks"));
}

const SKIPPED_WHY = (skipped) => (skipped.length ? ` ${skipped.length} skipped, since ${skipped[0].why}.` : "");

// Pass or Tailor on many jobs, by number or by employer, then one Undo puts every one of them back.
async function manyAtOnce(action, ids, button, company = "") {
  if (button) button.disabled = true;
  let result;
  try {
    result = await api("/api/jobs/bulk", company ? { action, company } : { action, ids });
  } catch (err) {
    toast(err.message);
    if (button) button.disabled = false;
    return;
  }
  const { done, skipped } = result;
  done.forEach((id) => radarTicked.delete(id));
  const what = action === "pass" ? `Passed on ${plural(done.length, "posting")}` : `${plural(done.length, "posting")} queued for tailoring`;
  toast(`${what}${company ? ` from ${company}` : ""}.${SKIPPED_WHY(skipped)}`, done.length ? () => api("/api/jobs/bulk", { action: "undo", ids: done }) : null);
  await refresh();
  if (openJobId && done.includes(openJobId)) await openJob(openJobId);
}

// Every prospect and unready draft from the job's employer as Companies lists it, for Pass on all of them. A name with no
// letters or digits is on no list, so it's matched as it is.
const fromEmployer = (job) => state.jobs.filter((j) => (job.employer ? j.company_key === job.employer.key : j.company === job.company)
  && ["new", "shortlisted", "needs_fix"].includes(j.status) && !j.applied_at);

// A box you type in, where Escape belongs to the box and not to the panel around it.
const editsText = (el) => Boolean(el && el.matches && (el.isContentEditable
  || el.matches("textarea, select, input:not([type=checkbox]):not([type=radio]):not([type=button]):not([type=submit]):not([type=reset])")));

function passEmployerButton(job) {
  // Only with another of theirs to pass on: for the employer's only posting, Pass does the same.
  const count = fromEmployer(job).length;
  if (!fromEmployer(job).some((j) => j.id !== job.id) || job.applied_at) return null;
  return h("button", { class: "btn", type: "button", title: "For an employer you've ruled out",
    onclick: () => {
      const question = `Pass on ${count === 1 ? "the 1 posting" : `all ${count} postings`} from ${job.company} that you haven't sent or got ready?\n\n`
        + "To keep the daily run off their new postings too, add them to Employers under Settings › Dealbreakers.";
      if (window.confirm(question)) manyAtOnce("pass", [], null, job.company);
    } }, count === 1 ? `Pass on ${job.company}` : `Pass on all ${count} from ${job.company}`);
}

// Tailor and Pass are pinned to the frame's right edge, so a table too wide for its frame would run its last columns
// under them. Instead it folds columns in under each title, Role type first, then Signals, then Posted, until it fits. Role type
// folds as well when a title is squeezed to three lines. It measures rather than going by the window's width, since the fonts on hand and the postings decide what fits. Past
// the last fold, and always on a phone, each row is a block instead, with nothing beside it to scroll to (#633, #889).
const RADAR_FOLDS = ["track-folded", "signals-folded", "posted-folded"];
const RADAR_TITLE = 220;  // Pixels. Any narrower and a title of three lines, where it may be cut off, is worth folding Role type for.
const RADAR_BLOCKS = "blocks";
const radarPhone = matchMedia("(max-width: 640px)");
function fitRadar() {
  const table = $("radar");
  const frame = table.parentElement;
  table.classList.toggle(RADAR_BLOCKS, radarPhone.matches);
  if (radarPhone.matches) return void table.classList.remove(...RADAR_FOLDS);
  if (!frame.clientWidth) return;  // Hidden, so fitted once it's shown.
  table.classList.remove(...RADAR_FOLDS);
  // The table fits by squeezing the title first, the one column a posting is picked by. Only Role type gives way to that:
  // the marks and the date under a title would make its row taller than the wrapping did.
  const titles = [...table.querySelectorAll("td:nth-child(5) .linkish")];
  const room = titles.length ? titles[0].parentElement.clientWidth : 0;
  if (room > 0 && room < RADAR_TITLE && titles.some((title) => title.clientHeight > 50)) table.classList.add(RADAR_FOLDS[0]);
  for (const fold of RADAR_FOLDS) {
    if (frame.scrollWidth <= frame.clientWidth) return;
    table.classList.add(fold);
  }
  if (frame.scrollWidth <= frame.clientWidth) return;
  table.classList.remove(...RADAR_FOLDS);
  table.classList.add(RADAR_BLOCKS);
}

// Compact where it can be read, and as the posting wrote it in the tooltip either way.
function payCell(comp, home = null) {
  const pay = shortPay(comp);
  return h("td", { class: pay !== (comp || "").trim() ? "pay nowrap" : "pay", title: comp || null }, pay, payHome(home));
}

// What a far job's pay is worth where you live (relocate.pay_at_home), under the pay as posted and never in its place.
function payHome(home) {
  if (!home) return null;
  return h("small", { class: "pay-home muted", title: "The pay where you live that would leave you as well off, after both places' taxes and prices. Moving for it, on the job's Posting tab, has how it's worked out." }, payWorth(home));
}

function payWorth(home) {
  const k = (n) => `$${Math.round(n / 1000)}k`;
  return `${home.up_to ? "Up to " : ""}${home.high > home.low ? `${k(home.low)}–` : ""}${k(home.high)} at home${home.place ? `, if it's in ${home.place}` : ""}`;
}

// Miles as the crow flies, whole above 10 and to a tenth below, since "3.4 mi" helps and "43.4 mi" doesn't.
const milesAway = (n) => `${n >= 10 ? Math.round(n) : n.toFixed(1).replace(/\.0$/, "")} mi`;
// How far the nearest place a posting lists is from home, beside its place, once home is set.
function milesTag(job) {
  if (job.miles === null || job.miles === undefined) return null;
  return h("span", { class: "miles muted", title: "From home to the nearest place it lists, in a straight line, by the Census Bureau's list of places" },
    ` · ${milesAway(job.miles)}`);
}

// A posting can list dozens of places. Show the first few and keep the rest in the tooltip. `near` is the one that makes
// the job local (score.near_place), which comes first, since the others are no reason to look at it.
function shortPlace(location, near = "") {
  if (!location) return "Not stated";
  const listed = placesOf(location);
  const places = [...new Set(listed.includes(near) ? [near, ...listed] : listed)];
  if (places.length <= 3) return places.join(" | ");
  return `${places.slice(0, 3).join(" | ")} and ${places.length - 3} more`;
}

// A prospect's place on its row. One that lists more than three, however its board sets them apart, has the nearest first
// (mapped.nearest_first), then how many more.
function rowPlace(job) {
  // One town may be written several ways in one posting, and is one place.
  const written = new Map();
  for (const place of job.places || []) {
    const key = place.town && place.town.length ? `${place.town[place.town.length - 1]}|${place.state}` : place.text;
    if (!written.has(key)) written.set(key, place.text.replace(/^any of:\s*/i, ""));
  }
  const places = [...written.values()];
  if (places.length <= 3) return shortPlace(job.location, job.near_place);
  return `${places.slice(0, 3).join(" | ")} and ${places.length - 3} more`;
}

const CLOSED_LABELS = { accepted: "Accepted", rejected: "Rejected", ghosted: "Ghosted", withdrawn: "Withdrew", passed: "Passed", closed: "Posting closed" };

// Why a job closed, as noted when it did. A pass with no note of its own falls back to the fit reason, which is often why.
const closingNote = (job) => job.closing_note || (job.status === "passed" ? job.fit_reason || "" : "");

// The day a job closed. An earlier application added with its outcome has only the day it was sent on record, and its
// closing is stamped with that, so then it isn't known (interviews.closing_known).
const closedOn = (job) => (job.closed_out_at && job.closed_out_at === job.applied_at ? "" : shortDate(jobDay(job, job.closed_out_at || job.status_changed_at)));

function renderArchive() {
  const all = state.jobs.filter((j) => CLOSED_LABELS[j.status]);
  const outcome = $("archive-outcome").value;
  const query = searchText($("archive-search").value.trim());
  // What your filters left out isn't something you passed on, so each is an outcome of its own (#815). One that came with
  // encouragement is a rejection too, so it's under both.
  const rows = all.filter((j) => (!outcome || (outcome === "encouraged" ? j.encouraged && j.status === "rejected" : (j.left_out ? "left_out" : j.status) === outcome))
    && (!query || searchText(`${j.company} ${j.title} ${closingNote(j)} ${jobOutcome(j)}`).includes(query)))
    .sort((a, b) => (b.closed_out_at || b.status_changed_at || "").localeCompare(a.closed_out_at || a.status_changed_at || ""));
  const ids = rows.map((j) => j.id);
  $("archive-count").textContent = rows.length < all.length ? `${rows.length} of ${plural(all.length, "job")}.` : `${plural(all.length, "job")}.`;
  fill($("archive"),
    h("thead", {}, h("tr", {}, ["Outcome", "Company", "Title", "Applied", "Closed", "Note"].map((c) => h("th", {}, c)))),
    h("tbody", {}, rows.length ? rows.map((j) => {
      const note = closingNote(j);
      return h("tr", { "data-id": j.id, onclick: () => openJob(j.id, ids) },
        h("td", { class: "nowrap" }, jobOutcome(j)), h("td", {}, clamped(j.company)),
        h("td", {}, h("button", { class: "linkish clamp", type: "button" }, j.title)),
        h("td", { class: "nowrap" }, j.applied_at ? shortDate(appliedDay(j)) : "No"),
        h("td", { class: "nowrap" }, closedOn(j) || "Not known"),
        h("td", { title: note.length > TABLE_REASON ? note : null }, clip(note, TABLE_REASON)));
    })
      : h("tr", {}, emptyState("tarnished", all.length ? "None match." : "Nothing closed yet.", "td", { colspan: 6 }))));
}

function renderSources() {
  fill($("manual-list"), state.manual_check.map((m) => h("li", {},
    safeHref(m.url) ? h("a", { href: m.url, target: "_blank", rel: "noopener noreferrer" }, m.name) : m.name,
    h("span", { class: "muted" }, ` ${m.why}`))));
  const rows = [...state.sources].sort((a, b) => (b.last_error ? 1 : 0) - (a.last_error ? 1 : 0) || (a.company || "").localeCompare(b.company || ""));
  const failing = rows.filter((r) => r.last_error).length;
  const unread = rows.filter((r) => r.unread).length;
  const read = rows.length - unread;
  // Every board that answered with nothing, whether it ever listed any or only began to list none today.
  const quiet = rows.filter((r) => !r.last_error && r.empty_since).length;
  $("source-summary").textContent = read
    ? `${read - failing} of ${read} sources working${quiet ? `, ${quiet} of them listing nothing` : ""}${unread ? `, and ${unread} not read yet` : ""}. A failing source is reported here rather than quietly returning nothing.`
    : rows.length ? `${plural(unread, "board")} not read yet. The next board check reads ${unread === 1 ? "it" : "them"}.`
    : "The boards haven't been checked yet.";
  // How many of a board's postings your filters leave out, and why. A board that's all left out is said in plain
  // text rather than muted, since it's either the wrong board for this search or a filter that's a little off.
  const leftOut = (r) => {
    if (r.last_error || !r.left_out) return null;
    const all = r.left_out >= r.last_count;
    const count = all ? `All ${r.last_count.toLocaleString()}` : `${r.left_out.toLocaleString()} of ${r.last_count.toLocaleString()}`;
    return h("div", { class: all ? "left-out" : "left-out muted" }, `${count} left out by your filters: ${r.left_out_why}.`);
  };
  fillKeepingSignIn($("sources"),
    h("thead", {}, h("tr", {}, ["State", "Company", "Source", "Postings", "Last good read"].map((c) => h("th", {}, c)))),
    h("tbody", {}, rows.map((r) => h("tr", {},
      h("td", {}, r.unread ? h("span", { class: "pill" }, "Not read yet")
        : h("span", { class: `pill ${r.last_error ? "bad" : r.state === "quiet" ? "warn" : r.state === "empty" ? "" : "good"}` }, r.state_said || (r.last_error ? "Failing" : "Working"))),
      h("td", {}, r.company),
      h("td", { title: r.last_error && r.said !== r.last_error ? r.last_error : null },
        // Said in the same words as the status line and Companies to watch, which for a connection that failed already
        // hold what to check, so its hint isn't added below.
        r.last_error ? `${r.source_key}: ${r.said || r.last_error}` : r.source_key, leftOut(r), r.help ? connectorHelp(r.help) : null,
        r.sign_in && signInNow() && signInNow().out ? h("div", { class: "source-help" }, signInControl(signInNow())) : null,
        r.about ? h("p", { class: "source-help" }, r.about) : null,
        r.note ? h("p", { class: "source-help" }, r.note) : null,
        r.gone ? boardGone(r.gone) : null, r.unreachable && r.said === r.last_error ? h("p", { class: "source-help" }, r.unreachable) : null,
        // Every failing board is mended where it's watched, but one that lists its postings and gives none of their texts,
        // which its address is no reason for. Mail's way to its fix is its own help.
        r.last_error && r.mend_in_companies && !r.gone && !r.about ? h("div", { class: "source-help" }, toCompanies()) : null),
      h("td", { class: "num" }, r.last_count),
      // One whose list was read and none of its texts, which `about` names, was read, so it's never said not to have been.
      h("td", {}, r.unread ? "Not yet" : r.last_error && r.about ? `${ago(r.last_run)}, its list only` : ago(r.last_ok) || "Never")))));
  if (lookOn) lookSources(rows);
  renderWorded();
  renderUsage();
}

// The postings left out for what they say, each with the sentence that did it, to open or keep (#775). Drawn again only when
// it has changed, so a refresh doesn't take the focus off a button in it.
let wordedDrawn = "";
function renderWorded() {
  const rows = state.left_out_for_wording || [];
  const now = JSON.stringify(rows);
  if (now === wordedDrawn) return;
  wordedDrawn = now;
  const box = $("left-out-wording");
  box.hidden = !rows.length;
  box.querySelector("summary").textContent = `Left out for what the posting says (${rows.length})`;
  fill(box.querySelector("ul"), rows.map((row) => {
    const name = row.title || "A posting with no title";
    return h("li", {},
      h("div", {}, safeHref(row.url) ? h("a", { href: row.url, target: "_blank", rel: "noopener noreferrer" }, name) : name,
        `, ${row.company}: reads as ${row.said}. `, h("span", { class: "muted" }, row.sentence ? `“${row.sentence}”` : "Its title names no particular job.")),
      h("button", { class: "btn small", type: "button", "aria-label": `Keep it: ${name}, ${row.company}`, onclick: (event) => keepAnyway(row, event.currentTarget) }, "Keep it"));
  }));
}

async function keepAnyway(row, button) {
  const at = [...button.closest("ul").children].indexOf(button.closest("li"));
  button.disabled = true;
  let kept;
  try {
    kept = await api("/api/left-out/keep", { source_key: row.source_key, source_id: row.source_id });
  } catch (err) {
    toast(err.message);
    button.disabled = false;
    await refresh();
    return;
  }
  await refresh();
  const name = `${row.company}: ${row.title}`;
  const job = state.jobs.find((j) => j.id === kept.id);
  if (kept.already) toast(`You already have ${name}, as job ${kept.id}${job ? `. It's under ${jobStatus(job)}` : ""}.`);
  else toast(`${name} is now among your prospects.`, () => api(`/api/job/${kept.id}/action`, { action: "undo" }));
  const left = $("left-out-wording").querySelectorAll("button");
  if (left.length) left[Math.min(at, left.length - 1)].focus();
  else $("source-summary").focus();
}

// What a Claude run would spend, as the server works it out (spend.py): its calls from the limits and what's waiting,
// what the last run of its kind used, and the last 7 days'. Said in the question before the run starts, and never a
// limit: Pyrite advises and you decide (#552). `key` is the run's, as "claude", "refresh" or "prep". The estimate is
// what you decide on every time, so spendLead() puts it, with any limit that would stop the run, right after the
// question, and spendSaid() the rest after what the run does, then sendsSaid() what it sends (#574). A copy of the
// state kept from an older Pyrite has no lead, and then the whole of it goes where the rest does.
function spendLead(key) {
  const run = state && state.spend && state.spend.runs[key];
  return run && run.lead ? ` ${run.lead}` : "";
}

function spendSaid(key) {
  const run = state && state.spend && state.spend.runs[key];
  return run ? `\n\n${run.lead ? run.more : run.said}` : "";
}

// The same in a line, beside a button that starts its run without asking, such as a web search.
function spendShort(key) {
  const run = state && state.spend && state.spend.runs[key];
  return run ? run.short : "";
}

// What a Claude run sends and to whom, as sends.py words it for this workspace (#542): at the end of its question, in
// one short sentence where the whole of it is long, with any note true only now and the Help page that has the full
// list (#574); and beside a button that starts its run without asking, whole. A copy of the state kept from an older
// Pyrite has none, and then nothing is added.
const SENDS_PAGE = "What leaves this computer";
function sendsSaid(key) {
  const said = state && ((state.sends_brief && state.sends_brief[key]) || (state.sends && state.sends[key]));
  return said ? `\n\n${said} Help › ${SENDS_PAGE} has the full list.` : "";
}

function sendsLine(key) {
  const said = state && state.sends && state.sends[key];
  return said ? h("span", { class: "sends" }, said, " ", h("a", { href: "#help/privacy" }, SENDS_PAGE)) : null;
}

// 999,600 rounds to 1000k, so the cut to millions is where the rounding would reach it.
const tokenCount = (n) => (n >= 999.5e3 ? `${(n / 1e6).toFixed(1)}M` : n >= 1e3 ? `${Math.round(n / 1e3)}k` : String(n));

// Sources › Claude usage, from anywhere that names it: Settings › Claude, the status pop-up and Go to (#540).
function openUsage() {
  showTab("sources");
  toggleStatus(false);
  const panel = $("claude-usage");
  panel.scrollIntoView({ block: "start" });
  panel.querySelector("h2").focus();
}
const toUsage = (label = "Sources › Claude usage", cls = "linkish") => h("button", { class: cls, type: "button", onclick: openUsage }, label);

// Calls, time and tokens in words, as spend.used says them for the questions and the field report.
const usedSaid = (t) => `${plural(t.runs, "Claude call")}, ${t.minutes < 1 ? "under a minute" : `${Math.floor(t.minutes + 0.5)} min`}`
  + (t.input_tokens + t.output_tokens ? `, about ${tokenCount(t.input_tokens + t.output_tokens)} tokens` : "");

// The last 7 days of Claude calls in a sentence, for the status pop-up and Settings › Claude.
function usageWeekLine() {
  const week = state && state.usage && state.usage.week;
  if (!week || !week.runs) return "No Claude calls in the last 7 days.";
  return `In the last 7 days: ${usedSaid(week)}.`;
}

function renderSpendWeek() {
  fill($("spend-week"), h("span", {}, `${usageWeekLine()} `), toUsage("See Claude usage"));
}

function renderUsage() {
  const usage = state.usage;
  const tokens = tokenCount;
  // A run stopped before Claude Code reported its cost isn't in the cost, so the cost is a floor.
  const cost = (t) => t.uncosted
    ? h("span", { title: `${plural(t.uncosted, "run")} stopped before Claude Code reported a cost, so this leaves ${t.uncosted === 1 ? "it" : "them"} out.` }, `$${t.cost_usd.toFixed(2)}+`)
    : `$${t.cost_usd.toFixed(2)}`;
  const row = (label, t) => h("tr", {},
    h("td", {}, label),
    h("td", { class: "num" }, t.failed ? `${t.runs} (${t.failed} failed)` : t.runs),
    h("td", { class: "num" }, `${t.minutes} min`),
    h("td", { class: "num" }, tokens(t.input_tokens)),
    h("td", { class: "num" }, tokens(t.output_tokens)),
    h("td", { class: "num" }, cost(t)));
  const counted = "Every Claude run Pyrite starts is counted. A Claude Code session of your own isn't.";
  $("usage-summary").textContent = usage.all.runs
    ? `${counted} Cost is Claude Code's own estimate at API prices, which isn't a bill if you're on a Claude plan.`
    : `No Claude runs have been started from here yet. ${counted}`;
  $("usage-wrap").hidden = !usage.all.runs;
  fill($("usage"),
    h("thead", {}, h("tr", {}, h("th", {}, ""),
      h("th", { class: "num", title: "Each time Pyrite asked Claude. A daily run makes one for each posting it judges and each try at a draft." }, "Claude calls"),
      h("th", { class: "num" }, "Time"),
      h("th", { class: "num", title: "Everything Claude read, including text it had cached" }, "Tokens in"),
      h("th", { class: "num" }, "Tokens out"), h("th", { class: "num" }, "Est. cost"))),
    h("tbody", {}, row("Last 7 days", usage.week), row("All time", usage.all),
      usage.kinds.map((kind) => row(`${kind.label}, all time`, kind))));
}

// ---- Settings ----
// Settings has a menu of its own. Its first sections say how Pyrite runs: Claude, mail, the daily run and the
// dashboard, each drawn from the list the server sends. The last holds the cities and industries to see first.
// Every section is drawn when the tab loads and only the one picked shows, so edits you haven't saved in one are
// still there after a look at another.
// Each panel saves by itself. A save sends only that panel's part, so half-finished edits in another panel are
// never written by accident.

let settings = null;
// The section on show, as the address names it. "" is the first one.
let settingsAt = "";
const SETTINGS_RANKING = { id: "ranking", label: "Cities and industries" };
const MODEL_ALIASES = ["fable", "opus", "sonnet", "haiku"];
const dirtyParts = new Set();
const settingsRedraw = [];
// Where each section shows whether its connection is working, by the name the server gives it.
const settingsStatusBoxes = {};

const settingsLines = (text) => text.split("\n").map((line) => line.trim()).filter(Boolean);
const settingsNumber = (input) => (input.value.trim() === "" ? null : Number(input.value));
const onRadar = (name) => (state ? state.jobs.filter((j) => j.status === "new" && (j.promoted.includes(name) || (j.promoted_too || []).includes(name))).length : 0);
const plural = (count, one, many) => `${count} ${count === 1 ? one : many || `${one}s`}`;
const escapeRegExp = (text) => text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

// What's saved, with the defaults a brand new search.toml hasn't written yet.
function savedPromote() {
  return { city_points: 10, industry_points: 10, mentions_needed: 3, cities: [], industry: [], ...JSON.parse(JSON.stringify(settings.promote || {})) };
}

// What a city or industry with no points of its own gets: the default as typed in Points, or as saved if that's empty.
function defaultPoints(key) {
  const input = $(`default-${key}`);
  const typed = input ? settingsNumber(input) : null;
  return typed !== null && Number.isFinite(typed) ? typed : savedPromote()[key];
}

// A row's own points, or the default it falls back to.
const effectivePoints = (input, key) => settingsNumber(input) ?? defaultPoints(key);

function settingsField(label, input, hint) {
  return h("label", {}, label, input, hint ? h("span", { class: "muted hint" }, hint) : null);
}

function numberInput(value, placeholder) {
  return h("input", { type: "number", min: "0", max: "50", step: "1", value: value ?? "", placeholder });
}

// Marks Settings in the rail while any of its panels has edits you haven't saved, since they stay when you go to another
// view, where nothing else would say so.
function markUnsaved() {
  $("count-settings").textContent = dirtyParts.size ? "Unsaved" : "";
}

// One panel that saves by itself: its Save button, its status, and whether it has unsaved edits.
// `request` returns where to send the panel's part and what to send, and throws to say why it can't be sent.
function settingsPart(root, request, afterSave) {
  const save = h("button", { class: "btn primary", type: "button", disabled: true }, "Save");
  const status = h("span", { class: "muted part-status", role: "status" });
  const error = h("p", { class: "error", role: "alert" });
  const part = { save, status, error };
  // Counts the edits, so one made while a save is out isn't taken for saved when it answers.
  let edits = 0;
  part.touch = () => {
    edits += 1;
    dirtyParts.add(part);
    markUnsaved();
    save.disabled = false;
    status.textContent = "Unsaved changes";
    error.textContent = "";
  };
  part.clean = (text = "") => {
    dirtyParts.delete(part);
    markUnsaved();
    // A disabled button can't keep focus, so focus that's on Save moves to what it says, rather than to nowhere (r4 QA 3).
    const focused = document.activeElement === save;
    save.disabled = true;
    status.textContent = text;
    if (focused) {
      status.tabIndex = -1;
      status.focus();
    }
  };
  part.send = async (how = request) => {
    status.textContent = "Saving…";
    error.textContent = "";
    const sent = edits;
    try {
      const [path, body] = how();
      settings = await api(path, body);
    } catch (err) {
      status.textContent = "Not saved";
      error.textContent = err.message;
      return false;
    }
    if (edits === sent) part.clean("Saved");
    else status.textContent = "Saved, but not what you changed since";
    await refresh();
    if (afterSave) afterSave();
    settingsRedraw.forEach((redraw) => redraw());
    return true;
  };
  root.addEventListener("input", part.touch);
  save.addEventListener("click", () => part.send());
  return part;
}

// A panel of the cities and industries. `change` is handed a copy of what's saved and puts this panel's part into
// it, and part.edit(change) sends some other change the same way.
function promotePart(root, change, afterSave) {
  const request = (edit) => () => {
    const promote = savedPromote();
    edit(promote);
    return ["/api/settings", { version: settings.version, promote }];
  };
  const part = settingsPart(root, request(change), afterSave);
  part.edit = (edit) => part.send(request(edit));
  return part;
}

// ---- How Pyrite runs ----

const savedOption = (id) => settings.options.sections.flatMap((section) => section.panels)
  .flatMap((panel) => panel.fields).find((field) => field.id === id);

// One setting's control, and read(), which gives its value as the server takes it: null means left to the default.
function optionControl(field) {
  const hint = field.hint ? h("span", { class: "muted hint" }, withCode(field.hint)) : null;
  if (field.kind === "switch") {
    const box = h("input", { type: "checkbox", checked: field.value === true, "data-field": field.id });
    return { node: h("label", { class: "check" }, box, h("span", {}, field.label, hint)), read: () => box.checked };
  }
  if (field.kind === "choice") {
    const select = h("select", {}, field.unset ? h("option", { value: "" }, field.unset) : null,
      field.choices.map(([value, label]) => h("option", { value, selected: value === field.value }, label)));
    return { node: h("label", {}, field.label, select, hint), read: () => select.value || null };
  }
  if (field.kind === "number") {
    const input = h("input", { type: "number", min: field.min, max: field.max, step: "1", value: field.value ?? "", placeholder: field.unset ? `${field.unset} (default)` : null, "data-field": field.id });
    return { node: h("label", {}, field.label, input, hint), read: () => settingsNumber(input) };
  }
  const input = h("input", { type: "text", value: field.value ?? "", placeholder: field.unset, list: "model-options", spellcheck: "false", autocomplete: "off" });
  return { node: h("label", {}, field.label, input, hint), read: () => input.value.trim() || null };
}

// A panel of settings. Its save sends only the ones you changed, so one you left alone is never written to the file.
function optionsPanel(panel) {
  const root = h("div", { class: "panel" });
  const controls = panel.fields.map((field) => ({ id: field.id, ...optionControl(field) }));
  const part = settingsPart(root, () => {
    const values = {};
    for (const control of controls) {
      const value = control.read();
      if (value !== savedOption(control.id).value) values[control.id] = value;
    }
    if (!Object.keys(values).length) throw new Error("Nothing here differs from what's saved.");
    return ["/api/settings/options", { version: settings.options.version, values }];
  }, () => loadSettingsStatus());  // What was saved may be what a connection hangs on, such as where mail is read from.
  // fill, since append would write a missing hint out as the word "null".
  return fill(root, h("h2", {}, panel.title),
    panel.hint ? h("p", { class: "muted hint" }, withCode(panel.hint)) : null,
    h("div", { class: "option-fields" }, controls.map((control) => control.node)),
    h("div", { class: "part-actions" }, part.save, part.status), part.error);
}

// Whether a section's connection is working: Claude Code for the Claude section, the mail reader for Mail.
function drawSettingsStatus(status, error) {
  for (const [name, box] of Object.entries(settingsStatusBoxes)) {
    const found = status ? status[name] : null;
    // Each box is a live region, so it's drawn again only when what it says has changed, not after every save (r4 QA 3).
    const key = JSON.stringify([found, error || ""]);
    if (box.dataset.said === key) continue;
    box.dataset.said = key;
    const again = h("button", { class: "btn small", type: "button", onclick: () => loadSettingsStatus(true) }, "Check again");
    if (!found) {
      fill(box, h("p", { class: error ? "error" : "muted" }, error || "Checking…"), error ? again : null);
      continue;
    }
    const [tone, label] = found.ok === true ? ["good", "Working"] : found.ok === false ? ["bad", "Needs you"] : ["", "Not set up"];
    fillKeepingSignIn(box,
      h("p", { class: "what" }, pill(tone, label), h("span", {}, found.what)),
      found.sign_in && found.sign_in.ends_said ? h("p", { class: "caution" }, `${found.sign_in.ends_said}.`) : null,
      found.sign_in && (found.sign_in.out || found.sign_in.ends || found.sign_in.state === "waiting") ? signInControl(found.sign_in, false) : null,
      found.fix ? h("p", { class: "fix muted" }, withCode(found.fix)) : null,
      found.last_ok ? h("p", { class: "muted hint" }, `Mail was last read without trouble ${ago(found.last_ok)}.`) : null,
      outsideLink(found.link), again);
  }
}

async function loadSettingsStatus(fresh = false) {
  if (fresh) drawSettingsStatus(null);
  try {
    drawSettingsStatus(await api(`/api/settings/status${fresh ? "?fresh=1" : ""}`));
  } catch (err) {
    drawSettingsStatus(null, err.message);
  }
}

// ---- When the daily runs start ----
// Asked of Task Scheduler, launchd or systemd when Daily run is drawn, since asking takes a second or two. Each change is confirmed here
// first: it adds or takes away a task on this computer, though it changes no file and lets no draft say more.

function scheduleRun(run, redraw, where, byClaude) {
  const time = h("input", { type: "time", value: run.time || run.default, "aria-label": `Time for ${run.label.toLowerCase()}` });
  const error = h("p", { class: "error", role: "alert" });
  const send = async (action, button) => {
    const at = time.value;
    const asked = action === "remove"
      ? `Remove “${run.name}” from ${where}? ${run.label} stops starting by itself until you set it up again.`
      : run.set ? `Move “${run.name}” in ${where} to ${at} every day?`
        : `Set up “${run.name}” in ${where}, to start every day at ${at}?`;
    if (!window.confirm(asked)) return;
    error.textContent = "";
    button.disabled = true;
    try {
      redraw(await api("/api/settings/schedule", { run: run.id, action, time: at }));
    } catch (err) {
      error.textContent = err.message;
      button.disabled = false;
    }
  };
  const setUp = h("button", { class: `btn small${run.set ? "" : " primary"}`, type: "button" }, run.set ? "Change time" : "Set up");
  setUp.addEventListener("click", () => {
    if (!/^\d\d:\d\d$/.test(time.value)) {
      error.textContent = "Pick a time of day first.";
      return;
    }
    send("set", setUp);
  });
  // Change time waits for a new time, unless the task runs another copy of Pyrite, which it would bring here.
  const sync = () => { setUp.disabled = run.set && !run.other_copy && time.value === run.time; };
  time.addEventListener("input", sync);
  sync();
  const remove = run.set ? h("button", { class: "btn small", type: "button" }, "Remove") : null;
  if (remove) remove.addEventListener("click", () => send("remove", remove));
  const state = run.set ? (run.disabled ? pill("bad", "Turned off") : pill("good", "Set up")) : pill("", "Not set up");
  const said = run.set
    ? (run.disabled ? `Turned off in ${where}, so it doesn't start.` : `Starts every day at ${run.time || `the time ${where} has`}.`)
    : "Doesn't start by itself.";
  return h("div", { class: "schedule-run" },
    h("p", { class: "what" }, state, h("span", {}, run.label), h("span", { class: "muted" }, said)),
    h("p", { class: "muted hint" }, run.id === "pan" ? `${run.does} ${sweepUses(byClaude)}` : run.does),
    run.other_copy ? h("p", { class: "muted hint" }, "It runs another copy of Pyrite. Change time sets it up for this one.") : null,
    run.elsewhere.map((task) => h("p", { class: "fix muted" },
      `${task.name === "crontab" ? "Your crontab also has a line" : `${where} also has “${task.name}”`}${task.time ? ` at ${task.time}` : ""}, which does the same and wasn't set up `
      + `here, so Pyrite leaves it alone. ${run.set ? "With both, it runs twice" : "If you set it up here too, it runs "
      + "twice"}: keep one, and take the other away yourself.`)),
    h("div", { class: "part-actions" }, time, setUp, remove),
    error);
}

function schedulePanel() {
  const box = h("div", { class: "schedule", "aria-live": "polite" });
  const again = () => h("button", { class: "btn small", type: "button", onclick: () => load() }, "Check again");
  const draw = (found) => {
    fill(box,
      found.why_not ? h("p", { class: found.error ? "error" : "fix muted" }, withCode(found.why_not)) : null,
      found.available ? found.runs.map((run) => scheduleRun(run, draw, found.scheduler || "the scheduler", found.mail_by_claude)) : null,
      found.available ? h("p", { class: "muted hint" }, withDocs(`${found.note} docs/schedule.md says more.`)) : null,
      again());
  };
  const load = async () => {
    fill(box, h("p", { class: "muted" }, "Asking this computer's scheduler…"));
    try {
      draw(await api("/api/settings/schedule"));
    } catch (err) {
      fill(box, h("p", { class: "error" }, err.message), again());
    }
  };
  load();
  return [h("div", { class: "panel" }, h("h2", {}, "When it runs"), box), pausePanel()];
}

// Pause holds the scheduled pan and daily run, such as after taking an offer or over a holiday, until a day or until
// you start them again. The buttons on the dashboard still run them on demand.
function pausePanel() {
  const box = h("div", { class: "stack pause", "aria-live": "polite" });
  const draw = (paused, error = "") => {
    const day = h("input", { type: "date", "aria-label": "Start again on", min: localToday(1) });
    const send = async (body) => {
      try {
        draw((await api("/api/settings/pause", body)).paused);
        await refresh();
      } catch (err) {
        draw(paused, err.message);
      }
    };
    fill(box,
      paused ? h("p", {}, h("strong", {}, "Paused"), paused.until ? ` until ${dayName(paused.until)}, when they start again.` : " until you start them again.")
        : h("p", { class: "muted" }, "Hold the scheduled board check and the daily run, such as once you've taken an offer or over a holiday, so they don't use your Claude plan. Check boards now and Run Claude now on the dashboard still work."),
      h("div", { class: "row" },
        paused ? h("button", { class: "btn primary", type: "button", onclick: () => send({ resume: true }) }, "Start them again") : null,
        h("label", {}, paused ? "Or pause until " : "Pause until ", day),
        h("button", { class: "btn", type: "button", onclick: () => send({ until: day.value }) }, "Pause"),
        paused ? null : h("span", { class: "muted" }, "Leave the day empty to pause until you start them again.")),
      error ? h("p", { class: "error", role: "alert" }, error) : null);
  };
  draw(state && state.paused);
  return h("div", { class: "panel", id: "pause-panel" }, h("h2", {}, "Pause"), box);
}

// ---- Local taxes at home, for Relocation ----
// Pyrite's table of city and county taxes to pick from, your own as a rate over a threshold, and a lookup with Claude
// that proposes yours with sources. Nothing a lookup finds is saved until you add it.

const localWords = (text) => searchText(text).split(/[\s,]+/).filter(Boolean);
const matchesLocal = (tax, words) => {
  const text = searchText([tax.key, tax.name, tax.state_name, tax.where, tax.note].join(" "));
  return words.every((word) => text.includes(word) || word.toUpperCase() === tax.state);
};

function localTaxPanel() {
  const box = h("div", { class: "local-taxes", "aria-live": "polite" });
  const error = h("p", { class: "error", role: "alert" });
  let view = null;
  let watch = null;
  const search = h("input", { type: "search", placeholder: "A city, county or state", "aria-label": "Search Pyrite's local taxes" });
  const place = h("input", { type: "text", placeholder: "Town or county, ST", "aria-label": "Where you live, for the lookup", autocomplete: "off" });

  const save = async (named, own) => {
    view = await api("/api/settings/local-taxes", { version: view.version, home_local_taxes: named, own_local_taxes: own });
    draw();
  };
  const send = async (named, own) => {
    error.textContent = "";
    try {
      await save(named, own);
    } catch (err) {
      error.textContent = err.message;
    }
  };
  const named = () => (view.named === null ? [...view.default] : [...view.named]);
  const own = () => view.own.map(({ said, ...entry }) => entry);
  const button = (label, onclick, extra = {}) => h("button", { class: "btn small", type: "button", disabled: !view.editable, onclick, ...extra }, label);

  const homeList = () => {
    const byKey = new Map(view.table.map((tax) => [tax.key, tax]));
    const rows = [
      ...named().map((key) => h("li", {}, h("strong", {}, byKey.get(key).name), ` · ${byKey.get(key).rate}`,
        view.named === null ? h("span", { class: "muted" }, ` · counted anywhere in ${byKey.get(key).state_name} until you choose`) : null, " ",
        button("Remove", () => send(named().filter((k) => k !== key), own())))),
      ...view.own.map((entry, at) => h("li", {}, h("strong", {}, entry.name), ` · ${entry.said} · your own `,
        button("Remove", () => send(named(), own().filter((_, i) => i !== at))))),
    ];
    return rows.length ? h("ul", { class: "local-list" }, rows)
      : h("p", { class: "muted" }, "None. Your pay at home is taxed by the federal government and your state only.");
  };

  const results = h("ul", { class: "local-list" });
  const drawResults = () => {
    const words = localWords(search.value);
    const found = words.length ? view.table.filter((tax) => matchesLocal(tax, words)) : [];
    fill(results, words.length && !found.length
      ? h("li", { class: "muted" }, "Not in Pyrite's table. Add it as your own below, or look it up with Claude.")
      : found.map((tax) => h("li", {}, h("strong", {}, tax.name), ` · ${tax.state_name} · ${tax.rate} (${tax.year})`,
        tax.where ? h("span", { class: "muted" }, ` · charged ${tax.where}`) : null, " ",
        named().includes(tax.key) ? h("span", { class: "muted" }, "Added")
          : button("Add", () => send([...named(), tax.key], own())))));
  };
  search.addEventListener("input", () => view && drawResults());

  // Made once for the panel, and what's in it is kept as every unsaved box's is, so nothing drawn round it empties it.
  const ownForm = () => {
    const name = h("input", { type: "text", placeholder: "Transit district tax", maxlength: "100" });
    const rate = h("input", { type: "number", min: "0", max: String(view.max_rate), step: "0.01", placeholder: "1.5" });
    const over = h("input", { type: "number", min: "0", step: "1", placeholder: "0" });
    const married = h("input", { type: "number", min: "0", step: "1", placeholder: "Same as single" });
    const base = h("select", {}, Object.entries(view.bases).map(([value, label]) => h("option", { value }, `Charged on ${label}`)));
    const number = (input) => (input.value === "" ? null : Number(input.value));
    const boxes = { name, rate, over, married, base };
    Object.entries(boxes).forEach(([field, el]) => keepDraft("local-tax", field, el, field === "base" ? el.value : ""));
    const add = async () => {
      error.textContent = "";
      try {
        await saveDrafts("local-tax", Object.keys(boxes), () => save(named(), [...own(),
          { name: name.value, rate: number(rate), over: number(over), over_married: number(married), base: base.value }]));
      } catch (err) {
        error.textContent = err.message;
      }
    };
    return h("div", {},
      h("div", { class: "option-fields" },
        h("label", {}, "Name", name), h("label", {}, "Rate, percent", rate),
        h("label", {}, "Over, in dollars", over, h("span", { class: "muted hint" }, "Where it starts, for a single filer. 0 for the first dollar.")),
        h("label", {}, "Over, married", married), h("label", {}, "On", base)),
      h("div", { class: "part-actions" }, button("Add my own", add)),
      h("p", { class: "muted hint" }, "A tax with two rates is two entries: the second is what it adds over its own threshold."));
  };

  const start = h("button", { class: "btn small", type: "button", onclick: async () => {
    error.textContent = "";
    try {
      view = await api("/api/settings/local-taxes/research", { place: place.value });
      draw();
    } catch (err) {
      error.textContent = err.message;
    }
  } });
  const research = () => {
    const r = view.research || {};
    const report = r.report;
    const running = r.state === "running";
    start.textContent = running ? "Looking…" : "Look up with Claude";
    start.disabled = !view.editable || running;
    const sources = report ? new Map(report.sources.map((s) => [s.n, s])) : new Map();
    const cite = (n) => {
      const source = sources.get(n);
      const href = source && safeHref(source.url);
      return href ? h("a", { class: "cite", href, target: "_blank", rel: "noopener noreferrer", title: source.title }, `[${n}]`) : null;
    };
    const ownNames = new Set(view.own.map((entry) => entry.name));
    let line = `Claude searches the web for the city, county and district taxes where you live, and every one it proposes cites its source. It uses your Claude plan for a few minutes. ${spendShort("localtax")}`;
    line = [line, " ", sendsLine("localtax")];
    if (running) line = `Looking up ${r.place}, started ${ago(r.started_at)}. You can leave this page meanwhile.`;
    else if (r.state === "failed") line = h("span", { class: "alert" }, `The last lookup didn't finish: ${r.detail}`);
    else if (report) line = `Looked up for ${report.place} ${ago(report.generated_at)}. Open each source before you add one.`;
    return h("div", {},
      h("p", { class: "muted hint" }, line),
      report && report.none_found ? h("p", {}, `Claude found no local tax on wages or income in ${report.place}.`) : null,
      report && report.taxes.length ? h("ul", { class: "local-list" }, report.taxes.map((tax) => h("li", {},
        h("strong", {}, tax.name), ` · ${tax.said}${tax.year ? ` (${tax.year})` : ""}`,
        tax.who === "workers" ? h("span", { class: "muted" }, " · only on people who work there") : null,
        tax.note ? h("span", { class: "muted" }, ` · ${tax.note}`) : null, " ", tax.sources.map(cite), " ",
        ownNames.has(tax.name) ? h("span", { class: "muted" }, "Added")
          : button("Add", () => send(named(), [...own(), { name: tax.name, rate: tax.rate, over: tax.over ?? null,
            over_married: tax.over_married ?? null, base: tax.base }]))))) : null,
      report && report.sources.length ? h("details", { class: "outlook-sources" }, h("summary", {}, `Sources (${report.sources.length})`),
        h("ol", {}, report.sources.map((s) => h("li", { value: String(s.n) },
          safeHref(s.url) ? h("a", { href: safeHref(s.url), target: "_blank", rel: "noopener noreferrer" }, s.title) : s.title)))) : null);
  };

  // The boxes stay where they are while the lists round them are drawn again, so typing goes on in them.
  const home = h("div", {});
  const lookup = h("div", {});
  const draw = () => {
    clearTimeout(watch);
    if (!box.contains(home)) {
      fill(box,
        view.editable ? null : h("p", { class: "muted" }, "This is the demo, so local taxes can't be saved or looked up here."),
        h("h3", {}, "Where you live"), home,
        h("h3", {}, "Search Pyrite's table"), search, results,
        h("h3", {}, "Add your own"), ownForm(),
        h("h3", {}, "Look up where you live"), h("div", { class: "part-actions" }, place, start), lookup,
        error);
    }
    fill(home, homeList());
    fill(lookup, research());
    drawResults();
    // A lookup in progress is checked on until it's done, while this panel is still on the page.
    if (view.research && view.research.state === "running") watch = setTimeout(() => box.isConnected && load(), 5000);
  };
  const load = async () => {
    try {
      view = await api("/api/settings/local-taxes");
      draw();
    } catch (err) {
      fill(box, h("p", { class: "error" }, err.message));
    }
  };
  fill(box, h("p", { class: "muted" }, "Loading…"));
  load();
  return h("div", { class: "panel" }, h("h2", {}, "Local taxes at home"),
    h("p", { class: "muted hint" }, "City, county and district income taxes you pay where you live, taken from your pay at home in every comparison."),
    box);
}

function optionsSection(section) {
  let connection = null;
  if (section.status) {
    settingsStatusBoxes[section.status] = h("div", { class: "connection", "aria-live": "polite" });
    connection = h("div", { class: "panel" }, h("h2", {}, "Connection"), settingsStatusBoxes[section.status]);
  }
  return [
    h("p", { class: "muted settings-lead" }, section.intro),
    h("div", { class: "settings-panels" }, connection,
      section.id === "claude" ? usagePanel() : null,
      section.id === "run" ? schedulePanel() : null,
      section.panels.map(optionsPanel),
      section.id === "run" ? dailyWorstPanel() : null,
      section.id === "relocation" ? localTaxPanel() : null,
      section.id === "dashboard" ? lookPanel() : null),
    (section.notes || []).map((note) => h("p", { class: "muted hint settings-note" }, withCode(note))),
  ];
}

// Settings › Claude: what Pyrite's Claude calls have used, with the whole table a click away on Sources (#540).
function usagePanel() {
  const usage = state && state.usage;
  const all = usage && usage.all;
  return h("div", { class: "panel" }, h("h2", {}, "Claude usage"),
    h("p", {}, usageWeekLine()),
    all && all.runs ? h("p", { class: "muted hint" }, `All time: ${usedSaid(all)}, est. $${all.cost_usd.toFixed(2)}${all.uncosted ? "+" : ""} `
      + "at API prices, which isn't a bill on a Claude plan.") : null,
    h("div", { class: "part-actions" }, toUsage("Open the table on Sources", "btn small")));
}

// Settings › Daily run: the most Claude calls a run makes under the limits above, worked out again as you type them,
// saved or not, the way spend.worst_case does (#552). Advice for choosing them: only the limits on Claude calls stop a run.
function dailyWorstPanel() {
  const daily = state && state.spend && state.spend.daily;
  if (!daily) return null;
  const line = h("p", { "aria-live": "polite" });
  const value = (id, fallback) => {
    const input = document.querySelector(`[data-field="${id}"]`);
    if (!input) return fallback;
    if (input.type === "checkbox") return input.checked;
    const typed = settingsNumber(input);
    return typed !== null && Number.isFinite(typed) ? typed : fallback;
  };
  const draw = () => {
    const judge = value("run.triage_per_day", 0);
    const drafts = value("run.tailor_per_day", 0);
    const looks = value("skills.research", false) ? 1 : 0;
    const worst = judge + drafts * daily.per_draft + looks;
    // Your own limit on a run's calls, as typed (#562): it stops a run there, which nothing else here does.
    const limit = value("run.max_calls", 0);
    const stops = limit > 0 && limit < worst ? ` Your limit stops a run at ${plural(limit, "Claude call")}.` : "";
    const said = `At most about ${plural(worst, "Claude call")} a run with the numbers above: ${plural(judge, "posting")} to judge, `
      + `${plural(drafts, "draft")} at up to ${daily.per_draft} calls each (a first try, up to two fixes if the assay blocks it, `
      + `and one pass to clear warnings)${looks ? ", and one skill look-up" : ""}.${stops} Tries at a draft counts failed checks across runs, `
      + `so it doesn't add to one run's. ${daily.last || "No run is on record yet."}`;
    // Only a change is written, since it's a live region: drawn again the same after a save, it would be read again.
    if (line.textContent !== said) line.textContent = said;
  };
  const panel = h("div", { class: "panel" }, h("h2", {}, "What a run can spend"), line,
    h("p", { class: "muted hint" }, "An estimate, for choosing the limits. A run usually makes fewer, since it judges only "
      + "postings that are new and writes only the drafts in line. Only the limits on Claude calls stop one. ",
      toUsage("Sources › Claude usage"), " has what each kind of run has used."));
  // Drawn once the panels above are in the page, and again at each change to them.
  setTimeout(() => {
    draw();
    const section = panel.closest(".settings-section");
    if (section) section.addEventListener("input", draw);
  }, 0);
  settingsRedraw.push(draw);
  return panel;
}

// ---- Cities and industries ----

function pointsPanel() {
  const promote = savedPromote();
  const city = numberInput(promote.city_points);
  const industry = numberInput(promote.industry_points);
  const mentions = numberInput(promote.mentions_needed);
  city.id = "default-city_points";
  industry.id = "default-industry_points";
  // The cities and industries without points of their own show the default they get, so a change shows there at once.
  [city, industry].forEach((input) => input.addEventListener("input", () => settingsRedraw.forEach((redraw) => redraw())));
  const root = h("div", { class: "panel" });
  const part = promotePart(root, (p) => {
    p.city_points = settingsNumber(city);
    p.industry_points = settingsNumber(industry);
    p.mentions_needed = settingsNumber(mentions);
  });
  root.append(h("h2", {}, "Points"),
    h("div", { class: "settings-defaults" },
      settingsField("A preferred city adds", city),
      settingsField("A preferred industry adds", industry),
      settingsField("Mentions needed", mentions, "Times a posting must use an industry's words to count.")),
    h("div", { class: "part-actions" }, part.save, part.status), part.error);
  return root;
}

// ---- City lookup ----
// The places your own postings name, so a city is typed the way the job boards write it.

// A place as its city and its state's code, or "" for the state when it names none: "Madison, Wisconsin", "US-WI-Madison".
function cityParts(place) {
  const coded = /^(?:us|usa)\s*-\s*([a-z]{2})\s*-\s*(.+)$/i.exec(place);
  if (coded && settings.states[coded[1].toUpperCase()]) return { city: coded[2].trim(), state: coded[1].toUpperCase() };
  const pieces = place.replace(/\s*\([^)]*\)\s*$/, "").split(",").map((piece) => piece.replace(/\s+\d{5}(-\d{4})?$/, "").trim())
    .filter((piece, at, all) => piece && !(all.length > 1 && /^(us|usa|united states)$/i.test(piece)));
  const stateOf = (piece) => (settings.states[piece.toUpperCase()] ? piece.toUpperCase()
    : Object.keys(settings.states).find((code) => settings.states[code].toLowerCase() === piece.toLowerCase()) || "");
  // "US, WI, Madison" puts the state first. In "New York, NY" the first is a state's name too, and the city's.
  if (pieces.length > 1 && stateOf(pieces[0]) && !stateOf(pieces[1])) return { city: pieces[1], state: stateOf(pieces[0]) };
  const code = pieces.slice(1).map(stateOf).find(Boolean) || "";
  return { city: pieces[0] || "", state: code };
}

function cityNamed(place) {
  const { city, state: code } = cityParts(place);
  return code ? `${city}, ${code}` : city;
}

function knownPlaces() {
  const counts = new Map();
  for (const job of state ? state.jobs : []) {
    for (const piece of (job.location || "").split(/\s*[|;]\s*/)) {
      const place = piece.replace(/\s*\([^)]*\)\s*$/, "").trim();
      if (!place || /^\d+ locations?$/i.test(place) || /^remote\b/i.test(place)) continue;
      counts.set(place, (counts.get(place) || 0) + 1);
    }
  }
  return [...counts].sort((a, b) => b[1] - a[1]);
}

function placeOptions() {
  const byCity = new Map();
  for (const [place, count] of knownPlaces()) {
    const city = cityNamed(place);
    if (!city) continue;
    const entry = byCity.get(city) || { count: 0, places: [] };
    entry.count += count;
    entry.places.push(place);
    byCity.set(city, entry);
  }
  return [...byCity].sort((a, b) => b[1].count - a[1].count).slice(0, 200)
    .map(([city, entry]) => h("option", { value: city, label: `${entry.places[0]} · ${plural(entry.count, "posting")}` }));
}

// What a city name would match right now, by the same whole-word rule the ranking uses, and the points it adds. One with
// its state matches however a board writes the two, and its area counts too, which only the server can measure.
function cityFeedback(name, pattern, points) {
  if (!name) return "";
  if (pattern) return `Adds ${points} to ${plural(onRadar(name), "prospect")} with your pattern, as last saved`;
  const { city, state: code } = cityParts(name);
  let whole;
  try {
    whole = new RegExp(`(?<!\\w)${escapeRegExp(city)}(?!\\w)`, "i");
  } catch (err) {
    return "";
  }
  const named = (place) => whole.test(place) && (!code || cityParts(place).state === code);
  const prospects = state ? state.jobs.filter((j) => j.status === "new" && (j.location || "").split(/\s*[|;]\s*/).some(named)).length : 0;
  const places = knownPlaces().map(([place]) => place).filter(named);
  const area = code ? " The towns around it count too." : " Add its state, as in Madison, WI, to count its suburbs and keep its onsite jobs.";
  if (!places.length) return `No posting names this place yet.${area}`;
  const seen = places.length > 1 ? ` Seen as ${places.slice(0, 3).join(" · ")}${places.length > 3 ? " and more" : ""}.` : "";
  return `Adds ${points} to ${plural(prospects, "prospect")}.${seen}${area}`;
}

function citiesPanel() {
  const rows = new Set();
  const body = h("tbody", {});
  const root = h("div", { class: "panel" });
  const part = promotePart(root, (p) => {
    // An empty row is left out. One with points and no name is sent, for the server to say it needs one.
    p.cities = [...rows].map((row) => row.collect()).filter((city) => city.name.trim() || city.match.trim() || city.points !== null);
  });
  root.addEventListener("keydown", (e) => {
    if (e.key !== "Enter" || e.isComposing || e.target.tagName !== "INPUT" || part.save.disabled) return;
    e.preventDefault();
    part.send();
  });
  const addRow = (city) => {
    const name = h("input", { value: city.name || "", list: "place-options", placeholder: "Start typing a city", "aria-label": "City name", autocomplete: "off" });
    const points = numberInput(city.points);
    points.setAttribute("aria-label", "Points");
    const match = h("input", { value: city.match || "", placeholder: "Optional", "aria-label": "Pattern", title: "A pattern to use when the name alone isn't enough, as when another state has a city with the same name" });
    const seen = h("td", { class: "muted city-seen" });
    const row = { collect: () => ({ name: name.value, points: settingsNumber(points), match: match.value }) };
    row.show = () => {
      points.placeholder = `${defaultPoints("city_points")} (default)`;
      const typed = { name: name.value.trim(), match: match.value.trim(), points: settingsNumber(points) };
      const said = cityFeedback(typed.name, typed.match, effectivePoints(points, "city_points"));
      const saved = savedPromote().cities.some((c) => c.name === typed.name && (c.match || "") === typed.match && (c.points ?? null) === typed.points);
      seen.textContent = said && !saved ? `Not saved yet. Once it is: ${said}` : said;
    };
    const line = h("tr", {}, h("td", { "data-label": "City" }, name), h("td", { "data-label": "Points" }, points), h("td", { "data-label": "Pattern" }, match), seen,
      h("td", {}, h("button", { class: "btn danger", type: "button", "aria-label": "Remove this city", onclick: () => {
        rows.delete(row);
        line.remove();
        part.touch();
      } }, "Remove")));
    [name, points, match].forEach((input) => input.addEventListener("input", row.show));
    rows.add(row);
    body.append(line);
    row.show();
    return name;
  };
  settingsRedraw.push(() => rows.forEach((row) => row.show()));
  root.append(h("h2", {}, "Cities"),
    h("p", { class: "muted hint" }, "Postings in these cities and the towns around them rank higher. An onsite job in one outside your area is kept as one you'd move for, when it scores well. Write each with its state, as Madison, WI, or type a few letters to pick from the places your postings name."),
    h("datalist", { id: "place-options" }, placeOptions()),
    h("div", { class: "table-wrap" }, h("table", { class: "grid cities" },
      h("thead", {}, h("tr", {}, ["City", "Points", "Pattern", "Matches now", ""].map((c) => h("th", {}, c)))), body)),
    h("div", { class: "part-actions" },
      h("button", { class: "btn", type: "button", onclick: () => addRow({}).focus() }, "Add a city"), part.save, part.status),
    part.error);
  savedPromote().cities.forEach(addRow);
  return root;
}

function skillsSummary(match) {
  if (!match || !(match.have.length + match.gaps.length)) return null;
  return h("div", { class: "skills" },
    h("p", {}, h("strong", {}, `Your fact bank has ${match.have.length} of ${match.have.length + match.gaps.length}`),
      h("span", { class: "muted" }, " of the skills it wants, by word match.")),
    h("div", { class: "signals" }, match.have.map((name) => pill("good", name, "Found in your fact bank")),
      match.gaps.map((name) => pill("muted", name, "Not in your fact bank. If it's true of you, add it under Achievements on the Profile tab."))));
}

// An industry is a card that opens to edit. Closed, it shows what's saved in one line.
function industryCard(industry, index, cards) {
  const card = { index };
  const name = h("input", { value: industry.name || "", placeholder: "For example: Robotics" });
  const points = numberInput(industry.points);
  const terms = h("textarea", { rows: "4" });
  terms.value = (industry.terms || []).join("\n");
  const companies = h("textarea", { rows: "4" });
  companies.value = (industry.companies || []).join("\n");
  const wants = h("textarea", { rows: "4" });
  wants.value = (industry.wants || []).map((w) => (w.match ? `${w.name}: ${w.match}` : w.name)).join("\n");
  const naics = h("input", { value: (industry.naics || []).join(", "), placeholder: "For example: 3332, 334413" });
  const anywhere = h("input", { type: "checkbox", checked: industry.anywhere === true });
  const collect = () => ({
    anywhere: anywhere.checked,
    name: name.value,
    points: settingsNumber(points),
    terms: settingsLines(terms.value),
    companies: settingsLines(companies.value),
    wants: settingsLines(wants.value).map((line) => {
      const split = line.indexOf(": ");
      return split < 0 ? { name: line } : { name: line.slice(0, split), match: line.slice(split + 2) };
    }),
    naics: naics.value.split(/[\s,;]+/).filter(Boolean),
  });
  const summary = h("summary", {});
  const skills = h("div", {});
  const root = h("details", { class: "panel industry", open: index === null });
  card.describe = () => {
    points.placeholder = `${defaultPoints("industry_points")} (default)`;
    const saved = card.index === null ? null : savedPromote().industry[card.index];
    const facts = saved && settings.skills[saved.name];
    fill(summary,
      h("span", { class: "industry-name" }, saved ? saved.name : "New industry"),
      h("span", { class: "muted" }, saved ? [
        plural((saved.terms || []).length, "word"), plural((saved.companies || []).length, "employer"),
        saved.anywhere ? "kept anywhere" : null,
        plural(onRadar(saved.name), "prospect"),
        facts && facts.have.length + facts.gaps.length ? `${facts.have.length} of ${facts.have.length + facts.gaps.length} skills` : null,
      ].filter(Boolean).join(" · ") : "Not saved yet"));
    fill(skills, saved ? skillsSummary(facts) : null);
  };
  const part = promotePart(root, (p) => {
    if (card.index === null) p.industry.push(collect());
    else p.industry[card.index] = collect();
  }, () => {
    if (card.index === null) card.index = savedPromote().industry.length - 1;
  });
  const remove = h("button", { class: "btn danger", type: "button", onclick: async () => {
    if (card.index === null) {
      dirtyParts.delete(part);
      markUnsaved();
      cards.delete(card);
      root.remove();
      return;
    }
    if (!window.confirm(`Remove ${savedPromote().industry[card.index].name}? This is saved straight away.`)) return;
    const gone = card.index;
    if (!await part.edit((p) => { p.industry.splice(gone, 1); })) return;
    cards.delete(card);
    cards.forEach((other) => { if (other.index !== null && other.index > gone) other.index -= 1; });
    root.remove();
  } }, "Remove");
  root.append(summary,
    h("div", { class: "industry-head" }, settingsField("Name", name), settingsField("Points", points),
      settingsField("Industry codes (NAICS)", naics, "For the official numbers on the Industries tab.")),
    h("div", { class: "industry-lists" },
      settingsField("Words in a posting", terms, "One per line. Patterns work: \\b marks a word's edge."),
      settingsField("Employers", companies, "One per line. These always count."),
      settingsField("Skills it wants", wants, "One per line, to compare with your fact bank.")),
    h("label", { class: "check" }, anywhere, h("span", {}, "Keep jobs outside your area",
      h("span", { class: "muted hint" }, "When the employer is listed above, or one of the words is in the employer's name or the title. They're marked Outside your area, and the next board check finds them."))),
    skills,
    h("div", { class: "part-actions" }, part.save, part.status, remove), part.error);
  cards.add(card);
  settingsRedraw.push(() => { if (cards.has(card)) card.describe(); });
  card.describe();
  return root;
}

function rankingSection() {
  const cards = new Set();
  const industries = h("div", { class: "industries" });
  const addIndustry = (industry, index) => industries.append(industryCard(industry, index, cards));
  savedPromote().industry.forEach((industry, index) => addIndustry(industry, index));
  return [
    h("p", { class: "muted settings-lead" }, "Preferred cities and industries move postings up your prospects. A city written with its state also keeps the onsite jobs there that are outside your area."),
    h("details", { class: "more" }, h("summary", {}, "How this works"),
      h("p", { class: "muted" }, "A match adds points to a posting's priority, which only changes the order you and the daily run see things in. It brings back a posting the filters dropped only in a preferred city written with its state, or in an industry you keep anywhere, and marks it Outside your area. To count a city as local, add it under Where you'll work on the Profile tab. An industry counts when the employer is listed, a word is in the employer's name or the title, or the words appear often enough in the description. Filters and everything else stay in profile/search.toml. Saving here writes the [promote] section of that file out again in its usual layout, so comments of your own in that section are replaced. A setting there that this section doesn't show stops the save instead of being lost.")),
    pointsPanel(),
    citiesPanel(),
    h("div", { class: "settings-heading-row" }, h("h2", { class: "settings-heading" }, "Industries"),
      h("button", { class: "btn", type: "button", onclick: () => {
        addIndustry({}, null);
        industries.lastChild.querySelector("input").focus();
      } }, "Add an industry")),
    industries,
  ];
}

// ---- Dealbreakers ----
// What you'd rather not apply to, whatever else a posting has going for it. A job with one isn't judged or tailored
// unless you pick it. As you edit, the server works out what the rules on the page would hold back now, with the same
// code the daily run uses, so no count here is a guess. The whole section saves at once.

const SETTINGS_DEALBREAKERS = { id: "dealbreakers", label: "Dealbreakers" };
// How long typing pauses before the server is asked what the rules would hold back.
const DEALBREAKER_WAIT = 400;
const DEALBREAKER_RULES = ["places", "companies", "words", "ghost_jobs", "older_than_days", "min_pay", "contract"];

function dealbreakersSection() {
  const view = settings.dealbreakers;
  const saved = view.values;
  // Beside each rule, how many jobs it holds back now, once the server has said. Not the flags, whose one count could
  // only stand under the last of them: What these hold back now names each job and its flag (#665).
  const counts = Object.fromEntries(DEALBREAKER_RULES.map((rule) => [rule, h("span", { class: "muted hint dealbreaker-count" })]));
  const box = (checked) => h("input", { type: "checkbox", checked: checked === true });
  const lines = (values) => {
    const area = h("textarea", { rows: "5", spellcheck: "false" });
    area.value = values.join("\n");
    return area;
  };
  const ghost = box(saved.ghost_jobs);
  const contract = box(saved.contract);
  const older = h("input", { type: "number", min: "1", max: "3650", step: "1", value: saved.older_than_days ?? "", placeholder: "Off" });
  const pay = h("input", { type: "text", inputmode: "numeric", value: saved.min_pay ? String(saved.min_pay) : "", placeholder: "Off, or a figure such as 120k" });
  const places = lines(saved.places);
  const companies = lines(saved.companies);
  const words = lines(saved.words);
  const flags = view.flags.map((label) => ({ label, input: box(saved.flags.includes(label)) }));
  // A flag saved here that [scoring] no longer has can't be ticked, so a save here takes it out.
  const stale = saved.flags.filter((label) => !view.flags.includes(label));

  const collect = () => {
    const figure = payFigure(pay.value);
    if (Number.isNaN(figure)) throw new Error("Pay under takes a figure, such as 120k or 120,000.");
    return {
      places: settingsLines(places.value), companies: settingsLines(companies.value), words: settingsLines(words.value),
      ghost_jobs: ghost.checked, contract: contract.checked, older_than_days: settingsNumber(older),
      min_pay: figure === null ? null : Math.round(figure), flags: flags.filter((flag) => flag.input.checked).map((flag) => flag.label),
    };
  };

  const shown = h("div", { class: "dealbreaker-preview", "aria-live": "polite" }, h("p", { class: "muted" }, "Working out what these hold back…"));
  const drawPreview = (found, rules) => {
    for (const rule of DEALBREAKER_RULES) {
      const n = found.by_rule[rule] || 0;
      const set = Array.isArray(rules[rule]) ? rules[rule].length > 0 : Boolean(rules[rule]);
      counts[rule].textContent = set ? (n ? `Holds back ${plural(n, "job")} now.` : "Holds back nothing now.") : "";
    }
    const of = [];
    if (found.of.prospects) of.push(`${found.prospects} of ${plural(found.of.prospects, "prospect")}`);
    if (found.of.tailoring) of.push(`${found.tailoring} of the ${found.of.tailoring} being tailored`);
    const lead = !of.length ? "Nothing is waiting to be judged or tailored."
      : found.total ? `These hold back ${listed(of)}.` : "These hold back nothing that's waiting now.";
    const picked = found.picked ? ` ${found.picked === 1 ? "One is your pick, which goes" : `${found.picked} are your picks, which go`} ahead anyway.` : "";
    const ids = found.jobs.map((job) => job.id);
    fill(shown, h("p", {}, lead + picked),
      (found.notes || []).map((note) => h("p", { class: "muted hint settings-note" }, note)),
      found.jobs.length ? h("ul", { class: "local-list dealbreaker-jobs" }, found.jobs.map((job) => h("li", {},
        h("button", { class: "linkish", type: "button", onclick: () => openJob(job.id, ids) }, `${job.company}: ${job.title}`),
        h("span", { class: "muted" }, ` · ${job.status === "new" ? "Prospect" : "Being tailored"}${job.picked ? ", your pick" : ""} · ${job.labels.join(" · ")}`)))) : null,
      found.total > found.jobs.length ? h("p", { class: "muted hint" }, `And ${found.total - found.jobs.length} more.`) : null);
  };
  // Each edit asks again after a pause. An answer to an older edit that arrives late is dropped.
  let timer = null;
  let asked = 0;
  const preview = async () => {
    const mine = ++asked;
    let rules;
    let found;
    try {
      rules = collect();
      found = await api("/api/settings/dealbreakers/preview", { dealbreakers: rules });
    } catch (err) {
      if (mine === asked) fill(shown, h("p", { class: "error" }, err.message));
      return;
    }
    if (mine === asked && shown.isConnected) drawPreview(found, rules);
  };

  const root = h("div", { class: "dealbreakers" });
  const part = settingsPart(root, () => {
    if (!settings.dealbreakers.editable) throw new Error("This is the demo, so dealbreakers can't be saved here.");
    return ["/api/settings/dealbreakers", { version: settings.dealbreakers.version, dealbreakers: collect() }];
  }, () => preview());
  root.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(preview, DEALBREAKER_WAIT);
  });

  const hint = (text) => h("span", { class: "muted hint" }, text);
  const field = (label, input, text, rule) => h("label", {}, label, input, hint(text), counts[rule]);
  const check = (input, label, text, rule) => h("label", { class: "check" }, input, h("span", {}, label, hint(text), counts[rule]));
  fill(root,
    h("div", { class: "panel" }, h("h2", {}, "Listings"),
      h("div", { class: "option-fields" },
        check(ghost, "Possible ghost jobs", "Up a long time, reposted again and again, or saying it stays up for ongoing hiring, by the rules under [freshness] in search.toml.", "ghost_jobs"),
        check(contract, "Contract, temporary and part-time roles", "By the title, or the posting's own words, such as “contract-to-hire” or “Employment type: Part-time”.", "contract"),
        field("Posted more than this many days ago", older, "Counted from the first date on record, so a repost doesn't make an old job new. Empty is off.", "older_than_days"),
        field("Pay under, a year", pay, `Even the top of its range under this, in ${view.currency}. A posting that gives no pay isn't held back. Empty is off.`, "min_pay"))),
    h("div", { class: "panel" }, h("h2", {}, "Places, employers and words"),
      h("div", { class: "industry-lists" },
        field("Places", places, "One per line, such as Springfield, IL. A posting is held back only when every place it lists is one of these.", "places"),
        field("Employers", companies, "One per line, as whole words of the name: Spacely holds back Spacely Sprockets, Inc.", "companies"),
        field("Words or phrases", words, "One per line, each whole and in any case, in the title or the posting: on-call, or commission only.", "words"))),
    h("div", { class: "panel" }, h("h2", {}, "Flags"),
      h("p", { class: "muted hint" }, "The flags under [scoring] in search.toml mark a job, at a cost in points if you give them any, and leave the choice to you. Tick one to rule a job out instead."),
      flags.length ? h("div", { class: "option-fields" }, flags.map((flag) => h("label", { class: "check" }, flag.input, h("span", {}, flag.label))))
        : h("p", { class: "muted" }, "Your search has no flags under [scoring]."),
      stale.length ? h("p", { class: "muted hint" }, `Saved here, but no longer a flag under [scoring]: ${listed(stale)}. A save takes ${stale.length === 1 ? "it" : "them"} out.`) : null),
    h("div", { class: "part-actions" }, part.save, part.status), part.error,
    h("div", { class: "panel" }, h("h2", {}, "What these hold back now"),
      h("p", { class: "muted hint" }, "As the rules above stand, saved or not, among the prospects the daily run would judge and the drafts it would write."),
      shown));
  preview();
  return [
    h("p", { class: "muted settings-lead" }, "What you'd rather not apply to. A job with a dealbreaker stays in Prospects, marked Dealbreaker, but the daily run doesn't judge or tailor it and it isn't offered as a new listing. Picking a job, with Tailor on Prospects or Tailor it anyway once it's being tailored, overrides them all."),
    h("details", { class: "more" }, h("summary", {}, "How this works"),
      h("p", { class: "muted" }, "Dealbreakers change no score and drop nothing: Roles you want and Where you'll work still decide what's kept. A draft that's ready to send, or anything you've sent, is past the point they act on, so it's left alone. Prospects can show only the jobs without one, or only the ones held back. They're saved under [dealbreakers] in profile/search.toml a setting at a time, so the rest of the file and its comments stay as they are.")),
    view.editable ? null : h("p", { class: "callout" }, "This is the demo, so dealbreakers can't be saved here. What they'd hold back still shows as you change them."),
    root,
  ];
}

// Shows the section the address names, or the first when it names none that exists. Returns the one on show.
function pickSettingsSection() {
  const sections = [...document.querySelectorAll("#settings-form .settings-section")];
  if (!sections.length) return settingsAt;
  const named = sections.find((section) => section.dataset.section === settingsAt) || addressMatch(settingsAt, sections.map((section) => ({
    id: section.dataset.section, label: document.querySelector(`#settings-form .subnav button[data-section="${section.dataset.section}"]`)?.textContent || "",
    section })))?.section;
  // Only while Settings is on show: its data can come back after you've moved on.
  if (settingsAt && !named && tabs.some((t) => t.dataset.tab === "settings" && t.getAttribute("aria-current") === "page")) {
    addressMissed(settingsAt, "the first section of Settings");
  }
  const shown = named || sections[0];
  sections.forEach((section) => { section.hidden = section !== shown; });
  document.querySelectorAll("#settings-form .subnav button").forEach((button) => {
    if (button.dataset.section === shown.dataset.section) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  });
  const box = document.querySelector("#settings-form .subnav-select");
  if (box) box.value = shown.dataset.section;
  settingsAt = shown === sections[0] ? "" : shown.dataset.section;
  addressSettle("settings", settingsAt);
  return settingsAt;
}

// Called by showTab with whatever follows "settings/" in the address.
function settingsShow(at) {
  const moved = at !== settingsAt;
  settingsAt = at;
  const shown = pickSettingsSection();
  if (moved) window.scrollTo(0, 0);
  return shown;
}

function renderSettings() {
  dirtyParts.clear();
  markUnsaved();
  settingsRedraw.length = 0;
  Object.keys(settingsStatusBoxes).forEach((name) => delete settingsStatusBoxes[name]);
  const sections = [...settings.options.sections.map((section) => ({ ...section, body: optionsSection(section) })),
    { ...SETTINGS_RANKING, body: rankingSection() }, { ...SETTINGS_DEALBREAKERS, body: dealbreakersSection() }];
  // On a narrow window the sections are one box, as Profile's and Help's are.
  const box = h("select", { class: "subnav-select", "aria-label": "Section" }, sections.map((section) => h("option", { value: section.id }, section.label)));
  box.addEventListener("change", () => showTab(`settings/${box.value}`));
  fill($("settings-form"),
    h("div", { class: "subnav-side" }, box,
      h("nav", { class: "subnav", "aria-label": "Settings sections" }, sections.map((section) => h("button", {
        type: "button", "data-section": section.id, onclick: () => showTab(`settings/${section.id}`),
      }, section.label))),
      h("button", { class: "btn small", type: "button", onclick: reloadSettings, title: "Read the settings again, as after an edit by hand" }, "Reload")),
    h("datalist", { id: "model-options" }, MODEL_ALIASES.map((name) => h("option", { value: name }))),
    sections.map((section) => h("div", { class: "settings-section", "data-section": section.id, hidden: true }, section.body)));
  if (lookOn) lookSettings($("settings-form"));
  pickSettingsSection();
  drawSettingsStatus(null);
  loadSettingsStatus();
}

// The panel Go to sent you to, by its heading, until Settings has loaded: arriving draws it again (#664).
let settingsWanted = "";
let settingsLoading = false;

function openSetting(tab, title) {
  settingsWanted = title;
  showTab(tab);
  settingsJump();
}

function settingsJump() {
  const heading = settingsWanted && [...document.querySelectorAll("#settings-form .settings-section:not([hidden]) h2")].find((el) => el.textContent === settingsWanted);
  if (!settingsLoading) settingsWanted = "";
  if (!heading) return;
  heading.tabIndex = -1;
  heading.scrollIntoView({ block: "start" });
  heading.focus({ preventScroll: true });
}

// Reads Settings again and draws it, unless you began an edit while it was read, which drawing would lose. `discard` is
// Reload's, once you've said to.
async function loadSettings(discard = false) {
  settingsLoading = true;
  try {
    const found = await api("/api/settings");
    if (settings && dirtyParts.size && !discard) return;
    settings = found;
    renderSettings();
    $("settings-error").textContent = "";
  } catch (err) {
    $("settings-error").textContent = err.message;
  } finally {
    settingsLoading = false;
  }
  settingsJump();
}

function reloadSettings() {
  if (dirtyParts.size && !window.confirm("Discard the changes you haven't saved?")) return;
  loadSettings(true);
}

// ---- Runs you start yourself ----

const RUNS = {
  sweep: { button: "run-sweep", idle: "Check boards now", busy: "Checking boards…", name: "Board check" },
  claude: { button: "run-claude", idle: "Run Claude now", busy: "Claude is working…", name: "Claude run" },
  // Its button sits in the Being tailored column, so renderBoard draws it and renderRuns only reports on it.
  tailor: { button: "run-tailor", idle: "Tailor these now", busy: "Tailoring…", name: "Tailoring batch" },
  // Check all has its button on To do and on Ready to send, which draw it themselves.
  check: { busy: "Checking your drafts…", name: "Check of your drafts" },
  recheck: { busy: "Checking your drafts…", name: "Check of your ready drafts" },
};
const RUN_RESULT_SHOWN_FOR = 30 * 60e3;
const mailSends = () => Boolean(state && state.sends && state.sends.mail);
// What a board check uses, by the way mail is read now.
const sweepUses = (byClaude = mailSends()) => (byClaude ? "Reading the boards uses no AI; the mail check is a Claude Code run with your Gmail connector, which uses your Claude plan."
  : "It uses no AI.");
const SWEEP_TITLE = $("run-sweep").title;
// What every button that starts a board check says of it, since with Gmail it's a Claude run too.
const sweepTitle = () => (mailSends() ? `Read the job boards and check mail now. ${sweepUses()}` : SWEEP_TITLE);
let runWatch = null;
let runError = "";
// Why the last Run Claude now couldn't start, such as Claude Code signed out, which To do's Judge item says too.
let claudeRefused = "";

// Why this workspace can't start this kind of run at all yet, such as facts.md still being the example's.
function notReady(kind) {
  return (state.not_ready || {})[kind] || "";
}

// What Tailor these now would write: the jobs in line under Being tailored, but not a draft Claude is rewriting already.
// And that in words, for its tooltip and its question (#575).
const tailorNow = () => state.jobs.filter((j) => j.queue_place && !refreshing(j));
const tailorNowSaid = () => `${plural(tailorNow().length, "draft")} now`;

// Why Tailor these now can't start, or "". One held back by a dealbreaker, past its deadline or stuck waits until you
// pick it, so with only those there it would write nothing, after asking to use your Claude plan. A Claude run writes
// drafts too, so it waits.
function tailorWhy() {
  if (state.demo) return DEMO_NO_RUNS;
  const tasks = state.tasks || {};
  const why = notReady("tailor") || (tasks.claude && tasks.claude.state === "running" ? `${RUNS.claude.name} is going, and both write drafts, so this waits for it.` : "");
  if (why) return why;
  const waiting = state.jobs.some((j) => ["shortlisted", "needs_fix"].includes(j.status));
  return tailorNow().length || !waiting ? "" : "Nothing here is in line, so this would write nothing. Each job says what it waits for.";
}

// Why a run your limits hold would make no Claude call now, and until about when, or "". Its button stays in the tab
// order, says the limit is reached and, pressed, says why rather than asking a question whose answer is none (#586).
const LIMIT_REACHED = " (limit reached)";
const runHeld = (kind) => (["claude", "tailor"].includes(kind) && !state.demo && state.spend && state.spend.held) || "";

// Stop, for beside a run's progress wherever that shows, or once it's pressed, what the run waits for (#790). Null for a
// run that has none.
function runStop(kind) {
  const task = (state.tasks || {})[kind] || {};
  if (task.stopping) return h("span", { class: "run-stopping", tabindex: "-1" }, task.stopping);
  return task.stoppable ? h("button", { class: "btn small dismiss", type: "button", "aria-label": `Stop, ${RUNS[kind].name}`,
    onclick: (event) => stopRun(task.id, event.currentTarget) }, "Stop") : null;
}

// What a run is doing, a sentence of its own once what it waits for follows, and its Stop.
const runDoing = (kind) => {
  const { detail, stopping } = state.tasks[kind];
  return [stopping ? `${detail.replace(/[.\s]*$/, "")}. ` : `${detail} `, runStop(kind)];
};

// Pressed twice, it asks the same again, so nothing disables the button, which would lose focus. Focus goes to the words
// that take its place.
async function stopRun(id, button) {
  const box = button.closest("#runs, #stage-page");
  try {
    await api("/api/run/stop", { id });
  } catch (err) {
    toast(err.message);
  }
  await refresh();
  const said = box && box.querySelector(".run-stopping");
  if (said) said.focus({ preventScroll: true });
}

// The scheduled runs waiting their turn behind a pan or the other writing run, by kind, and not going yet.
function waitingRuns() {
  const tasks = state ? state.tasks || {} : {};
  const waiting = state ? state.waiting || {} : {};
  return Object.keys(RUNS).filter((kind) => waiting[kind] && !(tasks[kind] && tasks[kind].state === "running"));
}

// Why a run failed, short: the cause, that nothing was lost and the step that fits, for one that Claude failed. The
// detail of any other is short already (#600).
const claudeFailed = (task) => Boolean(task.problem && task.problem.kind === "claude_failed");
const failedSaid = (task) => (claudeFailed(task) ? `${task.problem.why}. ${task.problem.kept} ${task.problem.next}` : task.detail);

const runFailedSaid = (kind, task) => `${RUNS[kind].name} ${task.stopped ? "was stopped" : "failed"}: ${failedSaid(task)}`;

function renderRuns() {
  const tasks = state.tasks || {};
  const waits = waitingRuns();
  // Claude being signed out has its own line under these, with the button.
  const lines = runError && !saysSignedOut(runError) ? [h("span", { class: "alert" }, runError)] : [];
  if (runHeld("claude")) lines.push(h("span", {}, runHeld("claude")));
  let running = false;
  for (const [kind, run] of Object.entries(RUNS)) {
    const task = tasks[kind];
    const busy = Boolean(task && task.state === "running");
    running = running || busy;
    const button = $(run.button);
    if (button) {
      // The demo starts no runs, and a workspace still holding the example's facts starts no Claude runs, so their
      // buttons say why rather than asking to spend your Claude plan and then refusing.
      const why = notReady(kind);
      if (!("idleTitle" in button.dataset)) button.dataset.idleTitle = button.title;
      button.disabled = busy || Boolean(state.demo) || Boolean(why);
      const held = button.disabled ? "" : runHeld(kind);
      button.textContent = busy ? run.busy : `${run.idle}${held ? LIMIT_REACHED : ""}`;
      if (held) button.setAttribute("aria-disabled", "true");
      else button.removeAttribute("aria-disabled");
      button.title = state.demo ? DEMO_NO_RUNS : why || held || (kind === "sweep" ? sweepTitle() : button.dataset.idleTitle);
    }
    if (waits.includes(kind)) {
      const wait = state.waiting[kind];
      lines.push(h("span", {}, `${run.name} began waiting ${ago(wait.since)}: ${wait.detail}`));
      continue;
    }
    if (!task || (kind === "sweep" && sweepShownAbove(task))) continue;
    const ended = task.finished_at || task.started_at;
    if (busy) lines.push(h("span", {}, `${run.name}, started ${ago(task.started_at)}: `, runDoing(kind)));
    else if (task.state === "failed") {
      lines.push(h("span", { class: "alert" }, `${run.name} ${task.stopped ? "was stopped" : "failed"} ${ago(ended)}: ${failedSaid(task)}`));
      // The Claude run's detail is under its field report. A batch leaves none, so its own is folded here.
      if (claudeFailed(task)) lines.push(kind === "claude" ? h("span", {}, "The field report on To do has the details.")
        : h("details", {}, h("summary", {}, "What the batch did"), h("p", {}, task.problem.detail)));
      if (task.problem && task.problem.kind === "profile_changed") lines.push(profileChangeAnswers(kind, task, tasks));
    } else if (task.state === "cleared") {
      // One with no problem is a run that a copy of the database, put back, was made during (#798): nothing to say.
      if (task.problem && Date.now() - toDate(task.cleared_at).getTime() < RUN_RESULT_SHOWN_FOR) {
        lines.push(h("span", {}, `${run.name} stopped ${ago(ended)} for a change to profile/ you said was yours.`));
      }
    } else if (Date.now() - toDate(ended).getTime() < RUN_RESULT_SHOWN_FOR) {
      lines.push(h("span", {}, `${run.name} ${task.by_you ? "stopped" : "finished"} ${ago(ended)}. ${kind === "claude" ? "Its field report is on the To do page." : task.detail}`));
    }
  }
  refillFold($("runs"), lines.flatMap((line, index) => (index ? [h("br"), line] : [line])));
  // With Gmail as your mail, Check boards now starts a Claude run on it, so what that sends is said beside it (#542).
  const sweepSends = $("sweep-sends");
  if (sweepSends) {
    sweepSends.hidden = !mailSends();
    fill(sweepSends, mailSends() ? ["Check boards now also checks your mail through Claude Code and your Gmail connector, "
      + "which uses your Claude plan. ", sendsLine("mail")] : []);
  }
  // The mark beside the title throws sparks while anything runs, and only glints now and then otherwise.
  $("mark").classList.toggle("working", running);
  // While something is running, look again soon so its progress and its results show up: a job's own run too, such as
  // an interview prep brief started from the Interviewing page, whose end is said there (r4 QA 1).
  clearTimeout(runWatch);
  if (running || signInWaits() || (state.jobs || []).some(working)) runWatch = setTimeout(look, 5000);
  // A waiting run starts by itself, so look now and then for it to.
  else if (waits.length) runWatch = setTimeout(look, 15000);
}

// Each run's question and what it does, which the estimate goes between (#574).
const RUN_QUESTIONS = {
  claude: [() => "Have Claude judge the new postings and tailor the best ones now?", "It can take a while and uses your Claude plan. Each draft still has to pass the assay."],
  tailor: [() => `Have Claude write ${tailorNowSaid()}?`, "It uses your Claude plan. Each draft still has to pass the assay."],
};
// The question, then the estimate, what the run does, the rest of the estimate and what it sends.
const runQuestion = (kind) => (RUN_QUESTIONS[kind] ? `${RUN_QUESTIONS[kind][0]()}${spendLead(kind)}\n\n${RUN_QUESTIONS[kind][1]}${spendSaid(kind)}${sendsSaid(kind)}` : "");

// A writing run stops when something under profile/ changes while Claude writes. When the change was yours, these say
// so: that one warning clears and the job's timeline keeps that you said it. Again also starts the same kind of run.
// A line under Confirmed lines the dashboard didn't write needs the code first (#434): its prompt is kept here, by the
// run it's for, so the status line drawing itself again doesn't lose what you typed.
let acceptPrompt = null;
function profileChangeAnswers(kind, task, tasks) {
  const writing = ["claude", "tailor"].find((other) => tasks[other] && tasks[other].state === "running");
  const why = state.demo ? DEMO_NO_RUNS : notReady(kind)
    || (writing ? `${RUNS[writing].name} is going, and both write drafts, so this waits for it.` : "");
  const asking = acceptPrompt && acceptPrompt.id === task.id;
  const held = why ? "" : runHeld(kind);
  const answers = h("span", { class: "row run-answers" },
    h("button", { class: "btn small", type: "button", disabled: asking, title: "Clear this warning. The job's timeline keeps that you said so.",
      onclick: () => acceptProfileChange(kind, task, false) }, "I made this change"),
    h("button", { class: "btn small", type: "button", disabled: asking || Boolean(why),
      "aria-disabled": held ? "true" : null, title: why || held || "Clear this warning and start the run again. Uses your Claude plan.",
      onclick: () => (held ? toast(held) : acceptProfileChange(kind, task, true)) },
    `${kind === "tailor" ? "I made it, tailor again" : "I made it, run Claude again"}${held ? LIMIT_REACHED : ""}`));
  return asking ? h("span", { class: "stack" }, answers, acceptPrompt.el) : answers;
}

async function acceptProfileChange(kind, task, retry) {
  if (retry && !window.confirm(runQuestion(kind))) return;
  runError = "";
  const send = async (requestId, code) => {
    await api("/api/run/accept", { id: task.id, retry, request_id: requestId, code });
    acceptPrompt = null;
  };
  try {
    await send(null, null);
  } catch (err) {
    if (err.status === 428) {
      const prompt = codePrompt(err.data, async (requestId, code) => { await send(requestId, code); await refresh(); },
        () => { acceptPrompt = null; renderRuns(); });
      acceptPrompt = { id: task.id, el: prompt };
      renderRuns();
      return;
    }
    runError = err.message;
  }
  await refresh();
}

async function startRun(kind) {
  if (runHeld(kind)) return toast(runHeld(kind));
  if (RUN_QUESTIONS[kind] && !window.confirm(runQuestion(kind))) return;
  runError = "";
  if (kind === "claude") claudeRefused = "";
  try {
    runsStarted[kind] = (await api("/api/run", { kind })).id;
  } catch (err) {
    runError = err.message;
    if (kind === "claude") claudeRefused = saysSignedOut(err.message) ? SIGNED_OUT_SAID : err.message;
  }
  await refresh();
  // A run pressed from To do or Profile that couldn't start says why there, not only behind the status line.
  if (runError) toggleStatus(true);
}

// One of Pyrite's own health checks, by id, or undefined before the server sends them.
function healthCheck(id) {
  return ((state && state.health && state.health.checks) || []).find((check) => check.id === id);
}

// Whether a check says that a run has gone on past its limit and its process is still there.
const mayBeStuck = (check) => check && check.cause === "silent";

// Pyrite's own health, in the status pop-up: a line for each check that warns or fails. A failure counts as a problem
// on the status line, as a failed run does, and so does a run that may be stuck, since it holds up what comes next (#915). A run that failed is said by the runs line above, so it isn't said twice, nor
// are the calls to Claude that failed it (#600). Calls that failed since, or for one job, are another's to say (#618).
function renderHealth() {
  const saidAbove = (check) => Object.keys(RUNS).some((kind) => {
    const task = (state.tasks || {})[kind];
    return task && task.state === "failed" && claudeFailed(task) && task.id === check.task;
  });
  const checks = ((state.health && state.health.checks) || []).filter((check) =>
    ["warn", "fail"].includes(check.state) && !(["pan", "run"].includes(check.id) && check.cause === "failed")
    && !(check.id === "claude" && (saidAbove(check) || (signInNow() && signInNow().out))));
  const lines = checks.map((check) => h("span", { class: check.state === "fail" || mayBeStuck(check) ? "alert" : "caution" },
    `${check.label}: ${check.detail}${check.since ? ` Noticed ${ago(check.since)}.` : ""}`));
  // A fold's contents may be a control you're about to press, so it's drawn again only when what it says has changed.
  const out = signInNow() && signInNow().out && (signInNow().used || signedOutMet) ? signInNow() : null;
  const says = JSON.stringify([out, lines.map((line) => line.textContent)]);
  if ($("health").dataset.said === says) return;
  $("health").dataset.said = says;
  fillKeepingSignIn($("health"), out ? [h("span", { class: "alert" }, "Claude is signed out."), signInControl(out, false)] : null,
    lines.flatMap((line, index) => (index ? [h("br"), line] : [line])));
}

// What the page says of the letter keys follows the setting (#581): the shortcuts named to a screen reader. The buttons
// in a job's panel say theirs as it's drawn.
function renderLetterKeys() {
  const on = letterKeys();
  if (on) $("help-keys").setAttribute("aria-keyshortcuts", "Shift+Slash");
  else $("help-keys").removeAttribute("aria-keyshortcuts");
  $("radar-search").title = on ? "Shortcut: /" : "";
}

// ---- What ended since the last look (#576, #577) ----
// What was going at the last look: each run by kind, with its id, and each job's interview prep. A run or brief that's
// gone from it since has ended, and that's said once, by the look that first sees it. A kept copy of an older page says
// nothing, since what it shows going may have ended long ago, and the first look only notes what's going.
let goingSeen = null;
// The runs started here that no look has seen since, each by its id. A short one, such as a check of two drafts, can be over
// by the first look, and how it went is said all the same. And the last of each kind whose end was said, so it's said once.
const runsStarted = {};
const runsSaid = {};
// Where focus goes in the panel when it's next drawn for this job, such as the brief that was just written.
let focusOnOpen = null;

// Where focus was before the page was drawn again: lost on the page itself, on the Judge item a run was started from,
// or on a run's own button or the status line's details. Anywhere else is somewhere you went, and it stays there.
function focusAtRun() {
  const had = document.activeElement;
  if (focusLost()) return "lost";
  if (had.closest("#orders li[data-key^='Judge|']")) return "judge";
  if (Object.values(RUNS).some((run) => had.id === run.button) || $("status-pop").contains(had)) return "button";
  return "";
}

function sayWhatEnded(focusWas) {
  if (keptAt) return;
  const tasks = state.tasks || {};
  const going = {
    runs: Object.fromEntries(Object.keys(RUNS).filter((kind) => tasks[kind] && tasks[kind].state === "running").map((kind) => [kind, tasks[kind].id])),
    preps: new Set(state.jobs.filter(prepping).map((job) => job.id)),
    refreshes: new Set(state.jobs.filter(refreshing).map((job) => job.id)),
    notes: new Set(state.jobs.filter(noting).map((job) => job.id)),
  };
  const seen = goingSeen;
  goingSeen = going;
  Object.keys(RUNS).filter((kind) => tasks[kind]).forEach((kind) => {
    const { id } = tasks[kind];
    const started = runsStarted[kind] === id;
    if (id >= runsStarted[kind]) delete runsStarted[kind];
    if (going.runs[kind] || runsSaid[kind] === id || !(started || (seen && seen.runs[kind]))) return;
    runsSaid[kind] = id;
    runEnded(kind, tasks[kind], focusWas);
  });
  if (!seen) return;
  [...seen.preps].filter((id) => !going.preps.has(id)).forEach((id) => {
    const job = state.jobs.find((j) => j.id === id);
    if (job) prepEnded(job);
  });
  [...(seen.refreshes || [])].filter((id) => !going.refreshes.has(id)).forEach((id) => {
    const job = state.jobs.find((j) => j.id === id);
    if (job) refreshEnded(job);
  });
  [...(seen.notes || [])].filter((id) => !going.notes.has(id)).forEach((id) => {
    const job = state.jobs.find((j) => j.id === id);
    if (job) noteEnded(job);
  });
}

// Facts picked for a note, or not, said wherever you are. With its job's panel open, focus that was on "Picking" or lost goes
// to the note once the panel is drawn with it, never from something you've gone on to.
function noteEnded(job) {
  const run = job.note_run || {};
  if (!["done", "failed"].includes(run.state)) return;
  const name = `${job.company}: ${job.title}`;
  announce(run.state === "failed" ? `Picking facts for the note for ${name} stopped: ${run.detail}` : `The note for ${name}, on Overview under Reaching out: ${run.detail}`);
  const had = document.activeElement;
  if (openJobId === job.id && (focusLost() || had.matches("#reaching-out .note-going"))) {
    focusOnOpen = { id: job.id, selector: "#reaching-out .note-draft" };
  }
}

// A rewrite's end said wherever you are, kept or not, with what it said (r4 QA 13).
const REWRITE_NAMES = { resume: "Refresh resume", letter: "Refresh cover letter", again: "Draft again" };
function refreshEnded(job) {
  const run = job.refresh || {};
  if (!["done", "failed"].includes(run.state)) return;
  const label = REWRITE_NAMES[run.which] || "The rewrite";
  announce(`${label} for ${job.company}: ${job.title} ${run.state === "failed" ? "failed" : "finished"}. ${run.detail || ""}`.trim());
  // Still where the rewrite left you, on the note that it was going, you're put on the verdict that took the note's place,
  // or on why it failed (#710). Scrolled on to read something else, you stay there and only the keyboard's place moves.
  const going = openJobId === job.id && drawerTab === "documents" && $("drawer").querySelector(".refresh-going");
  if (!going || !(focusLost() || document.activeElement === going)) return;
  const [box, panel] = [going, $("drawer")].map((el) => el.getBoundingClientRect());
  focusOnOpen = { id: job.id, selector: `#job-panel-documents ${run.state === "failed" ? ".refresh-failed" : ".verdict"}`,
    toFix: true, stay: box.bottom <= panel.top || box.top >= panel.bottom };
}

// What Tailor these now made, by the drafts checked since it started: which can go and which are blocked, with no usage
// figures, which Sources has (#684). "" when it wrote none, and the run's own words say why.
function batchSaid(task, jobs) {
  const made = jobs.filter((job) => !job.applied_at && job.check_result && toDate(job.check_result.checked_at) >= toDate(task.started_at));
  const [ready, blocked] = ["ready", "needs_fix"].map((status) => made.filter((job) => job.status === status));
  if (!ready.length && !blocked.length) return "";
  const are = (count) => `${count} ${count === 1 ? "is" : "are"}`;
  const drafts = (some) => `${plural(some.length, "draft")} ${some.length === 1 ? "is" : "are"}`;
  const said = ready.length === 1 && !blocked.length ? `${ready[0].company} is ready to send.`
    : blocked.length === 1 && !ready.length ? `${blocked[0].company}'s draft is blocked by the fact check.`
    : !ready.length ? `${drafts(blocked)} blocked by the fact check.`
    : `${drafts(ready)} ready to send${blocked.length ? `, ${are(blocked.length)} blocked` : ""}.`;
  // Those it was asked for and didn't write, such as past its limit or where Claude failed.
  const [, wrote, asked] = /Tailored (\d+) of (\d+) waiting/.exec(task.detail || "") || [0, 0, 0];
  const left = asked - wrote;
  return left > 0 ? `${said} ${plural(left, "draft")} ${left === 1 ? "wasn't" : "weren't"} written; Sources says why.` : said;
}

// A run's end in a line: what it made, or that it failed and why, as To do's Judge item and the status line say. Focus
// that was on the Judge item, lost, or on the run's button goes to what the run made, not to whatever item took the
// Judge item's place: the field report on To do, or Ready to send on the Pipeline and on an emptied Being tailored.
function runEnded(kind, task, focusWas) {
  const run = RUNS[kind];
  if (task.state === "failed") {
    announce(runFailedSaid(kind, task));
    return;
  }
  if (task.state !== "done") return;
  if (CHECKS.includes(kind)) {
    // To do has it in words over its list. Anywhere else it shows for a moment, which is read out too.
    if ($("view-todo").hidden) toastInTurn(task.detail);
    else announce(task.detail);
    return;
  }
  const report = state.briefing;
  const ours = kind === "claude" && report && task.started_at && toDate(report.ts) >= toDate(task.started_at);
  const ended = task.by_you ? "stopped" : "finished";
  if (kind === "claude") announce(`${run.name} ${ended}${ours && report.said ? `: ${report.said}` : ""}. The field report is on To do.`);
  else {
    const said = kind === "tailor" ? batchSaid(task, state.jobs) : "";
    announce(said || `${run.name} ${ended}: ${task.detail}`);
    if (said) toastInTurn(said, false);
  }
  if (!focusWas) return;
  const target = kind === "claude" && !$("view-todo").hidden && ours ? $("briefing")
    : !$("view-pipeline").hidden ? $("board").querySelector(`.column[data-column="${COLUMNS.findIndex((c) => c.slug === "ready")}"] h3`)
    : !$("view-stage").hidden ? $("stage-page").querySelector(".to-ready") : null;
  if (!target) return;
  target.scrollIntoView({ block: "nearest" });
  target.focus();
}

// An interview prep brief written, or not, said wherever you are; with its job's panel open, focus goes to the brief
// once the panel is drawn with it (#577).
function prepEnded(job) {
  const result = job.prep || {};
  const name = `${job.company}: ${job.title}`;
  if (result.state === "failed") {
    announce(`Interview prep for ${name} failed: ${result.detail}`);
    return;
  }
  briefsOpen.add(job.id);
  if (openJobId === job.id) {
    announce(`Interview prep brief written for ${name}. It's on Documents.`);
    focusOnOpen = { id: job.id, selector: "#prep-brief .prep-brief-text summary" };
    return;
  }
  // On the Interviewing page, Read the brief is right there, where the note it was being written was (r4 QA 1). Focus
  // moves to it only from that note, or from nowhere, never from something you've gone on to.
  if (stageOnShow() === "interviewing") {
    announce(`Interview prep brief written for ${name}. Read the brief is here, on this page.`);
    const had = document.activeElement;
    if (focusLost() || had.matches(`.interviewing-writing[data-writing="${job.id}"]`)) {
      focusWhenDrawn(`.interviewing-read[data-read="${job.id}"]`);
    }
    return;
  }
  announce(`Interview prep brief written for ${name}. It's on Documents.`);
}

// Focus on what `selector` finds once the page has drawn it, which may take a fetch, unless focus has gone on to
// something else meanwhile. Gives up after a while.
function focusWhenDrawn(selector, ms = 15000) {
  const from = document.activeElement;
  const until = Date.now() + ms;
  const look = () => {
    const now = document.activeElement;
    if (now !== from && !focusLost() && !now.matches(".interviewing-writing")) return;
    const found = document.querySelector(selector);
    if (found && found.offsetParent !== null) {
      found.scrollIntoView({ block: "nearest" });
      found.focus();
      return;
    }
    if (Date.now() < until) setTimeout(look, 150);
  };
  setTimeout(look, 0);
}

// Whether a refresh the page made by itself left a view as it was, for you to finish with it.
let drawOwed = false;
let pressing = false;  // Whether the mouse, or a finger, is down.

// The view on show while text on it is selected, or something in it is being pressed: drawn again, it would drop the
// selection, or lose the press.
function viewInHand() {
  const view = document.querySelector(".view:not([hidden])");
  const picked = document.getSelection();
  return view && (pressing || (picked && !picked.isCollapsed && picked.getRangeAt(0).intersectsNode(view))) ? view.id : "";
}

function drawIfOwed() {
  if (drawOwed && !viewInHand()) render();
}
document.addEventListener("selectionchange", drawIfOwed);
document.addEventListener("pointerdown", (event) => { pressing = event.button === 0; }, true);
// Once its click has been, which comes right after.
const letGo = () => {
  pressing = false;
  drawIfOwed();
};
["pointerup", "pointercancel"].forEach((up) => window.addEventListener(up, () => setTimeout(letGo), true));
// The page never hears of a press let go over a menu or in another window (#908).
window.addEventListener("contextmenu", letGo, true);
window.addEventListener("blur", letGo);

// `byItself` is for a refresh nobody pressed for, which waits for the view in your hands. The rest of the page is drawn.
function render(byItself = false) {
  const inHand = byItself ? viewInHand() : "";
  drawOwed = Boolean(inHand);
  const draw = (view, ...parts) => { if (view !== inHand) parts.forEach((part) => part()); };
  const focusWas = focusAtRun();
  $("demo-tag").hidden = !state.demo;
  renderLetterKeys();
  // The copy from last time can't say whether setup is still needed, so that waits for the server.
  if (!keptAt) offerSetup();
  signedOutOver();
  renderTitle();
  renderSweep();
  renderRuns();
  renderHealth();
  renderSpendWeek();
  renderStatus();
  draw("view-todo", renderKpis, renderCheckSaid, renderOrders);
  renderRail();
  draw("view-pipeline", renderBoard);
  draw("view-stage", renderStage);
  draw("view-radar", renderRadar);
  draw("view-companies", renderCompanies);
  draw("view-archive", renderArchive);
  draw("view-sources", renderSources);
  sayWhatEnded(focusWas);
  signInMoved();
}

// The browser tab names the view, then the app, which index.html names (#591). The to-do count is in it whichever view is
// on show, so a background tab says when something needs you, as the rail does.
const APP_NAME = document.title;
function renderTitle() {
  const tab = tabs.find((t) => t.hasAttribute("aria-current")) || tabs[0];
  const company = !$("view-companies").hidden && companyNamed(companyAt);
  const view = stageOnShow() ? stageColumn(stageAt).title : company ? company.name : tab.querySelector(".rail-label").textContent;
  const todo = state ? todoCounts().now : 0;
  document.title = `${!todo ? view : tab === tabs[0] ? `${view} (${todo})` : `(${todo}) ${view}`} · ${APP_NAME}`;
}

// The last state the server sent, kept in this browser so the next load shows it at once while the server works out the
// latest, which takes several seconds after a restart. Without storage the page waits for the server, as it always did.
// It's kept under the workspace's name, since every workspace is served on one address (#825).
const LAST_STATE = "pyrite.last-state";
const lastState = () => `${LAST_STATE}.${document.documentElement.dataset.workspace}`;

// Takes the copies out of the browser, but for the one named `but`. There's room for one, so another workspace's goes,
// and so does one from before they had names.
function dropKept(but = "") {
  try {
    Array.from({ length: localStorage.length }, (_, at) => localStorage.key(at)).filter((name) => name.startsWith(LAST_STATE) && name !== but)
      .forEach((name) => localStorage.removeItem(name));
  } catch (err) { /* A browser that keeps nothing has none. */ }
}

// The jobs with each field's name written once and not again in every row, which is over half of what they take. A few
// thousand fit in the 5 million characters a browser keeps for a page (#801). Rows are packed with those of the same fields.
function packJobs(jobs) {
  const shapes = new Map();
  const rows = jobs.map((job) => {
    const keys = Object.keys(job);
    const name = keys.join();
    if (!shapes.has(name)) shapes.set(name, { at: shapes.size, keys });
    return [shapes.get(name).at, ...Object.values(job)];
  });
  return { shapes: [...shapes.values()].map((shape) => shape.keys), rows };
}

const unpackJobs = ({ shapes, rows }) => rows.map(([at, ...values]) => Object.fromEntries(shapes[at].map((key, i) => [key, values[i]])));

function keepState() {
  dropKept(lastState());
  try {
    localStorage.setItem(lastState(), JSON.stringify({ at: new Date().toISOString(), state: { ...state, jobs: packJobs(state.jobs) } }));
  } catch (err) {
    // Full or turned off: the next load waits for the server instead, rather than draw an older copy (#818).
    dropKept();
  }
}

function keptState() {
  const kept = JSON.parse(localStorage.getItem(lastState()) || "null");
  // One an older Pyrite kept has its jobs as they came.
  if (kept && kept.state && kept.state.jobs && kept.state.jobs.rows) kept.state.jobs = unpackJobs(kept.state.jobs);
  return kept;
}

function showKept() {
  try {
    const kept = keptState();
    if (!kept || !kept.state || !kept.at) return;
    state = kept.state;
    keptAt = kept.at;
    render();
  } catch (err) {
    // A copy an older Pyrite kept may not draw. Then the page waits for the server, as with none.
    state = null;
    keptAt = null;
    dropKept();
  }
}

// The dashboard that answered this page's first fresh state, and the commit it started on. One that answers later with
// another has restarted, such as after it installed an update automatically, and its code may not match this page's
// scripts, so the page reloads onto it.
let pageServer = null;
let pageCode = null;

// Whether anything typed and not saved would go with the page: closing the tab asks, and a restart waits for it (#783).
// Text in Work search's forms waits for it to be turned on again, and holds nothing up while no page shows it.
const draftsOnShow = () => [...drafts.keys()].some((id) => !(state && state.work_search_on === false && String(id).startsWith("work-")));
// A posting typed or pasted into Add a posting counts while its dialog is closed too, since it's there when you open it again.
const addTyped = () => ["url", "company", "title", "location", "description"].some((name) => $(`add-${name}`).value.trim());
const unsavedWork = () => Boolean(dirtyParts.size || draftsOnShow() || addTyped() || profileTextOpen() || profilePending || profileTyping() || profileAnswersHeld());

// Whether the page is reloading onto a restarted dashboard. Not while you have changes you haven't saved or a dialog
// open, which a reload would lose: the next refresh tries again. Nor while the page follows a restart of its own.
function followRestart(fresh) {
  if (!fresh.server) return false;
  if (pageServer === null) {
    pageServer = fresh.server;
    pageCode = fresh.code;
    return false;
  }
  if (fresh.server === pageServer || updateGoing || setupGoing) return false;
  if (unsavedWork() || document.querySelector("dialog[open]")) return false;
  if (fresh.code && pageCode && fresh.code !== pageCode) {
    const said = `The dashboard restarted on newer code, from ${pageCode} to ${fresh.code}, so the page reloaded.`;
    try { sessionStorage.setItem(UPDATED, said); } catch (err) { /* The toast after the reload is a nicety. */ }
  }
  location.reload();
  return true;
}

let shownPutBack = false;

async function refresh(byItself = false) {
  const asked = ++stateAsked;
  const changes = changesMade;
  stateSkipped = false;
  let fresh;
  try {
    fresh = await api("/api/state");
  } catch (err) {
    // One older than the answer drawn failed before that answer came, so it says nothing about now.
    if (asked < stateDrawn) return;
    $("sweep").textContent = err.message;
    renderStatus(err.message);
    // Newer code has moved the database on, so the button that restarts onto it is looked for now, not in an hour (#246).
    if (err.data && err.data.newer) checkUpdate();
    // With nothing to draw until a copy of the database is put back, the page opens where that's done, once (#797).
    if (err.data && err.data.put_back && (!state || keptAt) && !shownPutBack) {
      shownPutBack = true;
      location.hash = "#profile/workspace";
    }
    return;
  }
  // Left out: an answer older than the one drawn, and one asked for before a change went through while a later one
  // is on its way. Either says what was there before.
  if (asked < stateDrawn || (changes < changesMade && asked < stateAsked)) return;
  if (changes < changesMade && refreshComing) return void (stateSkipped = true);
  stateDrawn = asked;
  state = fresh;
  keptAt = null;
  if (followRestart(state)) return;
  try {
    render(byItself);
    keepState();
    workFollow();
  } catch (err) {
    // The server answered, so it isn't what's wrong (#850).
    console.error(err);
    const said = "The page couldn't be drawn, though Pyrite is running. Reload it to try again.";
    $("sweep").textContent = said;
    renderStatus(said);
  }
}

// The page's own look at the server, every so often and when you come back to it. A panel left open is drawn again when
// its job has moved or its check says something else, as after one that ran by itself (#667): it went on saying the
// assay passed a draft that was blocked by then.
async function look() {
  await refresh(true);
  const id = openJobId;
  const job = id && state && state.jobs.find((j) => j.id === id);
  // One with something just finished to show, such as a rewrite, is drawn at once, so nothing moves you to it later on.
  if (job && (panelMoved(job) || (focusOnOpen && focusOnOpen.id === id))) await redrawKeeping(id);
}

// What the open panel was drawn with, kept by openJob().
let panelDrawn = { says: "", verdict: "" };
const panelSays = (job) => JSON.stringify([job.status, job.verdict || "", job.changed_since_check || []]);
// A short row says only where its job stands (#801).
const panelMoved = (job) => (job.short ? JSON.parse(panelDrawn.says || "[]")[0] !== job.status : panelSays(job) !== panelDrawn.says);

// ---- Job drawer ----

// The panel's buttons stay disabled while a request is out, so a second click can't send it twice.
// `buttonsHeld` counts those requests: the panel is drawn again once each is answered.
let buttonsHeld = 0;

async function holdButtons(root, work) {
  const held = [...root.querySelectorAll("button:not(:disabled)")];
  held.forEach((button) => { button.disabled = true; });
  buttonsHeld += 1;
  try {
    return await work();
  } finally {
    buttonsHeld -= 1;
    held.forEach((button) => { button.disabled = false; });
  }
}

// What you've typed into a job's panel and not saved, by job and field. Redrawing the panel, Next or Close
// would otherwise throw it away. It lives only as long as the page.
const drafts = new Map();

// What was saved when each unsaved edit began, by job and field. A save sends it, as `was`, and the server refuses the
// save if another tab has saved over it since (409). A redraw from a newer copy, after some other save in the panel,
// doesn't move it: what you typed started from the older text.
const draftBases = new Map();

// Notes `base` as where the edit of `key` began, once it's unsaved, and forgets it once it's saved or put back.
function holdBase(id, key, base, unsaved) {
  const bases = draftBases.get(id) || {};
  if (!unsaved) delete bases[key];
  else if (!(key in bases)) bases[key] = base;
  if (Object.keys(bases).length) draftBases.set(id, bases);
  else draftBases.delete(id);
}

// Has the edit of `key`, if it's still unsaved, begin from `base` instead, which a save has just put on file.
function moveBase(id, key, base) {
  const bases = draftBases.get(id);
  if (bases && key in bases) bases[key] = base;
}

// What the edit of `key` began from, or `saved` for one with no unsaved edit.
function draftBase(id, key, saved) {
  const bases = draftBases.get(id);
  return bases && key in bases ? bases[key] : saved;
}

// The same for a box keepDraft() keeps, which knows what's on file for it.
const boxBase = (id, field, el) => draftBase(id, field, el.filed);

// The next step as the edit of it began, text and date, sent as `was` with a save of it (#341).
const nextStepBase = (id, text, day) => ({ text: boxBase(id, "nextText", text), date: boxBase(id, "nextDate", day) });

const drafted = (id, ...fields) => fields.some((field) => field in (drafts.get(id) || {}));

// Text as a box holds it: another system's line endings are plain newlines there.
const boxText = (text) => text.replace(/\r\n?/g, "\n");

// Keeps what's typed in `el` as the unsaved text of `field`, and shows it, or `saved`, what's on file, with none. One
// job's box can be on the page twice, in its panel and on a stage's page: they show one text. `status` says it's unsaved.
function keepDraft(id, field, el, saved, status) {
  const key = draftKey(id, field);
  // Saved as typed since, such as in another tab, it isn't unsaved any more. While a save of it is out, what's on file is
  // about to change, so typing back to that is an edit like any other.
  if ((drafts.get(id) || {})[field] === boxText(saved) && !savesOut.has(key)) forgetDraft(id, [field]);
  const draft = drafts.get(id) || {};
  el.value = field in draft ? draft[field] : saved;
  el.filed = saved;
  el.dataset.draft = key;
  el.addEventListener("input", () => {
    const now = drafts.get(id) || {};
    if (el.value === boxText(el.filed) && !savesOut.has(key)) delete now[field];
    else now[field] = el.value;
    holdBase(id, field, el.filed, field in now);
    if (Object.keys(now).length) drafts.set(id, now);
    else drafts.delete(id);
    draftBoxes(id, field).forEach((box) => {
      if (box === el) return;
      box.value = el.value;
      box.dispatchEvent(new Event(DRAFT_MOVED));
    });
  });
  if (status) sayUnsaved(status, id, { [field]: el });
}

// Has `status` say whether any of `boxes`, by field, holds text that isn't saved.
function sayUnsaved(status, id, boxes) {
  const show = () => { status.textContent = drafted(id, ...Object.keys(boxes)) ? "Not saved yet" : ""; };
  Object.values(boxes).forEach((el) => ["input", DRAFT_MOVED].forEach((type) => el.addEventListener(type, show)));
  show();
}

function forgetDraft(id, fields) {
  fields.forEach((field) => holdBase(id, field, null, false));
  const draft = drafts.get(id);
  if (!draft) return;
  fields.forEach((field) => { delete draft[field]; });
  if (!Object.keys(draft).length) drafts.delete(id);
}

// ---- A save on its way ----
// A save covers what was in its boxes at the press. What's typed after that stays as an unsaved change, which began from
// what the save put on file, and the boxes are never locked for it.

// What a box hears when what's unsaved in it changed other than by typing in it.
const DRAFT_MOVED = "draftmoved";
const draftKey = (id, field) => `${id}/${field}`;
const draftBoxes = (id, field) => document.querySelectorAll(`[data-draft="${CSS.escape(draftKey(id, field))}"]`);

// The last save on its way for each box, by draftKey(), as a promise of its being over.
const savesOut = new Map();
const savesLanded = new Map(); // How many of each job's have.

// Boxes for something to log or to ask for, which are empty again once it's sent. The rest hold what's on file.
const SENT_BOXES = /^(update|acceptNote|rewriteAsk|outreach\w+|person\w+|round(Day|Time|Kind|Who))$/;
const SENT_FORMS = /^(work-log$|company-add$|company:|local-tax$)/;

// Does `send`, which stores what's in the boxes of `fields`, and drops what it stored from what's unsaved. A second save
// of the same box waits for the first, so they land in the order you pressed them and neither is taken for a clash.
async function saveDrafts(id, fields, send) {
  const typed = { ...drafts.get(id) };
  const keys = fields.map((field) => draftKey(id, field));
  const sending = Promise.all(keys.map((key) => savesOut.get(key))).then(send).then((answer) => {
    draftsLanded(id, fields.filter((field) => field in typed), typed, (field) => savesOut.get(draftKey(id, field)) !== over);
    return answer;
  });
  const over = sending.then(() => {}, () => {});
  keys.forEach((key) => savesOut.set(key, over));
  try {
    return await sending;
  } finally {
    keys.forEach((key) => { if (savesOut.get(key) === over) savesOut.delete(key); });
    // Typed back to where it began while that was out, and it's still what's on file.
    fields.forEach((field) => {
      const now = drafts.get(id) || {};
      const base = draftBase(id, field, null);
      if (field in now && !savesOut.has(draftKey(id, field)) && base !== null && now[field] === boxText(base)) forgetDraft(id, [field]);
      draftBoxes(id, field).forEach((box) => box.dispatchEvent(new Event(DRAFT_MOVED)));
    });
  }
}

// `later` says whether another save of a field is still to land, whose text will be what's on file then.
function draftsLanded(id, fields, typed, later) {
  savesLanded.set(id, (savesLanded.get(id) || 0) + 1);
  fields.forEach((field) => {
    const sent = SENT_BOXES.test(field) || SENT_FORMS.test(id);
    const boxes = [...draftBoxes(id, field)];
    const now = drafts.get(id) || {};
    if (now[field] === typed[field] && (sent || !later(field))) {
      forgetDraft(id, [field]);
      if (sent) boxes.forEach((box) => { box.value = box.filed; });
    }
    if (sent) return;
    moveBase(id, field, typed[field]);
    boxes.forEach((box) => { box.filed = typed[field]; });
  });
}

// ---- One press that records something ----
// The presses on their way, so one made again, by a double click, a key held down or a button the page has drawn since,
// is sent once. `what` tells one press on a job from another.
const pressesOut = new Set();
const pressKey = (id, what) => `${id} ${JSON.stringify(what)}`;
const pressButtons = (id, what) => [...document.querySelectorAll("button")].filter((button) => button.press === pressKey(id, what));

// Marks a button as the one for a press: it's off while that press is out, wherever and however often it's drawn, or while
// `off` says it can't be pressed anyway.
function pressButton(button, id, what, off = false) {
  Object.assign(button, { press: pressKey(id, what), off });
  button.disabled = off || pressesOut.has(button.press);
  return button;
}

// Does `work` for a press, unless the same one is out already, and answers what it does, or false.
async function pressOnce(id, what, work) {
  const key = pressKey(id, what);
  if (pressesOut.has(key)) return false;
  const buttons = (held) => pressButtons(id, what).forEach((button) => { button.disabled = held || button.off; });
  pressesOut.add(key);
  buttons(true);
  try {
    return await work();
  } finally {
    pressesOut.delete(key);
    buttons(false);
  }
}

// `saves` names the draft fields this action stores, which are dropped once it succeeds. The panel shows what came of it
// as soon as the server has done it, and `shown` is called then: the page's own list, which takes longer, follows.
// `landed` is called before that, once it's on file, with the server's answer. The panel stays closed if you closed it,
// or at the job you went on to. `stage` is jobAction()'s. Answers false for one that's on its way already.
async function act(id, body, saves = [], { shown = null, landed = null, stage = null } = {}) {
  return thenRefresh(() => holdButtons($("drawer"), () => pressOnce(id, body, async () => {
    const answer = await saveDrafts(id, saves, () => jobAction(id, body, stage));
    if (landed) landed(answer);
    if (openJobId === id && (await openJob(id)) && shown) shown();
    return true;
  })));
}

// Does `work`, which saves something, draws the panel with it and answers whether it did, then reads the state again. One
// asked for before the save that comes in while the panel is still on its way is left out: it would put back a posting
// you've just passed on, until the next one.
let refreshComing = 0;
let stateSkipped = false;
async function thenRefresh(work) {
  refreshComing += 1;
  let done = false;
  try {
    done = await work();
  } finally {
    refreshComing -= 1;
    if (!done && stateSkipped) refresh();
  }
  if (done) await refreshBehind();
  return done;
}

// What a job's panel takes from the page's state and not from the job's own answer.
function panelLeansOn(id) {
  const job = state.jobs.find((j) => j.id === id);
  return job ? JSON.stringify([firstInLine(job), job.queue_skip, state.taken, fromEmployer(job).length]) : "";
}

// Reads the state again behind a panel already drawn, which is drawn again only where that says something else now, such
// as the job's place in line.
async function refreshBehind() {
  const id = openJobId;
  const was = id && panelLeansOn(id);
  await refresh();
  const job = id && openJobId === id && state.jobs.find((j) => j.id === id);
  if (job && (panelMoved(job) || panelLeansOn(id) !== was)) await redrawKeeping(id);
}

// The two answers about two jobs for one posting (#942), on To do and on Work search. Undo is offered on either, and on
// the panel of the job put aside.
const twiceButtons = (jobs, canJoin, look) => [canJoin ? ["It was one application", true] : null, ["I applied twice", false]].filter(Boolean)
  .map(([label, one]) => h("button", { class: look, type: "button", onclick: (e) => sayTwice(jobs, one, e.currentTarget) }, label));

async function sayTwice(jobs, one, button) {
  const both = [...button.parentElement.querySelectorAll("button")].filter((el) => el.className === button.className);
  both.forEach((el) => { el.disabled = true; });
  try {
    const { said } = await api("/api/recorded-twice", { jobs, one });
    await twiceSettled();
    if (openJobId && jobs.includes(openJobId)) await redrawKeeping(openJobId);
    toast(said, () => undoTwice(jobs));
  } catch (err) {
    both.forEach((el) => { el.disabled = false; });
    toast(err.message);
  }
}

async function undoTwice(jobs) {
  await api("/api/recorded-twice", { jobs, undo: true });
  await twiceSettled();
}

// The page, with the weeks too when they're on show.
const twiceSettled = () => ($("view-worksearch").hidden ? refresh() : workSearchChanged());

// A second record of an application, which has no moves of its own: the job that has them, and Undo.
function joinedBlock(job) {
  return h("div", { class: "callout", id: "recorded-twice" },
    h("p", {}, "Recorded twice. The application is ", h("button", { class: "linkish", type: "button", onclick: () => openJob(job.application) }, `job ${job.application}`), "."),
    h("div", { class: "row" }, h("button", { class: "btn small", type: "button", onclick: async (e) => {
      const button = e.currentTarget;
      button.disabled = true;
      try {
        await undoTwice([job.id, job.joined_to]);
        await redrawKeeping(job.id);
      } catch (err) {
        button.disabled = false;
        toast(err.message);
      }
    } }, "Undo")));
}

// The timeline line of a job's second record. That one is in no list, so its number here is the way to it, and to its Undo.
function namingJob({ opens, detail }) {
  const [before, ...after] = detail.split(`Job ${opens}`);
  return [before, h("button", { class: "linkish", type: "button", onclick: () => { drawerTab = "overview"; openJob(opens); } }, `Job ${opens}`), after.join(`Job ${opens}`)];
}

async function dismissAlert(id) {
  try {
    await api(`/api/alert/${id}/dismiss`, {});
    await refresh();
  } catch (err) {
    alert(err.message);
  }
}

// Says why something for a job was refused, when its panel isn't the one open any more, or has been drawn again without
// `el`, where it would be said, and answers whether that's so.
function refusedElsewhere(id, why, el = null) {
  if (openJobId === id && (!el || el.isConnected)) return false;
  toast(refusedFor(state.jobs.find((j) => j.id === id) || { company: `Job ${id}` }, why));
  return true;
}

// Why something was refused, after the employer's name unless it begins with that itself.
const refusedFor = (job, why) => (why.startsWith(`${job.company} is `) ? why : `${job.company}: ${why}`);

// A refusal, shown in the open panel and read out: its box isn't a live region, and focus is somewhere else (#726, #729).
function panelRefused(what, why, id = openJobId) {
  if (refusedElsewhere(id, why)) return;
  if (why.startsWith(NO_ANSWER)) what = "No answer";  // It may have gone through.
  fill($("refresh-error"), h("div", { class: "callout bad" }, h("strong", {}, what), h("p", {}, why)));
  // The menu the button was in would hang over the reason.
  const more = $("drawer").querySelector(".job-actions details.more[open]");
  if (more) {
    if (more.contains(document.activeElement)) more.querySelector("summary").focus();
    more.open = false;
  }
  $("refresh-error").scrollIntoView({ block: "nearest" });
  announce(`${what}. ${why}`);
}

// A button that fails says so in the panel. Otherwise a refused or timed-out action looks like nothing happened.
// Answers whether it went through.
async function tryAct(id, body, what = "That didn't go through", saves = [], how = {}) {
  try {
    return await act(id, body, saves, how);
  } catch (err) {
    if (how.stage && err.status) await showWhatChanged(id);
    panelRefused(what, err.message, id);
    return false;
  }
}

const autofilling = (job) => Boolean(job.autofill && job.autofill.state === "running");

// Types the fill sheet into the Workday form in a browser window of its own. It stops before Submit, which stays yours.
async function startAutofill(job) {
  const question = "Fill this job's Workday form?\n\nA browser window opens on the posting. Sign in there if it asks, click Apply, then Apply Manually, and watch it type each page. It stops before the voluntary disclosures and never submits: you answer what it lists, read the review page and click Submit yourself.";
  if (!window.confirm(question)) return;
  try {
    await act(job.id, { action: "autofill" });
  } catch (err) {
    panelRefused("Couldn't start filling the form", err.message, job.id);
  }
}

function autofillButton(job) {
  if (!job.can_autofill) return null;
  return h("button", { class: "btn", type: "button", disabled: autofilling(job), onclick: () => startAutofill(job) },
    autofilling(job) ? "Filling the Workday form…" : "Fill Workday form");
}

function autofillBlock(job) {
  const result = job.autofill;
  if (!result) return null;
  const lines = (result.detail || "").split("\n").filter(Boolean);
  const log = job.autofill_log ? h("p", {}, h("a", { href: fileHref(job.autofill_log), target: "_blank", rel: "noopener" }, "The run's log")) : null;
  if (result.state === "running") {
    return h("div", { class: "callout" }, h("strong", {}, "Filling the Workday form"),
      h("p", {}, "A Chromium window opened on the posting, probably behind this one: look for it in the taskbar. Sign in there if asked, click Apply, then Apply Manually. It waits up to 15 minutes for the form. When it stops, finish the form there: answer what it lists, read the review page and click Submit yourself."));
  }
  if (result.state === "failed") {
    return h("div", { class: "callout bad" }, h("strong", {}, `The last fill failed, ${ago(result.at)}`), lines.map((line) => h("p", {}, line)), log);
  }
  return h("div", { class: "callout" }, h("strong", {}, `Workday form filled ${ago(result.at)}`),
    h("p", {}, lines[0] || ""), lines.length > 1 ? h("ul", {}, lines.slice(1).map((line) => h("li", {}, line))) : null,
    h("p", { class: "muted" }, "The browser window stays open for you to finish and submit. Nothing here submits."), log);
}

// The Workday paste sheet merged with this job's tailored role text, for you to fill the form from. Nothing submits.
const fillButton = (job) => (job.can_fill
  ? h("button", { class: "btn", type: "button", title: "Writes fill-sheet.md in the job's folder: the Workday paste sheet with this resume's role text",
    onclick: () => tryAct(job.id, { action: "fill_sheet" }, "Couldn't write the fill sheet") }, job.fill_sheet ? "Remake fill sheet" : "Make fill sheet")
  : null);

// Checks the draft again and says what it found, as confirming a line does, with focus on the verdict (#631).
async function recheck(job) {
  if (!(await tryAct(job.id, { action: "recheck" }, "Couldn't check this draft")) || openJobId !== job.id) return;
  if (!typingIn($("drawer"))) goToFix(job, "#drawer .verdict");
  sayChecked(`Checked again. ${await checkFound(job.id, job.status)}`);
}

// A check's end, shown for a moment and said once.
function sayChecked(said) {
  announce(said);
  toastInTurn(said, false);
}

// What a check found, for a job that was at `was` before it, read from its own record, which has the verdict's box.
async function checkFound(id, was) {
  const job = await api(`/api/job/${id}`).catch(() => state.jobs.find((j) => j.id === id));
  return foundSaid(job, was);
}

// It counts what the verdict's box lists, each line once whatever it's blocked for, and leaves the reasons to the box,
// which has focus (#686). A finding about no one line, such as a PDF too long, is counted as a problem.
function foundSaid(job, was) {
  const result = job && job.check_result;
  if (!result) return "The check didn't finish. Documents says why.";
  if (!(result.errors || []).length) {
    const warned = (result.warnings || []).length;
    return `It passes now${warned ? `, with ${plural(warned, "thing")} worth a look` : ""}.`;
  }
  const box = job.blocked_box || { lines: [], other: [] };
  const lines = new Set([...box.lines.map((line) => `${line.file}:${line.line}`),
    ...Object.entries(job.confirmable || {}).flatMap(([kind, entries]) => entries.map((entry) => `${DRAFT_FILES[kind]}:${entry.line}`))]).size;
  const other = box.other.length;
  const still = was === "needs_fix";
  if (!lines) return `${still ? "Still blocked" : "It's blocked now"}${other ? `: ${plural(other, "problem")}` : ""}.`;
  return `${plural(lines, "line")} ${still ? "still" : lines === 1 ? "is" : "are"} blocked${other ? `, and ${plural(other, "other problem")}` : ""}.`;
}

// What a job's panel says where its verdict goes while the draft is checked again by itself, by job.
const checkingAgain = new Map();

// Back to a blocked draft once its lines are in the fact bank (#662). Checking it again is free and the only next step,
// so it runs by itself, and the panel says so rather than showing the old verdict, which still asked for those lines.
// It uses none of the daily run's tries, since you changed your facts and not the draft. `saved` says whether a save
// just brought you here, or the fact bank had the lines already.
async function backToVerdict(id, saved) {
  const { status } = state.jobs.find((j) => j.id === id) || {};
  const waits = "#drawer .verdict";
  checkingAgain.set(id, `${saved ? "Saved to your fact bank. " : ""}Checking the draft again…`);
  await openAtVerdict(id);
  let refused = "";
  try {
    await holdButtons($("drawer"), () => jobAction(id, { action: "recheck", by_itself: true }));
  } catch (err) {
    refused = err.message;
  } finally {
    checkingAgain.delete(id);
  }
  await refresh();
  // Closed, or gone on to another tab or job meanwhile: it's still said, and nothing pulls you back.
  const here = openJobId === id;
  if (here && (focusLost() || document.activeElement.matches(waits))) await openAtVerdict(id);
  else if (here) await redrawInPlace(id);
  if (refused) {
    const what = `${saved ? "Saved to your fact bank, but the draft wasn't checked" : "Couldn't check this draft"}`;
    if (here) return panelRefused(what, refused);
    announce(`${what}: ${refused}`);
    return toast(`${what}: ${refused}`, null, false);
  }
  const job = state.jobs.find((j) => j.id === id);
  const lead = `${saved ? "Saved, and checked" : "Checked"} again${here || !job ? "" : `: ${job.company}, ${job.title}`}.`;
  sayChecked(`${lead} ${await checkFound(id, status)}`);
}

// The open panel drawn again while you may be at work in it: what you type, where you are in it, an open form and the
// folds you opened all stay. Not while a button's request is out or a code is asked for, which draw it again
// themselves, nor once you've closed it or gone on to another job, even while its answer was on the way.
async function redrawKeeping(id) {
  const drawer = $("drawer");
  const before = panelDrawn.verdict;
  const was = JSON.parse(panelDrawn.says || "[]")[0];
  let kept = null;
  const still = () => {
    if (openJobId !== id || drawer.hidden || buttonsHeld || drawer.querySelector(".code-input, .reason-form")) return false;
    const had = drawer.contains(document.activeElement) ? document.activeElement : null;
    kept = { had, place: focusPlace, rounds: [...drawer.querySelectorAll("li.round > .stack")].map((box) => !box.hidden), top: had && had.getBoundingClientRect().top, scroll: drawer.scrollTop, inside: had && had.scrollTop,
      folds: [...drawer.querySelectorAll("details[open] > summary")].map(focusName),
      forms: [".edit-form", ".applied-form"].filter((form) => drawer.querySelector(`${form}:not([hidden])`)).map((form) => [form, drawer.querySelector(form)]) };
    return true;
  };
  const led = focusOnOpen && focusOnOpen.id === id && !focusOnOpen.stay;
  if (!(await openJob(id, null, false, still))) return;
  drawer.querySelectorAll("details:not([open]) > summary").forEach((summary) => {
    if (kept.folds.includes(focusName(summary))) summary.parentNode.open = true;
  });
  kept.forms.forEach(([form, box]) => drawer.querySelector(form)?.replaceWith(box));
  drawer.querySelectorAll("li.round > .stack").forEach((box, i) => { if (kept.rounds[i]) box.hidden = false; });
  // Put on what just finished, it stays there, and that's been said.
  if (led && drawer.contains(document.activeElement) && document.activeElement !== drawer) return;
  if (kept.had && kept.had.isConnected) kept.had.focus({ preventScroll: true });
  else if (kept.had && (document.activeElement === drawer || focusLost())) {
    const again = focusAgain(kept.place);  // In a fold or a box that was shut until now.
    if (again) focusPut(again, kept.had);
  }
  drawer.scrollTop = kept.scroll;
  const now = document.activeElement;
  if (kept.had && now !== drawer && drawer.contains(now)) {
    drawer.scrollTop += now.getBoundingClientRect().top - kept.top;
    now.scrollTop = kept.inside;
  }
  const job = state.jobs.find((j) => j.id === id);
  // Once a job is sent its verdict goes, and nothing was checked.
  if (job && job.verdict && panelDrawn.verdict !== before) announce(`This draft was checked again. ${await checkFound(id, was)}`);
}

const recheckButton = (job) => (job.can_recheck
  ? h("div", { class: "row" }, h("button", { class: "btn", type: "button", onclick: () => recheck(job) }, "Check again"))
  : null);

// The pass covers the files as they were. If they've changed since, say so before anything is sent.
function changedBlock(job) {
  const changed = job.changed_since_check || [];
  if (!changed.length) return null;
  if (job.unread_source) {
    return h("div", { class: "callout bad" },
      h("strong", {}, "It can't be checked as things are"), h("p", {}, `${job.unread_source} Then check it again before you send it.`),
      recheckButton(job));
  }
  return h("div", { class: "callout bad" },
    h("strong", {}, "Changed since the assay passed it"),
    h("p", {}, `${job.changed_said} ${(job.stale_job || []).length ? "Check again doesn't change your drafts, so change it with Edit, or Draft again." : "Check it again before you send it."}`),
    recheckButton(job));
}

// A draft whose sent/ holds a copy already, which nothing recorded: you may have applied before an older database was put
// back (#694).
const keptCopyBlock = (job) => (job.kept_copy ? h("div", { class: "callout kept-copy" },
  h("strong", {}, "You may have sent this one"), h("p", {}, job.kept_copy)) : null);

// A sent job whose sent/ isn't what was recorded, as after an older database is put back: what's off, and the one button
// that settles it. It takes the place of the block that calls those copies what went out.
function sentDriftBlock(job) {
  const drift = job.sent_drift;
  if (!drift) return null;
  const said = (names, one, many) => (names.length
    ? `${names.length > 1 ? `${names.slice(0, -1).join(", ")} and ${names.at(-1)} ${many}` : `${names[0]} ${one}`} ` : "");
  const settle = (label, body) => h("button", { class: "btn", type: "button",
    onclick: () => tryAct(job.id, { action: "keep_sent", ...body }, "Couldn't put that right") }, label);
  return h("div", { class: "callout bad sent-drift" },
    h("strong", {}, "The copy in sent/ isn't what was recorded"),
    h("p", {}, said(drift.missing, "is gone from it. ", "are gone from it. "),
      said(drift.differs, "isn't the file recorded when you applied. ", "aren't the files recorded when you applied. "),
      drift.found ? "The files on record are still in the job's folder." : "The files on record aren't in the job's folder any more, so only you can say what you sent."),
    drift.found ? h("div", { class: "row" }, settle("Put back the files on record", {}))
      : drift.held.length ? h("div", { class: "row" }, settle("I sent what's in sent/ now", { keep: "sent" })) : null);
}

// The files kept as sent, by what they are: the resume and the letter in the form that went, Word to Workday and PDF
// elsewhere, or in the best form there is a copy of, and what each file is called here.
function sentKind(file) {
  const found = /resume|cover[-_ ]?letter/i.exec(file.split("/").pop());
  return !found ? "" : /^r/i.test(found[0]) ? "Resume" : "Cover letter";
}
function sentDocs(job) {
  const files = job.sent_files || [];
  const pick = (kind) => [uploadKind(job), ".pdf", ".docx", ".txt", ".md"]
    .map((suffix) => files.find((file) => sentKind(file) === kind && file.toLowerCase().endsWith(suffix))).find(Boolean) || null;
  return { resume: pick("Resume"), letter: pick("Cover letter"), files };
}
const sentLabel = (file) => (sentKind(file) ? `${sentKind(file)} (${(/\.\w+$/.exec(file) || [""])[0]})` : fileLabel(file));

const noLongerMatch = (names) => `${names.join(", ")} no longer ${names.length === 1 ? "matches" : "match"}`;

// What you sent, once you have: the two files a person would open, and the rest a fold away (#687). It shouts if the
// folder has drifted from it.
function frozenBlock(job) {
  if (!job.frozen) return null;
  const changed = job.changed_after_sending || [];
  const known = job.acknowledged_changes || [];
  const { resume, letter, files } = sentDocs(job);
  // Got it says the folder as it is now is fine, such as one kept as a model for later applications. The warning
  // comes back if the folder changes after that.
  const gotIt = changed.length ? h("button", { class: "btn", type: "button",
    title: "Stop showing this for the files as they are now. It shows again if they change.",
    onclick: () => tryAct(job.id, { action: "acknowledge_changes" }, "Couldn't save that") }, "Got it") : null;
  const on = shortDate(appliedDay(job));
  const title = changed.length ? "Changed after sending" : files.length ? `What you sent on ${on}` : `You applied on ${on}`;
  const shown = [resume, letter].filter(Boolean);
  // Two copies of one kind, as an application sent twice may have, are told apart by their names.
  const labels = files.map(sentLabel);
  const label = (file, i) => (labels.filter((one) => one === labels[i]).length > 1 ? fileLabel(file) : labels[i]);
  return h("div", { class: `callout sent-box${changed.length ? " bad" : files.length ? " info" : ""}` },
    h("strong", { role: "heading", "aria-level": "3" }, title),
    h("p", {}, changed.length
      ? `${noLongerMatch(changed)} the copy kept when you applied. The sent copies below are the record; the files in the folder are not what the company has.`
      : files.length ? "Kept as they were. Nothing changes them now."
        : !job.app_folder ? "It has no application folder, so Pyrite has no copy of what was sent."
          : "No copy of the sent documents is on record for this job, so the folder's files may not match what the company has."),
    known.length ? h("p", { class: "muted" }, `${known.length > 2 ? `${known.length} files` : known.join(" and ")} in the folder ${known.length === 1 ? "isn't" : "aren't"} the same as what you sent. The sent copies are the record.`) : null,
    gotIt ? h("div", { class: "row" }, gotIt) : null,
    shown.length ? h("div", { class: "row" }, shown.map((file) => fileLink(file, sentLabel(file)))) : null,
    files.length > shown.length ? keptFold(job.id, "files", { class: "more-files" }, `All files (${files.length})`,
      h("div", { class: "row" }, files.map((file, i) => fileLink(file, label(file, i))))) : null);
}

function stuckBlock(job) {
  if (job.status !== "needs_fix" || !job.fix_limit || job.fix_attempts < job.fix_limit) return null;
  const fix = BLOCKED_FIX[job.blocked_fix];
  return h("div", { class: "callout" },
    h("strong", {}, "The daily run has stopped retrying this draft"),
    h("p", {}, `It failed the assay ${job.fix_attempts} times. ${fix ? `${fix.label(job)} above fixes it now` : "Fix the draft and check it again"}, `
      + "or Retry on the next run, under More, gives the daily run another set of tries."));
}

// What fixes a blocked draft now, as the server reads it from the verdict (drafts.panel_fix), so its main button names
// that and not a place in line, which would spend a run that's likely to be blocked again (#533). A rewrite asks first,
// as each does, and says the draft now is kept beside the new one.
const BLOCKED_FIX = {
  confirm: { label: (job) => (blockedLines(job) > 1 ? "Review the blocked lines" : "Review the blocked line"),
    title: "A line was blocked for a title, a role or a win. If it's true as written, confirm it; if not, change it.",
    // The box, not its button: This line is honest lets a claim past the check, so the line is read first (#641).
    run: (job) => goToFix(job, "#drawer .confirm-lines") },
  resume: { label: () => REWRITES.resume.label, title: "Have Claude rewrite the resume, with what to change from Documents if you typed it. "
    + "It asks first. The resume now is kept as resume.previous.md.", run: (job) => rewriteFromHere(job, "resume") },
  letter: { label: () => REWRITES.letter.label, title: "Have Claude rewrite the cover letter, with what to change from Documents if you typed it. "
    + "It asks first. The letter now is kept as cover-letter.previous.md.", run: (job) => rewriteFromHere(job, "letter") },
  edit: { label: () => "Edit the draft", title: "Change the resume or letter yourself. Saving checks it again, and keeps the file from before.",
    run: (job) => openEditor(job, true) },
  recheck: { label: () => "Check again", title: "What blocked it isn't in the draft's text, so a rewrite can't fix it. Fix that, then check again.",
    run: recheck },
};

// What lines to confirm are blocked for, in a few words. A win is one the record calls less, as "finalist".
function blockedFor(entries) {
  const wins = entries.some((entry) => (entry.wins || []).length);
  const others = entries.some((entry) => entry.errors.length > (entry.wins || []).length);
  return wins && others ? "a title, a role or a win" : wins ? "a win your record doesn't give" : "a title or a role";
}

const toConfirmLines = (job) => Object.values(job.confirmable || {}).flat().filter((entry) => !entry.refused && !entry.later);

const blockedLines = (job) => toConfirmLines(job).length;

function blockedFixButton(job) {
  const fix = BLOCKED_FIX[job.blocked_fix];
  if (!fix) return null;
  const rewriting = ["resume", "letter"].includes(job.blocked_fix) && refreshing(job);
  // Going to a line to confirm changes nothing, so the demo shows it working; the rest change the draft.
  const changes = job.blocked_fix !== "confirm" && inDemo();
  return h("button", { class: "btn primary", type: "button", title: changes ? demoTitle() : fix.title, disabled: rewriting || changes,
    onclick: () => fix.run(job) }, rewriting ? rewriteOf(job).running : fix.label(job));
}

// A job's panel opened at its verdict, with focus on it, for a check that just ran.
async function openAtVerdict(id) {
  if (!(await openJob(id))) return;
  goToFix(null, "#drawer .verdict");
}

// Documents, where the fix is, scrolled to it with focus on it.
function goToFix(job, selector) {
  pickDrawerTab("documents", false);
  const target = document.querySelector(selector);
  if (!target) return;
  target.scrollIntoView({ block: target.offsetHeight > $("drawer").clientHeight / 2 ? "start" : "center" });
  target.focus({ preventScroll: true });
}

// A rewrite from the main button takes the line typed for it under Documents, if any, as that tab's buttons do.
function rewriteFromHere(job, which) {
  startRefresh(job, which, $("drawer").querySelector(".rewrite-ask"));
}

function actionButtons(job, noteEl) {
  const note = () => noteEl.value.trim();
  const button = (label, body, cls = "btn") => h("button", {
    class: cls, type: "button", onclick: () => moveWithUndo(job, { ...body, note: note() }),
  }, label);
  const status = (s) => ({ action: "status", status: s });
  const heard = (kind) => ({ action: "heard_back", kind });
  // Tailor and Pass move on to the next job when it was opened from Prospects or To do, since that's what you'd click next there.
  // A button a letter stands for shows it, after its name, so the key does what you see (#565). Not while single-letter
  // keys are off (#581).
  const triageButton = (label, action, cls = "btn", key = "") => {
    const keyed = key && letterKeys();
    return h("button", { class: cls, type: "button", title: keyed ? `Shortcut: ${key}` : null, "data-key": keyed ? key : null,
      "aria-keyshortcuts": keyed ? key : null, onclick: () => triage(job, action, true, note()) }, label);
  };
  // For an application sent another way, such as through a referral or with a resume of your own.
  const appliedAnyway = h("button", { class: "btn", type: "button", onclick: () => showAppliedForm(job, noteEl) }, "I applied without a draft");
  const encouraged = button(ENCOURAGED_LABEL, { ...heard("rejected"), encouraged: true });
  encouraged.title = ENCOURAGED_MEANS;
  switch (job.status) {
    case "new":
      return [triageButton("Tailor a resume next", "tailor_next", "btn primary", "T"), triageButton("Pass", "pass", "btn", "P"), appliedAnyway];
    case "shortlisted":
      return [firstInLine(job) ? null : triageButton(tailorFirstLabel(job), "tailor_next", "btn primary", "T"), triageButton("Pass", "pass", "btn", "P"),
        appliedAnyway].filter(Boolean);
    case "needs_fix": {
      // A blocked draft's main button is what fixes it now (#533). Putting it first for the next run is still there,
      // under More, for a draft to leave to the run.
      const retry = triageButton("Retry on the next run", "tailor_next", "btn", "T");
      retry.title = `Puts it first in line for the next daily run, with a fresh set of tries.${letterKeys() ? " Shortcut: T" : ""}`;
      const fix = blockedFixButton(job);
      return fix ? [fix, triageButton("Pass", "pass", "btn", "P"), retry, appliedAnyway]
        : [triageButton(tailorFirstLabel(job), "tailor_next", "btn primary", "T"), triageButton("Pass", "pass", "btn", "P"), appliedAnyway];
    }
    case "ready": {
      // With a file it was judged by that can't be read, it isn't one to send, so sending it isn't the button to press.
      const applied = h("button", { class: job.unread_source ? "btn" : "btn primary", type: "button", onclick: () => confirmApplied(job, note()) }, "I applied");
      return job.unread_source ? [triageButton("Pass", "pass"), applied] : [applied, triageButton("Pass", "pass")];
    }
    case "applied":
      return [button("Got a reply", heard("reply"), "btn primary"), button("Interview", heard("interview")),
        button("Rejected", heard("rejected")), encouraged, button("Ghosted", status("ghosted")), button("Withdraw", status("withdrawn"))];
    case "responded":
      return [button("Interview", heard("interview"), "btn primary"), button("Offer", heard("offer")),
        button("Rejected", heard("rejected")), encouraged, button("Withdraw", status("withdrawn"))];
    case "interviewing":
      return [button("Offer", heard("offer"), "btn primary"), button("Rejected", heard("rejected")), encouraged, button("Withdraw", status("withdrawn"))];
    case "offer":
      // While an offer you took stands, another can't be taken, as the Offer page has it: reopen that one first.
      return [state.taken && state.taken !== job.id ? null
        : h("button", { class: "btn primary", type: "button", onclick: () => confirmAccept(job, note()) }, "Accept"),
        button("Withdraw or decline", status("withdrawn"))].filter(Boolean);
    default: {
      const back = job.can_unpass ? button("Undo pass", { action: "unpass" }, "btn primary") : button("Reopen", { action: "reopen" }, "btn primary");
      // Nobody passed on it, so what the button does needs saying (#815).
      if (job.can_unpass && job.left_out) back.title = "Puts it back and keeps it there, whatever your filters say.";
      return [back];
    }
  }
}

// Every status button but Pass, which has its own, offers Undo for ten seconds after, as Pass does.
async function moveWithUndo(job, body) {
  const asks = asksRoundDay(body);
  if (asks) askRoundNext(job.id);
  let told = false;
  const tell = (now) => {
    told = true;
    if (!now) return;
    const said = body.encouraged ? `${job.company}: ${job.title} is now ${statusName(now)}, and the company is under Interested in you.${replyStays(job, body)}`
      : `${job.company}: ${job.title} is now ${statusName(now)}.${replyStays(job, body)}`;
    toast(said, undoOf(job.id));
  };
  try {
    // Closed or gone from meanwhile, the panel can't say where the job is now, so it's said once the list can.
    const shown = () => { if (openJobId === job.id) tell(JSON.parse(panelDrawn.says || "[]")[0]); };
    if (!(await act(job.id, body, ["update"], { shown, stage: job.status }))) return;
  } catch (err) {
    if (asks) roundAsked = focusOnOpen = null;
    if (err.status) await showWhatChanged(job.id);
    panelRefused("That didn't go through", err.message, job.id);
    return;
  }
  if (!told) tell((state.jobs.find((j) => j.id === job.id) || {}).status);
}

// How to take back what this window's last press did to a job, for the message that says it, or null where it moved
// nothing: the last move is another window's then.
function undoOf(id) {
  const move = moveMade.get(id);
  return move === null ? null : () => undoMove(id, move);
}

// Takes back that move, with the round added in answer to Interview, and drops the question it asked.
async function undoMove(id, move) {
  await api(`/api/job/${id}/action`, { action: "undo", move });
  if (roundAsked !== id) return;
  roundAsked = null;
  forgetDraft(id, ROUND_BOXES);
}

// After a refusal, which may be since the page was behind, such as a draft blocked meanwhile: what it's behind on, on the
// page and in the open panel.
async function showWhatChanged(id) {
  await refresh();
  if (openJobId === id) await redrawKeeping(id);
}

// What a job's panel adds under More besides the status buttons: going back a stage, correcting it, and taking away a
// posting added by mistake.
function fixButtons(job) {
  const back = job.can_go_back ? h("button", { class: "btn", type: "button", title: "For a move forward made by mistake",
    onclick: () => moveWithUndo(job, { action: "back_a_stage" }) }, "Back a stage") : null;
  const unsend = job.can_unsend ? h("button", { class: "btn", type: "button", onclick: () => undoApplied(job) }, "Undo I applied") : null;
  const edit = h("button", { class: "btn", type: "button", onclick: () => showEditForm(job) }, "Edit");
  const remove = job.can_remove ? h("button", { class: "btn danger", type: "button", onclick: () => removeJob(job) }, "Remove") : null;
  return [back, unsend, passEmployerButton(job), edit, remove].filter(Boolean);
}

// Takes back I applied from the panel, once its message has gone.
async function undoApplied(job) {
  const said = `Undone: ${job.company}: ${job.title} isn't recorded as sent.`;
  const shown = () => {
    const title = $("drawer").querySelector(".drawer-title h2");
    if (!title || !focusLost()) return;
    title.tabIndex = -1;
    title.focus();
  };
  try {
    await act(job.id, { action: "undo", move: job.last_move }, [], { shown, landed: () => toast(said) });
  } catch (err) {
    if (err.status) await showWhatChanged(job.id);  // The server won't take it now, so the panel doesn't go on offering it.
    panelRefused("Couldn't undo that", err.message, job.id);
  }
}

async function removeJob(job) {
  if (!window.confirm(`Remove ${job.company}: ${job.title}?\n\nIt and its timeline are deleted, as if you'd never added it.${job.on_work_record ? " Its activities come off your work search record." : ""} This can't be undone.`)) return;
  try {
    await jobAction(job.id, { action: "remove" });
  } catch (err) {
    panelRefused("Couldn't remove it", err.message);
    return;
  }
  // Whatever was typed for it goes with it.
  drafts.delete(job.id);
  draftBases.delete(job.id);
  nav = nav.filter((id) => id !== job.id);
  closeDrawer();
  await refresh();
  toast(`Removed ${job.company}: ${job.title}.`);
}

// Edit puts the job's own fields in a form above the tabs. A board's posting offers only what the board left out. One
// you've sent has the day it went as well (#770).
const EDIT_FIELDS = [["applied_on", "Applied on", "date"], ["company", "Company", "input"], ["title", "Title", "input"],
  ["location", "Location", "input"], ["url", "Link", "input"], ["comp", "Pay", "input"], ["closes_on", "Closing date", "date"], ["description", "Description", "textarea"]];

// What's typed in it is kept as a note's is, so the panel drawn again, as Save notes does, or opened again has it (#783).
const editDrafts = EDIT_FIELDS.map(([key]) => `edit-${key}`);
const editBegun = (id) => drafted(id, ...editDrafts);

function showEditForm(job, again = false) {
  const box = $("drawer").querySelector(".edit-form");
  if (!box) return;
  const allowed = (key) => (key === "applied_on" ? Boolean(job.applied_at) : job.added_by_you || key === "closes_on"
    || (key === "comp" && job.pay_editable) || (key === "description" && job.text_editable));
  const inputs = {};
  const fields = EDIT_FIELDS.filter(([key]) => allowed(key)).map(([key, label, kind]) => {
    const value = job[key] || "";
    const el = kind === "textarea" ? h("textarea", { rows: 6 }) : h("input", { type: kind === "date" ? "date" : key === "url" ? "url" : "text" });
    if (key === "applied_on") dayDone(el);
    el.value = value;  // As the box holds it, which may differ from the job's own, as line endings do.
    const held = el.value;
    keepDraft(job.id, `edit-${key}`, el, held);
    inputs[key] = { el, held, saved: value };
    return h("label", {}, label, el);
  });
  // Typed in a box that's since gone, as when the board's own text came in, it's shown to copy rather than dropped.
  const typed = drafts.get(job.id) || {};
  const gone = EDIT_FIELDS.filter(([key]) => !allowed(key) && `edit-${key}` in typed).map(([key, label]) => h("label", {},
    `${label}, as you'd typed it. It comes from the board's posting now, so it can't be changed here. Copy it if you want to keep it.`,
    h("textarea", { rows: 4, readonly: true }, typed[`edit-${key}`])));
  if (again && !editBegun(job.id)) return;  // What was typed has been saved since, as in another tab.
  const error = h("p", { class: "error", role: "alert" });
  const save = async () => {
    const changed = Object.fromEntries(Object.entries(inputs).filter(([, { el }]) => el.value !== el.filed).map(([key, { el }]) => [key, el.value]));
    if (!Object.keys(changed).length) {
      forgetDraft(job.id, editDrafts);
      box.hidden = true;
      return;
    }
    error.textContent = "";
    const early = changed.applied_on && (job.sent_files || []).length ? beforeFound(job, changed.applied_on) : "";
    if (early && !window.confirm(early)) return;
    // Each field as the edit of it began, so a change another tab saved since isn't silently replaced.
    const was = () => Object.fromEntries(Object.keys(changed).map((key) => {
      const base = boxBase(job.id, `edit-${key}`, inputs[key].el);
      return [key, base === inputs[key].held ? inputs[key].saved : base];
    }));
    try {
      if (!(await act(job.id, { action: "edit", fields: changed, was, ...(early ? { anyway: true } : {}) }, editDrafts))) return;
    } catch (err) {
      if (!refusedElsewhere(job.id, err.message, error)) error.textContent = err.message;
      return;
    }
    if (changed.applied_on) toast(`${job.company}: applied on ${shortDate(changed.applied_on)}.`, undoOf(job.id));
  };
  fill(box, h("strong", {}, job.added_by_you ? "Edit this posting" : job.applied_at ? "Edit this application" : "Add what the posting left out"),
    job.added_by_you ? null : h("p", { class: "muted" }, "The rest comes from the board's posting, so it isn't changed here."),
    h("div", { class: "stack" }, fields, gone),
    h("div", { class: "row" }, h("button", { class: "btn primary", type: "button", onclick: save }, "Save changes"),
      h("button", { class: "btn", type: "button", onclick: () => { forgetDraft(job.id, editDrafts); box.hidden = true; } }, "Cancel")),
    error);
  box.hidden = false;
  if (again) return;
  const more = $("drawer").querySelector(".job-actions details.more");
  if (more) more.open = false;
  fields[0].querySelector("input, textarea").focus();
}

// Recording an application made outside Pyrite asks for the day, since it may have been a while ago, and says plainly
// that nothing of what was sent is kept.
function showAppliedForm(job, noteEl) {
  const box = $("drawer").querySelector(".applied-form");
  if (!box) return;
  const day = dayDone(h("input", { type: "date", "aria-label": "The day you applied", value: localToday() }), true);
  const error = h("p", { class: "error", role: "alert" });
  const save = h("button", { class: "btn primary", type: "button", onclick: async () => {
    error.textContent = "";
    try {
      await act(job.id, { action: "applied_without_draft", date: day.value, note: noteEl.value.trim() }, ["update"], { stage: job.status });
    } catch (err) {
      if (err.status === 409) {
        await showWhatChanged(job.id);
        panelRefused("Nothing was recorded", err.message, job.id);
        return;
      }
      if (!refusedElsewhere(job.id, err.message, error)) error.textContent = err.message;
      return;
    }
    toast(`${job.company}: ${job.title} is recorded as sent.`, undoOf(job.id));
  } }, "Record it");
  fill(box, h("strong", {}, "I applied without a draft"),
    h("p", { class: "muted" }, `Records that you applied to ${job.company} another way, such as through a referral or with a resume of your own. `
      + "It counts as sent from that day, with a follow-up reminder, but no copy of what you sent is on record. Any draft in its folder stays as it is, and like a sent one's, can't be refreshed or edited from here."),
    h("div", { class: "row" }, h("label", {}, "Applied on ", day), save,
      h("button", { class: "btn", type: "button", onclick: () => { box.hidden = true; } }, "Cancel")),
    error);
  box.hidden = false;
  const more = $("drawer").querySelector(".job-actions details.more");
  if (more) more.open = false;
  day.focus();
}

// Taking an offer closes it as accepted and changes nothing else, so it asks first and says what's left to do.
const acceptQuestion = (job) => `Accept the offer from ${job.company}?\n\nIt moves to Closed as accepted. The jobs still in play stay as they are: `
  + "the Offer page lists them to wrap up once you've told each employer. Pyrite tells no one.";

function confirmAccept(job, note) {
  if (window.confirm(acceptQuestion(job))) moveWithUndo(job, { action: "accept", note });
}

// What a draft's pass left for you to judge, for I applied's question: how many warnings, with the first, and the lines
// you confirmed as honest past the title check. "" for a clean one (#596).
function passNotes(job) {
  const warnings = (job.check_result && job.check_result.warnings) || [];
  const lines = job.confirmed_in_draft || [];
  const first = warnings.length ? sentence(clip(warnings[0], 280)) : "";
  const warned = !first ? "" : warnings.length === 1 ? `The assay passed this draft with 1 thing worth a look: ${first}\n\n`
    : `The assay passed this draft with ${warnings.length} things worth a look. The first: ${first}\n\n`;
  const quoted = lines.slice(0, 2).map((line) => `“${clip(line, 200)}”`);
  if (lines.length > 2) quoted.push(`${lines.length - 2} more`);
  const vouched = !lines.length ? ""
    : `It passed with ${lines.length === 1 ? "a line" : `${lines.length} lines`} you confirmed as honest: ${quoted.length < 3 ? quoted.join(" and ") : `${quoted[0]}, ${quoted[1]} and ${quoted[2]}`}\n\n`;
  return warned + vouched;
}

// Applying freezes the folder as the record of what was sent, so it asks first, and says so plainly when the check no
// longer covers the files, or passed them with something to read. "Anyway" is for a warning, not for a line you confirmed
// (#637). It's the last moment that can reach you, and never
// more than a question: OK records it either way.
function appliedQuestion(job) {
  const changed = job.changed_since_check || [];
  const notes = passNotes(job);
  const warned = ((job.check_result || {}).warnings || []).length > 0;
  return changed.length
    ? `The fact check doesn't cover what's in the folder now: ${changed.join(", ")} changed after it passed.\n\n${notes}Use Check again first if you can. Record that you applied for ${job.title} at ${job.company} anyway?`
    : `${notes}Record that you applied for ${job.title} at ${job.company}${warned ? " anyway" : ""}?\n\nThis keeps a read-only copy of the documents as what was sent, freezes the folder and sets a follow-up reminder.`;
}

// I applied, with the draft the page showed: what its check said, the files its pass covered, and those the question named
// as changed since. If any of that is out of date, the server refuses rather than keep another as what was sent (#645,
// #667).
function appliedAction(job, note) {
  const checked = job.check_result && job.check_result.checked;
  return { action: "status", status: "applied", note, ...(job.verdict === undefined ? {} : { verdict: job.verdict }), ...(checked ? { seen: { checked, changed: job.changed_since_check || [] } } : {}) };
}

// What to ask before a day from before the posting was found, when there was no draft yet, or "" (#770).
function beforeFound(job, day) {
  const found = toDate(job.first_seen);
  return toDate(day) >= new Date(found.getFullYear(), found.getMonth(), found.getDate()) ? ""
    : `Pyrite found this posting on ${shortDate(job.first_seen)}. Record that you applied on ${shortDate(day)} anyway?`;
}

// Asks it, with today filled in as the day it went (#770). When sent/ already has a copy that's this draft, it may have
// gone the day that was made or go now, so it asks which, and fills in neither (#734). Answers what the day adds to the
// action, which is nothing for the day the server would record by itself, or null for Cancel.
function askApplied(job) {
  const kept = job.kept_on, start = kept ? "" : localToday();
  return new Promise((done) => {
    let answer = null;
    const day = h("input", { type: "date", max: localToday(), value: start, required: true });
    const on = (label, days, first) => h("button", { class: "btn primary", type: "button", autofocus: first, onclick: () => { answer = days(); box.close(); } }, label);
    const record = (e) => {
      e.preventDefault();
      const early = beforeFound(job, day.value);
      if (early && !window.confirm(early)) return;
      answer = day.value === start ? {} : { date: day.value, ...(early ? { anyway: true } : {}) };
      box.close();
    };
    const form = h("form", {},
      h("div", { id: "applied-question" }, appliedQuestion(job).split("\n\n").map((said) => h("p", {}, said))),
      kept ? h("div", { role: "group", "aria-labelledby": "applied-which" }, h("h3", { id: "applied-which" }, "Which day did you send it?"),
        h("div", { class: "row" }, on(`${shortDate(kept)}, when this copy was made`, () => ({}), true), on("Today", () => ({ date: localToday() })))) : null,
      h("label", {}, kept ? "Another day" : "Applied on", day),
      h("div", { class: "row" }, h("button", { class: kept ? "btn" : "btn primary", type: "submit", autofocus: !kept }, "Record it"),
        h("button", { class: "btn", type: "button", onclick: () => box.close() }, "Cancel")));
    form.addEventListener("submit", record);
    const box = h("dialog", { class: "dialog applied-question", "aria-label": "I applied", "aria-describedby": "applied-question" }, form);
    box.addEventListener("close", () => { box.remove(); done(answer); });
    document.body.append(box);
    box.showModal();
  });
}

async function confirmApplied(job, note) {
  const day = await askApplied(job);
  if (day) moveWithUndo(job, { ...appliedAction(job, note), ...day });
}

// ---- Triage: pass or tailor, then on to the next ----

let nav = [];
// Whether Tailor and Pass in the panel move on to the next job in `nav`. Only the lists made for triage do.
let navAdvance = false;
let toastTimer = null;

// A message sits above a bar pinned to the bottom of the window, such as setup's Back and Continue, never over its
// buttons. At 1024 pixels that bar wraps to two rows, and Continue sat under "Saved." for its ten seconds.
function toastClear() {
  const box = $("toast");
  const bar = [...document.querySelectorAll(".profile-foot")].find((el) => el.getClientRects().length);
  const top = bar ? bar.getBoundingClientRect().top : window.innerHeight;
  box.style.bottom = top > 0 && top < window.innerHeight ? `${window.innerHeight - top + 12}px` : "";
}

// A toast with `undo` offers Undo for ten seconds. It may answer how to put focus back, and whether that worked, for once
// the page is drawn again. An Undo that's refused, such as one a change since has made stale,
// says why in its place.
// Undone, the open panel is drawn again, so it doesn't go on showing what was undone, it's said, and focus, which was on
// the toast's Undo, goes to the panel's title, or back where it was before (r4 QA 2).
// `undo` never draws the panel itself: a second drawing a moment later shut a menu you'd opened by then.
// `heard` is false for one that announce() says too, so a screen reader hears it once.
function toast(text, undo, heard = true) {
  if ($("key-needed")) return;  // It would name a job, and Undo could do nothing.
  const box = $("toast");
  const and = !box.hidden && toastKept && toastKept.after === changesMade ? ` ${toastKept.text}` : "";
  toastKept = null;
  box.setAttribute("aria-live", heard ? "polite" : "off");
  const before = document.activeElement;
  fill(box, h("span", {}, text + and), undo ? h("button", { class: "btn small", type: "button", onclick: async () => {
    box.hidden = true;
    let back;
    try {
      back = await undo();
    } catch (err) {
      toast(`Couldn't undo that: ${err.message}`);
      await refresh();
      return;
    }
    await refresh();
    if (openJobId) await openJob(openJobId);
    if (box.hidden) toastDone();
    announce(`Undone: ${text}`);
    const title = openJobId ? $("drawer").querySelector(".drawer-title h2") : null;
    if (title) {
      title.tabIndex = -1;
      title.focus();
    } else if (typeof back === "function" && back()) return;
    else if (before && before.isConnected && before !== document.body) before.focus();
  } }, "Undo") : saysSignedOut(text) ? signInButton() : null);
  box.hidden = false;
  toastClear();
  requestAnimationFrame(toastClear);
  clearTimeout(toastTimer);
  toastTimer = setTimeout(toastDone, 10000);
}

// A message that comes with what a press saved, said at once, and again with what the press itself says a moment later,
// which would take its place.
let toastKept = null;
function toastWithNext(text) {
  toast(text);
  toastKept = { text, after: changesMade };
}

// What a run said when it ended while a message with Undo was on show, in order.
const toastsWaiting = [];

function toastDone() {
  $("toast").hidden = true;
  if (toastsWaiting.length) toast(...toastsWaiting.shift());
}

// A message nobody just pressed for, such as a run's end. It never takes the place of one with Undo, which has its whole
// ten seconds: it shows once that one goes.
function toastInTurn(text, heard = true) {
  const box = $("toast");
  if (!box.hidden && box.querySelector("button")) toastsWaiting.push([text, null, heard]);
  else toast(text, null, heard);
}

// ---- Saying what finished, for a screen reader (#576, #577, #578) ----
// One polite region, #said, tells a screen reader each result in a line of words: a run that ended, a save's verdict,
// a round added, the live check's verdict. Everything that finishes says it there, not in a live region of its own, so
// two results never talk over each other and the last thing heard is never a stale "passes". `announce` says a new
// result, even in the same words as the last, since it's a new one. What's worked out again on every check or look, as
// the live check is, goes through `announceChange`, which says it only when its words for `key` have changed.
const saidBefore = new Map();
let saying = [];
let sayTimer = null;

function announce(text) {
  if (!text || $("key-needed")) return;
  // Results that land together, such as a run's end and the panel drawn again, are said together, in order.
  saying.push(text);
  $("said").textContent = "";
  clearTimeout(sayTimer);
  // Emptied, then filled a moment later, so words the same as last time's are still read as new.
  sayTimer = setTimeout(() => {
    $("said").textContent = saying.join(" ");
    saying = [];
  }, 150);
}

function announceChange(key, text) {
  if (saidBefore.get(key) === text) return;
  saidBefore.set(key, text);
  announce(text);
}

function nextInList(id) {
  const at = nav.indexOf(id);
  return at < 0 ? null : nav[at + 1] ?? nav[at - 1] ?? null;
}

// ---- One press, one thing ----
// What a press takes off a list has something else in its place before a double-click's second click comes, which would
// act on a job nobody read. So a click that follows another in the same spot counts only on what that one was on, whatever
// the page has drawn there since. The panel's Previous and Next are the exception: they're for stepping quickly. And Enter
// held down on a button presses it once.
let pressedOn = null;  // What the first of a run of clicks was on, once it has clicked.

function pressable(el) {
  const on = el.closest("button, a, summary, label, input, select, textarea, tr") || el;
  // A label's click is its box's too.
  return on.closest("label") || (on.labels && on.labels[0]) || on;
}

document.addEventListener("mousedown", (e) => { if (e.detail < 2) pressedOn = null; }, true);
document.addEventListener("click", (e) => {
  const on = pressable(e.target);
  if (e.detail > 1 && pressedOn && on !== pressedOn && !on.closest("#drawer .nav")) {
    e.preventDefault();
    e.stopImmediatePropagation();
  } else pressedOn = on;
}, true);
document.addEventListener("keydown", (e) => {
  if (e.repeat && e.key === "Enter" && e.target.closest("button, a, summary")) e.preventDefault();
}, true);

// Closes a job you haven't sent because its posting is gone, beside the link that showed you it is. It isn't a pass: the
// job comes back if a board lists the posting again. `run` closes it, as the panel or a stage's page would pass on it.
function postingGoneButton(job, run, cls = "btn") {
  if (!NOT_SENT.includes(job.status) || job.applied_at) return null;
  return h("button", { class: cls, type: "button", onclick: run,
    // Nobody lists one you added, so nothing would say it's back (#922).
    title: "For a link that's dead or says the job is closed. It closes the job without passing on it, "
      + (job.added ? "and Reopen puts it back." : "and the job comes back if the posting does.") }, "Posting is gone");
}

// `left` is called as soon as the job has moved, for a page whose place it was in.
async function triage(job, action, fromPanel, note = "", left = null) {
  // One pass or tailor to a job, whichever was pressed.
  const done = await thenRefresh(() => pressOnce(job.id, "triage", () => (fromPanel ? holdButtons($("drawer"), () => triageNow(job, action, true, note))
    : triageNow(job, action, false, note, left))));
  if (done === null) await showWhatChanged(job.id);  // Its buttons may be of what it was before another tab moved it.
}

// Answers whether it was done, or null for one refused from the panel or since the page was behind. The next posting shows as soon as it's
// done, and the counts follow.

async function triageNow(job, action, fromPanel, note, left = null) {
  const body = action === "pass" ? { action: "status", status: "passed", note } : { action: action === "gone" ? "posting_gone" : "tailor_next", note };
  const next = fromPanel && navAdvance ? nextInList(job.id) : null;
  // Where Undo puts it back to at once, as the server does.
  const before = (state.jobs.find((j) => j.id === job.id) || job).status;
  try {
    await saveDrafts(job.id, ["update"], () => jobAction(job.id, body, job.status));
  } catch (err) {
    toast(refusedFor(job, err.message));
    return err.status === 409 || (fromPanel && err.status) ? null : false;
  }
  const undo = undoOf(job.id);
  if (action === "pass") {
    toast(`Passed on ${job.company}: ${job.title}`, undo && (async () => {
      await api(`/api/job/${job.id}/action`, { action: "unpass" });
      moveNow(job.id, before);
    }));
  } else if (action === "gone") {
    toast(`Closed ${job.company}: ${job.title}, since its posting is gone. It isn't counted as a pass.`, undo && (async () => {
      await undo();
      moveNow(job.id, before);
    }));
  } else {
    // Tailor on a draft already in line only moves it up, which isn't worth an Undo.
    toast(`${job.company}: ${job.title} is queued for tailoring.`, ["new", "passed", "closed"].includes(before) ? undo : null);
  }
  if (left) left();
  if (navAdvance) nav = nav.filter((id) => id !== job.id);
  if (!fromPanel) return true;
  // From Prospects or To do it moves on, since triage is what those lists are for. Anywhere else, such as the
  // Pipeline, the panel stays on this job and shows where it went.
  if (!navAdvance) await openJob(job.id);
  else if (next) await openJob(next);
  else closeDrawer();
  return true;
}

// What could stop this application, gathered where you can't miss it: the deadline, what the posting says that you've said
// matters against it, the notes' warnings and what you've already sent there.
function beforeApplyBlock(job) {
  if (!NOT_SENT.includes(job.status)) return null;
  const lines = [];
  const scam = (job.scam_signs || []).length ? h("li", {}, h("b", {}, "Possible scam."), ` ${postingScam(job)}`) : null;
  const days = job.days_to_deadline;
  const saysOver = days < 0 && job.deadline_hint && job.deadline_hint.how === "closed";  // Then its floor gone by says nothing more.
  if (days !== null && days !== undefined && !saysOver) {
    const on = dayName(job.deadline);
    lines.push(bothDaysGone(job) ? `${bothDays(job)} ${job.kept_past ? `${job.kept_past} ` : ""}Check it's still up before you spend time on it.` : days < 0 && job.deadline_later ? `${capitalized(firstDayGone(job))}.`
      : (days < 0 && job.deadline_firm === false && !job.deadline_gone ? `It took applications at least until ${on}, so it may close any day.`
      : days < 0 && job.deadline_unsure ? tookUntil(job)
      : days < 0 ? `The posting's stated deadline, ${on}, has passed. ${job.kept_past ? `${job.kept_past} ` : ""}Check it's still up before you spend time on it.`
        : job.deadline_firm === false ? `It takes applications at least until ${on}${days === 0 ? ", today" : days === 1 ? ", tomorrow" : `, in ${days} days`}. That's a floor, not a closing date, so applying by then is safest.`
        : days === 0 ? `Apply today. The posting gives ${on} as its deadline.`
          : `Apply by ${on}${days === 1 ? ", tomorrow" : `, in ${days} days`}.`)
      + laterDay(job));
  }
  if (job.deadline_hint) lines.push(job.deadline_hint.text);
  const same = job.same_title_applied;
  if (same) lines.push(`You applied for ${same.title} here on ${shortDate(appliedDay(same))}. This may be another listing of the same job.`);
  if (job.over_limit) lines.push(`You've sent ${job.company} ${job.applied_here} applications already, and your limit is ${job.company_limit}.`);
  const blockers = job.blockers || [];
  // The ones that are dealbreakers come first when they're what holds it back, ahead of the deadline too.
  const flags = job.flag_warns || [];
  const ruledOut = heldByFlags(job) ? flags.filter((flag) => job.dealbreakers.some((hit) => (hit.flags || []).includes(flag))) : [];
  const held = ruledOut.length > 0 && !job.priority;
  if (!scam && !lines.length && !flags.length && !blockers.length) return null;
  const urgent = (days !== null && days !== undefined && days >= 0 && days <= 2 && job.deadline_firm !== false) || blockers.length || same;
  const flagItem = (flag) => h("li", {}, h("b", {}, `${flag}.`), (job.flag_quotes || {})[flag] ? ` “${job.flag_quotes[flag]}”` : "");
  return h("div", { class: `callout${scam || urgent || held ? " bad" : ""}` },
    h("strong", {}, held ? "Held back by your dealbreakers" : "Before you apply"),
    h("ul", {}, scam, ruledOut.map(flagItem), lines.map((line) => h("li", {}, line)), flags.filter((flag) => !ruledOut.includes(flag)).map(flagItem), blockers.map((line) => {
      // The label in bold, then the reason. A label written as the reason's own opening isn't said twice.
      // A label cut short with … is the reason's own start, so the reason alone says it.
      const label = blockerLabel(job, line);
      if (label === line || label.endsWith("…")) return h("li", {}, line);
      const rest = line.startsWith(label) ? line.slice(label.length).replace(/^[.:?!]\s*/, "") : line;
      return h("li", {}, rest ? [h("b", {}, label), " ", rest] : h("b", {}, label));
    })),
    blockers.length ? h("p", { class: "muted" }, "From this job's notes. The full reasoning is under Fit and interview notes.") : null,
    held ? heldMeans(job) : ruledOut.length ? h("p", {}, "Your pick overrides your dealbreakers, so the daily run judges and tailors it anyway.") : null);
}

// ---- An offer's terms ----

// Hours in a working year, as pay.py counts an hourly rate.
const HOURS_A_YEAR = 2080;
// The terms the Offer page writes down, in the order it lines them up.
const TERM_LABELS = [["base", "Base pay"], ["bonus", "Bonus"], ["equity", "Equity"], ["start", "Start date"], ["answer_by", "Answer by"]];

const moneyText = (amount, currency = "USD") => {
  const figure = Number(amount).toLocaleString("en-US", { maximumFractionDigits: 2 });
  return currency === "USD" ? `$${figure}` : `${currency} ${figure}`;
};

// The base pay for a year, an hourly rate counted as pay.py counts one. Null without a base.
const termsYearly = (terms) => (terms && terms.base ? terms.base * (terms.per === "hour" ? HOURS_A_YEAR : 1) : null);

// One term as the page says it, or "" when it wasn't written down. The base says what an hourly rate comes to a year.
function termText(terms, key) {
  if (!terms || !terms[key]) return "";
  if (key === "start" || key === "answer_by") return shortDate(terms[key]);
  if (key !== "base") return terms[key];
  const said = `${moneyText(terms.base, terms.currency)} ${terms.per === "hour" ? "an hour" : "a year"}`;
  return terms.per === "hour" ? `${said}, about ${moneyText(Math.round(termsYearly(terms) / 1000) * 1000, terms.currency)} a year` : said;
}

// What an offer came with, as the Offer page wrote it down. That page is where they're changed, and where the offer you
// took is wrapped up.
function offerTermsBlock(job) {
  const terms = job.offer_terms;
  if (!terms && job.status !== "offer") return null;
  const rows = TERM_LABELS.map(([key, label]) => [label, termText(terms, key)]).filter(([, text]) => text);
  const label = job.status === "offer" ? (rows.length ? "Change them on the Offer page" : "Write them down on the Offer page")
    : job.status === "accepted" && state.taken === job.id ? "Open the Offer page" : "";
  const go = label ? h("button", { class: "btn", type: "button", onclick: () => { closeDrawer(); showTab("pipeline/offer"); } }, label) : null;
  return h("div", { id: "offer-terms" }, h("h3", {}, job.status === "accepted" ? "The offer you took" : "The offer"),
    rows.length ? h("dl", { class: "facts" }, rows.flatMap(([key, value]) => [h("dt", {}, key), h("dd", {}, value)]))
      : h("p", { class: "muted" }, "Its terms aren't written down yet: the base pay, any bonus and equity, the start date and when they need an answer."),
    go ? h("div", { class: "row" }, go) : null);
}

// The sentences behind the pay, rarity and skill-age pills, plus the ages of the young skills it asks for, so the
// numbers can be checked. An ask the notes listed as something to settle first, which nobody could meet, is said here.
function readBlock(job) {
  const lines = [];
  for (const sign of job.pay_signs || []) lines.push(`${sign.label}: ${sign.detail}`);
  if (job.rare) lines.push(`Rare near you: ${job.rare_reason}.`);
  if (job.turned_down) lines.push(`Turned you down before: this employer turned you down ${job.turned_down_reason}.`);
  for (const ask of job.skill_asks || []) lines.push(`${ask.said} The posting says: "${ask.words}"`);
  for (const blocker of job.impossible_blockers || []) lines.push(`Left off Before you apply, since nobody could meet it: ${blocker}`);
  if (!lines.length) return null;
  return h("div", {}, h("h3", {}, "What Pyrite read into it"), h("ul", { class: "muted" }, lines.map((line) => h("li", {}, line))));
}

// For a job that asks you to move: what its pay is worth after taxes and prices there, against your pay now at home.
// relocate.py works it all out. This only lays it out: the break-even pay, then the range in home dollars, in each view.
const thousands = (n) => `$${Math.round(n / 1000).toLocaleString()}k`;
const signedPercent = (n) => `${n > 0 ? "+" : n < 0 ? "−" : ""}${Math.abs(Math.round(n * 100))}%`;

function relocationBlock(job) {
  const r = job.relocation;
  if (!r) return null;
  const heading = h("h3", {}, "Moving for it");
  if (r.problem) return h("div", { class: "relocation" }, heading, h("p", { class: "muted" }, r.problem));
  const views = r.views;
  const mine = Boolean(r.home.pay);  // With none of yours set, there's what the job's pay is worth, and nothing to set it against.
  const rows = mine ? [h("tr", {}, h("td", {}, "Break-even pay"), views.map((v) => h("td", { class: "num" }, thousands(v.break_even))))] : [];
  views[0].points.forEach((point, at) => rows.push(h("tr", {},
    h("td", {}, `${point.label} of range, ${thousands(point.pay)}`),
    views.map((v) => {
      const p = v.points[at];
      return h("td", { class: `num ${!mine ? "" : p.change >= 0 ? "up" : "down"}` }, mine ? `${thousands(p.worth)} (${signedPercent(p.change)})` : thousands(p.worth));
    }))));
  const there = r.there;
  const local = there.local.length ? ` Local taxes there: ${there.local.join(", ")}.` : "";
  const taxRows = (lines) => h("ul", {}, lines.map((line) => h("li", {}, `${line.label}: ${thousands(line.amount)}`)));
  return h("div", { class: "relocation" },
    heading,
    h("p", {}, r.summary, mine ? null : [" ", inWords("Open Relocation", () => showTab("settings/relocation"))]),
    h("div", { class: "table-wrap" }, h("table", { class: "grid" },
      h("thead", {}, h("tr", {}, h("th", {}, ""), views.map((v) => h("th", { class: "num" }, v.label)))),
      h("tbody", {}, rows))),
    h("p", { class: "info-note" }, mine ? `Home is ${r.home.name}, where your ${thousands(r.home.pay)} takes home ${thousands(r.home.net)}. ` : `Home is ${r.home.name}. `,
      `In ${there.name}, prices are ${signedPercent(r.prices.all - 1)} on everything and ${signedPercent(r.prices.housing - 1)} on housing${mine ? `, and the same pay would take home ${thousands(there.same_pay_net)}` : ""}.${local}${mine ? " The percents are against your own pay." : ""}`),
    !mine ? null : h("details", { class: "relocation-taxes" }, h("summary", {}, "Taxes on each side"),
      h("p", { class: "muted" }, `Your ${thousands(r.home.pay)} at home, a year:`), taxRows(r.home.taxes),
      h("p", { class: "muted" }, `The same pay in ${there.name}:`), taxRows(there.same_pay_taxes)),
    h("ul", { class: "info-note" }, r.notes.map((note) => h("li", {}, note))));
}

const fileLabel = (file) => file.split("/").pop().replace(/^.*?(?=Resume|Cover_Letter)/, "").replace(/_/g, " ");
const fileLink = (file, label = fileLabel(file), cls = "btn") => h("a", { class: cls, href: fileHref(file), target: "_blank", rel: "noopener" }, label);
// Workday mangles a PDF's line breaks, so it gets the Word file. Everywhere else the PDF looks the same for every reader.
const uploadKind = (job) => (/workday/i.test(job.source_key || "") || /myworkdayjobs\.com/i.test(job.url || "") ? ".docx" : ".pdf");

// The posting and the one file of each kind to upload, with every other file a click away unless `rest` is false.
function applyRow(job, href, rest = true, noteEl = null) {
  const posting = href ? h("a", { class: "btn", href, target: "_blank", rel: "noopener noreferrer" }, "Open posting") : null;
  // Once it's sent, the copies that went: the folder's files may have changed since. Documents has every one (#712).
  const sent = sentDocs(job);
  if (sent.files.length) {
    return h("div", { class: "row" }, posting, [sent.resume, sent.letter].filter(Boolean).map((file) => fileLink(file, sentLabel(file))));
  }
  const docs = job.files.filter((f) => /\.(pdf|docx|txt)$/.test(f));
  const kind = uploadKind(job);
  const pick = (name) => docs.find((f) => f.split("/").pop().includes(name) && f.endsWith(kind));
  const resume = pick("Resume");
  const letter = pick("Cover_Letter");
  const others = [...docs.filter((f) => f !== resume && f !== letter),
    ...[job.prep_file, job.fill_sheet].filter(Boolean)];
  const otherLabel = (file) => (file === job.prep_file ? "Interview prep brief" : file === job.fill_sheet ? "Fill sheet" : fileLabel(file));
  return h("div", { class: "stack" },
    h("div", { class: "row" },
      posting,
      rest ? postingGoneButton(job, () => triage(job, "gone", true, noteEl ? noteEl.value.trim() : "")) : null,
      resume ? fileLink(resume, `Resume (${kind})`) : null,
      letter ? fileLink(letter, `Cover letter (${kind})`) : null,
      typeof autofillButton === "function" ? autofillButton(job) : null),
    others.length && rest ? h("details", { class: "more-files" }, h("summary", {}, `All files (${others.length + [resume, letter].filter(Boolean).length})`),
      h("div", { class: "row" }, others.map((file) => fileLink(file, otherLabel(file))))) : null);
}

// Where Documents ends a draft to send: what To do's Send asks for once it's read (#728), with Overview's buttons. All are
// plain, so I applied stays the one gold button. What a stretch lacks and the list to go through come first, since most
// sends never open Overview (#773).
function sendBlock(job, href) {
  const text = job.draft_text || {};
  if (job.status !== "ready" || job.refreshing || job.posting_closed_at || (job.changed_since_check || []).length
    || !(text.resume || text.letter) || (editingDrafts.has(job.id) && job.can_edit)) return null;
  const buttons = applyRow(job, href, false);
  const advice = job.stretch_advice;
  return h("div", { class: "stack" },
    advice && (advice.gap || advice.unsupported.length) ? h("div", { class: "stretch-advice" }, stretchGap(advice)) : null,
    beforeSendBlock(job),
    buttons.querySelector("a") ? h("div", { class: "send-it" }, h("h3", {}, "Read it? Apply on the employer's site"), buttons,
      h("p", { class: "muted" }, "Then press I applied. Pyrite never submits anything.")) : null);
}

// The folds you've opened or shut, by job, or whatever else they're about, and name, so the page drawn again has them as
// you left them.
const foldsMoved = new Map();
const forgetFold = (id, name) => foldsMoved.delete(`${id} ${name}`);
function keptFold(id, name, props, label, ...children) {
  const { open = false, ...attrs } = props;
  const key = `${id} ${name}`;
  const fold = h("details", attrs, h("summary", {}, label), ...children);
  fold.open = foldsMoved.has(key) ? foldsMoved.get(key) : open;
  fold.addEventListener("toggle", () => (fold.open === open ? foldsMoved.delete(key) : foldsMoved.set(key, fold.open)));
  return fold;
}

// A part of Documents this moment doesn't ask for, a press away under its own heading (#688).
const panelFold = (job, name, label, open, ...children) => keptFold(job.id, name, { class: "panel-fold", open }, h("h3", {}, label), ...children);

// The tools that rewrite or prepare, which cost a Claude run or change files, folded: the header's main button is the
// one a blocked draft needs, and a draft that passed needs none. A line you've typed for one keeps it open. Once it's
// sent, all that's left is what readies you for the interview, so that isn't.
function toolsRow(job) {
  const rewrites = refreshButtons(job).filter(Boolean);
  const tools = [prepButton(job), typeof fillButton === "function" ? fillButton(job) : null].filter(Boolean);
  if (!rewrites.length && !tools.length) return null;
  const rows = [rewrites.length ? h("div", { class: "row rewrite-row" }, rewrites) : null,
    tools.length ? h("div", { class: "row" }, tools) : null];
  if (!rewrites.length) return h("div", {}, rows);
  return panelFold(job, "tools", "Rewrite or prepare", Boolean((drafts.get(job.id) || {}).rewriteAsk), rows);
}

// A checklist you tick as you go. It isn't saved: it's there so nothing on it is skipped in a hurry.
// Why it ranks where it does, under the facts' Fit (#554): where Score and Fit fall far apart and Claude's reason, the
// Score's arithmetic and the Priority's, and, for a draft in line to send, what put it at its place (#548). Once it's
// sent, its rank no longer matters, as the card has it. It explains both numbers and changes neither.
function rankBlock(job) {
  if (!NOT_SENT.includes(job.status)) return null;
  const reasons = job.score_reasons || [];
  const points = job.freshness_reasons || [];
  if (!reasons.length && !points.length && !job.fit_gap && !job.send_why && !job.judge_said) return null;
  const line = (label, text) => h("p", {}, h("strong", {}, label), text ? `: ${text}` : "");
  return h("div", { class: "rank-why" }, h("h3", {}, "Why it ranks here"),
    job.fit_gap ? h("div", { class: "callout" }, job.fit_gap) : null,
    job.judge_said ? h("div", { class: "callout" }, job.judge_said) : null,
    reasons.length ? line(`Score ${job.score}`, reasons.join(" · ")) : null,
    points.length ? line(`Priority ${job.rank}`, [`Score ${job.score}`, ...points].join(" · ")) : null,
    job.send_why ? line("In line to send", job.send_why) : null,
    keptFold(job.id, "means", {}, "What these mean", h("p", { class: "muted" }, `${SCORE_MEANS} ${FIT_MEANS} ${priorityMeans(job)}`)));
}

// What a stretch is missing and what you could honestly say about it, from the judging run (#579). The quoted lines are
// the fact bank's own, found there word for word when the page asked; Claude's own sentences passed the fact checks a
// prep brief passes, and one that didn't isn't shown. Once it's sent, the gap and the lines are what to prepare for the
// interview, so they stay, and only whether it's worth the try goes.
// What of a stretch's advice was held back, as the sentence about it says it.
const HELD_SAID = { gap: "about the gap", worth: "about whether it's worth the try" };
const heldSaid = (held) => (held || []).map((name) => HELD_SAID[name]).filter(Boolean).join(" and ") || "about the gap";

const quotedFact = (line) => `“${line}”`;

function stretchBlock(job) {
  const advice = job.stretch_advice;
  if (!advice) return null;
  return h("div", { class: "stretch-advice" }, stretchGap(advice),
    advice.lead_with.length ? h("div", {}, h("p", {}, h("strong", {}, "Lines of your fact bank to lead with"), ", word for word:"),
      h("ul", {}, advice.lead_with.map((line) => h("li", {}, quotedFact(line))))) : null,
    advice.worth && NOT_SENT.includes(job.status) ? h("p", {}, h("strong", {}, "Worth the try?"), ` ${advice.worth}`) : null,
    h("p", { class: "muted" }, "From Claude's judging run. The quoted lines are in your fact bank as written, and anything "
      + "Claude wrote here passed the same fact checks as a draft." + (advice.held_back
      ? ` What it wrote ${heldSaid(advice.held)} didn't pass them, so it isn't shown.` : "")));
}

// What a stretch lacks and what not to claim, on Overview and where Documents ends (#773).
function stretchGap(advice) {
  return [h("h3", {}, "What this stretch is missing"),
    advice.gap ? h("p", {}, advice.gap) : null,
    advice.unsupported.length ? h("p", {}, h("strong", {}, "Your fact bank lists it as unsupported"),
      `: ${advice.unsupported.map(quotedFact).join(", ")}. Don't claim it; say plainly you haven't done it.`) : null];
}

// What the board changed in the posting after this draft was written, with what writes it from the posting as it is now (#764).
function postingChanged(job) {
  const found = job.posting_changed;
  if (!found || refreshing(job)) return null;
  return h("p", { class: "posting-changed" }, `The posting changed on ${shortDate(found.at)}, after this was written: ${listed(found.what)}. `,
    h("button", { class: "btn small", type: "button", disabled: inDemo(), title: demoTitle(), onclick: () => startRefresh(job, "again") }, REWRITES.again.label));
}

function beforeSendBlock(job) {
  if (job.status !== "ready") return null;
  const items = ["Read it through: you'll be asked about every line.", ...state.before_send];
  return h("div", { class: "callout checklist" }, h("strong", {}, "Before you send"), postingChanged(job),
    h("ul", {}, items.map((item) => h("li", {}, h("label", {}, h("input", { type: "checkbox" }), " ", item)))));
}

function navBar(id) {
  const at = nav.indexOf(id);
  if (at < 0 || nav.length < 2) return null;
  const go = (to) => (to === undefined ? null : () => openJob(to));
  return h("div", { class: "row nav" },
    // The letters only while they're on (r4 QA 11), as Pass and Tailor show theirs.
    h("button", { class: "btn small", type: "button", disabled: at === 0, title: letterKeys() ? "Shortcut: K" : null, onclick: go(nav[at - 1]) }, "‹ Previous"),
    h("span", { class: "muted" }, `${at + 1} of ${nav.length}`),
    h("button", { class: "btn small", type: "button", disabled: at === nav.length - 1, title: letterKeys() ? "Shortcut: J" : null, onclick: go(nav[at + 1]) }, "Next ›"));
}

// The start of an email's text. Whoever sent it wrote every word, so it's a text node and nothing else: the server has
// already made it plain, turned each link into the name of its site and cut the quoted history.
const MAIL_TEXT_NOTE = "The start of the email, as plain text. Links show only the site they go to, and can't be opened from here.";
const mailText = (text) => h("blockquote", { class: "mail-text" }, text);

// Folded in the to-do list, so the list stays short until you want to read one. `key` is its item's.
function mailFold(key, text, cls = "mail-fold") {
  return keptFold(key, "mail", { class: cls }, "Read its text", h("p", { class: "muted mail-note" }, MAIL_TEXT_NOTE), mailText(text));
}

// The email you last logged a status over, beside what asks for the day or the step it gave (store.settled_mail).
function mailRead(key, mails, cls = "mail-read") {
  if (!mails || !mails.length) return null;
  return keptFold(key, "mail-read", { class: cls }, mails.length === 1 ? "Read their email" : `Read their ${mails.length} emails`,
    h("p", { class: "muted mail-note" }, MAIL_TEXT_NOTE), mails.map((mail) => [h("p", { class: "reply-detail" }, replyDetailShown(mail.detail)), mailText(mail.excerpt)]));
}

// What a possible reply looks like, from plain rules on its subject and text. A receipt is left out before it gets here.
const REPLY_LOOKS = { rejection: "looks like a rejection", response: "looks like a response" };

// The sender and subject come from whoever sent the mail, so they stay plain text.
// A matched email's line as inbox.py stores it ends "Date: 2026-12-08 10:18 UTC". The line is also what a later match
// is told apart by, so it's stored as it is and only shown with the time where you are, as every other date here is.
function replyDetailShown(line) {
  const found = /^(.*\| Date: )(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2})(?::\d{2})? UTC$/s.exec(line || "");
  if (!found) return line || "";
  const when = new Date(`${found[2]}T${found[3]}:00Z`);
  if (Number.isNaN(when.getTime())) return line;
  const year = when.getFullYear() === new Date().getFullYear() ? undefined : "numeric";
  return found[1] + when.toLocaleString(undefined, { month: "short", day: "numeric", year, hour: "numeric", minute: "2-digit" });
}

// The email a job's panel shows: the one whose To do item, or whose name on another job, you opened it from, or the first.
let replyOpened = null;
function replyShown(job) {
  const reply = job.possible_reply;
  const opened = reply && replyOpened && replyOpened.id === job.id && (reply.waiting || []).find((one) => one.detail === replyOpened.line);
  return opened ? { ...reply, ...opened } : reply;
}

function openReplyJob(id, line, list) {
  replyOpened = { id, line };
  drawerTab = "overview";
  return openJob(id, list);
}

// The jobs one email may be about, each opening its own. Dismiss settles it on all of them, so all are named, however
// many. Two with one title say when you applied, or their numbers where that's the same day too.
function replyJobs(line, jobs, lead, list) {
  const at = (job) => job.company.trim().toLowerCase();
  const across = jobs.some((job) => at(job) !== at(jobs[0]));
  const title = (job) => (across ? `${job.company}: ${job.title}` : job.title);
  const dated = (job) => (job.applied_at ? `${title(job)}, applied ${shortDate(appliedDay(job))}` : title(job));
  const alone = (name) => (job) => jobs.filter((other) => name(other) === name(job)).length === 1;
  const name = (job) => (alone(title)(job) ? title(job) : alone(dated)(job) ? dated(job) : `${dated(job)}, job ${job.id}`);
  return h("div", { class: "reply-jobs" }, lead ? h("span", { class: "muted" }, lead) : null, h("ul", {}, jobs.map((job) => h("li", {},
    h("button", { class: "linkish", type: "button", onclick: () => openReplyJob(job.id, line, list) }, name(job)),
    job.interviewed ? h("span", { class: "muted" }, " (interviewed)") : null))));
}

const REPLY_MORE = (reply) => `One of ${reply.count} messages here. The next shows once this one is dismissed.`;

// On a job's own page: the others the same email is on.
const replyAlso = (reply) => (reply.also && reply.also.length ? replyJobs(reply.detail, reply.also, "The same email is also on:") : null);

// What a press that logs a status leaves: it settles all the mail on that job, and on that job alone, since only you know if it answers the rest.
function replyStays(job, body) {
  const reply = ["heard_back", "status", "accept"].includes(body.action) && job.possible_reply ? replyShown(job) : null;
  if (!reply) return "";
  // The rest never showed, as they'd have done one by one with Dismiss.
  const rest = reply.count - 1;
  const more = rest > 0 ? ` ${plural(rest, "more email")} here ${rest === 1 ? "was settled too: read it" : "were settled too: read them"} under Activity.` : "";
  if (!reply.shared) return more;
  if (reply.shared > 1) return `${more} ${reply.shared} of its emails are still listed for other jobs.`;
  const also = (reply.also || []).length;
  return more + (also ? ` The email is still listed for ${plural(also, "other job")}.` : " Another of its emails is still listed for other jobs.");
}

// The ways to dismiss an email from a job: on every job it's on, which the page names beside it, or on this one alone.
// Each names the message, so the next one then shows (#861), and answers what came of it, with Undo.
function replyPresses(job, reply) {
  const also = reply.also || [];
  const body = { action: "dismiss_reply", reply: reply.detail };
  const press = (label, more, title, said) => ({ label, title, body: { ...body, ...more },
    done: (answer) => (answer.dismissed.length ? said(answer.dismissed.length) : "That email was settled already."),
    undo: (answer) => (answer.dismissed.length ? async () => {
      await api(`/api/job/${job.id}/action`, { action: "undo_dismiss", events: answer.dismissed });
      // Then focus goes to the button that dismissed it, which is back.
      return () => {
        const back = pressButtons(job.id, { ...body, ...more }).find(focusShown);
        if (!back) return false;
        back.focus({ preventScroll: true });
        back.scrollIntoView({ block: "nearest" });
        return true;
      };
    } : null) });
  const left = reply.count > 1 ? ` ${plural(reply.count - 1, "message")} left there.` : "";
  if (!also.length) {
    return [press("Dismiss", {}, "It isn't a reply to this application, or there's nothing in it to act on. The timeline keeps it.",
      () => `Dismissed for ${stageNamed(job)}.${left}`)];
  }
  const all = also.length === 1 ? "both" : `all ${also.length + 1}`;
  const at = (one) => one.company.trim().toLowerCase();
  const where = also.every((other) => at(other) === at(job)) ? ` at ${job.company}` : "";
  return [press(`Dismiss for ${all} jobs`, { jobs: [job.id, ...also.map((other) => other.id)] },
    "There's nothing in it to act on for any of the jobs named here. Their timelines keep it.",
    (count) => `Dismissed for ${count === also.length + 1 ? `${all} jobs` : plural(count, "job")}${where}.`),
  press("Dismiss for this job only", {}, "It stays listed for the other jobs named.",
    () => `Dismissed for ${stageNamed(job)}. Still listed for ${plural(also.length, "other job")}.`)];
}

// A second press at the same spot this soon after a Dismiss is a double click's. What's drawn under it by then is the next
// message's Dismiss, or worse a button that logs a rejection, so nothing gets it. A key presses whatever has focus by then,
// and one held down goes on pressing, so only another Dismiss refuses a second key, and nothing gets a held one's.
const REPLY_AGAIN_MS = 700;
let replyPress = { x: 0, y: 0, at: -Infinity };
let replyKeyHeld = false;
const replyGuard = (button, id) => Object.assign(button, { dismisses: id });
const replyRefuse = (event) => {
  event.preventDefault();
  event.stopImmediatePropagation();
};
document.addEventListener("click", (event) => {
  const now = { x: event.clientX, y: event.clientY, at: performance.now() };
  const button = event.target.closest ? event.target.closest("button") : null;
  const dismisses = Boolean(button && button.dismisses);
  const byKey = !event.detail;
  const again = now.at - replyPress.at < REPLY_AGAIN_MS && Math.hypot(now.x - replyPress.x, now.y - replyPress.y) < 12 && (dismisses || !byKey);
  if (dismisses && byKey) replyKeyHeld = true;
  // Pressed on something else it goes on refusing, so a third click never logs anything. On Dismiss it doesn't, for you to
  // press your way down the list.
  if (dismisses !== again) replyPress = now;
  if (again) replyRefuse(event);
}, { capture: true });
document.addEventListener("keydown", (event) => {
  if (!event.repeat) replyKeyHeld = false;
  else if (replyKeyHeld && ["Enter", " "].includes(event.key)) replyRefuse(event);
}, { capture: true });

function replyDismiss(job, reply = job && job.possible_reply, cls = "btn small") {
  if (!job || !reply) return null;
  return replyPresses(job, reply).map((press) => replyGuard(stageAct(job, press.label, press.body, { cls, title: press.title, done: press.done, undo: press.undo,
    focus: (at) => replyNext(at, press.body.jobs || [job.id]) }), job.id));
}

// Waiting to hear moves each job an email was dismissed for out of its group, so focus goes on to the Dismiss of the next
// that still has mail, or back to the one before, unless you've gone somewhere yourself. A job with another message keeps it.
function replyNext(at, settled) {
  if (stageAt !== "waiting" || $("view-stage").hidden) return "";
  const dismisses = () => [...$("stage-page").querySelectorAll("button")].filter((button) => button.dismisses && focusShown(button));
  const left = dismisses().filter((button) => !settled.includes(button.dismisses));
  const next = left.find((button) => at.compareDocumentPosition(button) & Node.DOCUMENT_POSITION_FOLLOWING) || left[left.length - 1];
  let gone = false;
  const go = () => { gone = true; };
  ["keydown", "pointerdown"].forEach((kind) => document.addEventListener(kind, go, { capture: true, once: true }));
  return () => {
    ["keydown", "pointerdown"].forEach((kind) => document.removeEventListener(kind, go, { capture: true }));
    const on = (id) => dismisses().find((button) => button.dismisses === id);
    const target = on(at.dismisses) || (next && on(next.dismisses));
    if (gone || stageAt !== "waiting" || !target) return;
    target.focus({ preventScroll: true });
    target.scrollIntoView({ block: "nearest" });
  };
}

// The Dismiss of an email's item on To do, for every job it names.
function orderDismiss(o) {
  const [first, ...also] = o.jobs || [];
  const job = first && state.jobs.find((one) => one.id === first.id);
  return (replyDismiss(job, { detail: o.reply, also, count: 1 }, "btn dismiss") || [])[0];
}

// A possible reply on a page whose other buttons already say what came of the job: its line, Dismiss, then its text.
function replyStrip(job) {
  const reply = job.possible_reply;
  if (!reply) return null;
  return h("div", { class: "callout reply-strip", "data-job": String(job.id) },
    h("strong", {}, REPLY_LOOKS[reply.kind] ? `Possible reply: ${REPLY_LOOKS[reply.kind]}` : "Possible reply"),
    h("p", { class: "reply-detail" }, replyDetailShown(reply.detail)), replyAlso(reply),
    h("div", { class: "row reply-actions" }, replyDismiss(job), reply.count > 1 ? h("span", { class: "muted" }, REPLY_MORE(reply)) : null),
    reply.excerpt ? keptFold(job.id, "reply", {}, "Read its text", h("p", { class: "muted mail-note" }, MAIL_TEXT_NOTE), mailText(reply.excerpt)) : null);
}

// A scam's signs in the posting's own words, with the sentence, since an employer's warning about fraud can read like one.
const postingScam = (job) => `The posting itself: ${job.scam_signs.map((sign) => sign[0].toLowerCase() + sign.slice(1)).join("; ")}.${job.scam_said ? ` “${job.scam_said}”` : ""} ${job.scam_sure
  ? "Real employers don't, though some warn of it." : "Some real ones do. Check it on the company's own site."}`;

// Mail naming the company that looked like a scam, at the top of the panel on every tab, whether or not there's a possible
// reply to read: what it warns of matters most when you're about to act on the job.
const scamWarning = (job) => (job.scam_alert ? h("div", { class: "callout bad scam-warning" }, pill("bad", "Possible scam"),
  ` ${scamSaid(job, job.company)}`) : null);

// What a warning's mark says too, on a card and each stage's page. One that may be a real background check says what to ask
// the employer (mail.background_check).
const scamSaid = (job, company = "this company") => {
  const { reasons, check } = job.scam_alert;
  return `Mail naming ${company} looked like a scam: ${reasons.join("; ")}.${check ? ` ${check}` : ""}`;
};

function replyBlock(job) {
  const reply = replyShown(job);
  if (!reply) return null;
  const more = reply.count > 1 ? ` ${REPLY_MORE(reply)}` : "";
  const looks = REPLY_LOOKS[reply.kind];
  const log = (label, kind, more = {}, cls = "btn primary") => h("button", { class: cls, type: "button", title: more.encouraged ? ENCOURAGED_MEANS : null,
    onclick: () => {
      const body = { action: "heard_back", kind, reply: reply.detail, ...more };
      const moves = movesTo(job, body);
      const what = kind === "reply" ? "reply" : "rejection";
      tryAct(job.id, body, undefined, ["update"], { stage: job.status, landed: () => toast(`Logged the ${what} for ${stageNamed(job)}.${replyStays(job, body)}`, moves ? undoOf(job.id) : null) });
    } }, label);
  // The one step the text points to, beside Dismiss. The status buttons below still offer every other, but on a job the
  // board check marked ghosted they only offer Reopen, so both are here (#747). So are they after an interview, where a no
  // may come in words that get no label (#846).
  const ghosted = job.status === "ghosted";
  const either = ghosted || !reply.kind && reply.interviewed && ["applied", "responded", "interviewing"].includes(job.status);
  const quick = reply.kind === "rejection" && ["applied", "responded", "interviewing", "ghosted"].includes(job.status)
    ? [log("Log the rejection", "rejected"), log(ENCOURAGED_LABEL, "rejected", { encouraged: true }, "btn"),
      ghosted ? log("Log the reply", "reply", {}, "btn") : null]
    : either ? [log("Log the reply", "reply"), log("Log the rejection", "rejected", {}, "btn")]
      : reply.kind === "response" && job.status === "applied" ? log("Log the reply", "reply") : null;
  const gone = replyOpened && replyOpened.id === job.id && reply.waiting && !reply.waiting.some((one) => one.detail === replyOpened.line);
  return h("div", { class: "callout" },
    gone ? h("p", { class: "muted" }, "The email you opened was settled already. This is another one.") : null,
    h("strong", {}, looks ? `Possible reply: ${looks}` : "Possible reply"),
    h("p", { class: "reply-detail" }, replyDetailShown(reply.detail)), replyAlso(reply),
    h("div", { class: "row reply-actions" }, quick, replyPresses(job, reply).map((press) => replyGuard(h("button", { class: "btn", type: "button", title: press.title,
      onclick: () => tryAct(job.id, press.body, undefined, [], { landed: (answer) => {
        replyOpened = null;
        toast(press.done(answer), press.undo(answer));
      } }) }, press.label), job.id))),
    h("p", {}, `An automatic match${looks ? " on the sender and company, and a guess at what it says from its words" : ""}, which changes nothing by itself. `
      + (job.status === "accepted" ? `Check the address it's from and read the email. If the offer fell through, press Reopen.${more}`
        : `${looks ? "Read" : "Check the address it's from, read"} the email, then update the status if it's real.${more}`)),
    reply.excerpt ? [h("p", { class: "muted mail-note" }, MAIL_TEXT_NOTE), mailText(reply.excerpt)] : null);
}

// Each number and term a finding lists, with the line of the draft it's on, as a quoted claim already shows its own
// (#531). The lines are the ones the check flagged it on, held to the documents as they are now; a finding that quotes
// its line has none, and one the server can't place for certain says so rather than guess.
const FLAGGED_LINES_SHOWN = 3;
// The fact a blocked number contradicts, under it (#584): only one that plainly measures the same thing (#614).
const nearFact = (fact) => (fact ? h("div", { class: "near-fact" }, "Your facts say: ", h("q", {}, fact.text)) : null);

function flaggedLines(at) {
  if (!at || !((at.values || []).length || (at.unplaced || []).length)) return null;
  const unplaced = (at.unplaced || []).length
    ? h("li", { class: "flagged-unplaced" }, h("strong", {}, at.unplaced.join(", ")), `: ${at.why}.`) : null;
  return h("ul", { class: "flagged-lines" }, (at.values || []).map((value) => {
    const shown = value.lines.slice(0, FLAGGED_LINES_SHOWN);
    const more = value.lines.length - shown.length;
    return h("li", {}, h("strong", {}, value.value), ` is on ${at.file}, ${value.lines.length === 1 ? "line" : "lines"} `,
      shown.map((line, i) => [i ? ", " : "", `${line.line}: `, h("q", {}, line.text)]),
      more ? ` and ${plural(more, "more line")}` : "", nearFact(value.fact));
  }), unplaced);
}

// What blocked a draft, as the server puts it by line (drafts.blocked_box): each line quoted once, with every reason
// after it, then the findings about no one line (#625). A line offered to confirm is only counted here, since it's
// quoted under "Is this line true as written?" below (#532, #564).
const BLOCKED_LINES_SHOWN = 4;

// One line, with its words unless `below` says they're quoted further down. Being tailored's cards have it too (#661).
const blockedLine = (line, below = false) => h("li", { class: "blocked-line" },
  h("div", {}, h("span", { class: "muted" }, `${line.file}, line ${line.line}`), below ? ", quoted below" : [": ", h("q", {}, line.text)]),
  line.reasons.length ? h("div", {}, "Blocked for: ", h("strong", {}, line.reasons.join(", ")), ".") : null,
  line.notes.map((note) => h("div", {}, sentence(note))),
  line.record ? h("div", {}, line.record) : null,
  line.facts.map((text) => nearFact({ text })));

function blockedList(job, list) {
  const box = job.blocked_box || { lines: [], other: [] };
  // A sent or older draft's verdict is a record, said as it was.
  if (job.status !== "needs_fix") return list(job.check_result.errors, (job.check_where || {}).errors);
  const confirm = (job.confirm_covers || []).some(Boolean) ? blockedLines(job) : 0;
  const pointer = confirm ? h("p", { class: "confirm-pointer" }, `${plural(confirm, "line")} to confirm, below. `
    + `${confirm === 1 ? "It's" : "They're"} blocked for ${blockedFor(toConfirmLines(job))}.`) : null;
  const below = new Set(Object.entries(job.confirmable || {}).flatMap(([kind, entries]) => entries.filter((entry) => !entry.later)
    .map((entry) => `${DRAFT_FILES[kind]}:${entry.line}`)));
  const item = (line) => blockedLine(line, below.has(`${line.file}:${line.line}`));
  const shown = box.lines.slice(0, BLOCKED_LINES_SHOWN);
  const rest = box.lines.slice(BLOCKED_LINES_SHOWN);
  return [pointer,
    shown.length ? h("ul", { class: "blocked-lines" }, shown.map(item)) : null,
    rest.length ? h("details", {}, h("summary", {}, plural(rest.length, "more line")), h("ul", { class: "blocked-lines" }, rest.map(item))) : null,
    box.other.length ? h("ul", {}, box.other.map((finding) => h("li", {}, finding))) : null];
}

// A finding that a number or a term isn't in your sources, which only a fact can clear: no line confirmed as honest does.
const NOT_SOURCED = / (?:has numbers|has percentages|spells out numbers|claims a multiple) not in the fact bank| names terms not in your approved sources| repeats terms from the posting/;

// Which of those are about a number, which a sum can cause, rather than a term.
const NOT_SOURCED_NUMBER = / not in the fact bank/;

// The honest ways past a number or term the sources don't have (#569), under the lines, with their buttons. A line
// Claude wrote and you haven't edited is most likely Claude's invention, so its rewrite comes first, and adding it as a
// fact second; one you wrote is yours to change or to add (#584). Add it opens Profile › Achievements with the blocked
// lines written in as facts, for you to make true and save. The rest is folded, so the buttons stay in view (#625).
function notSourcedBlock(job) {
  const errors = ((job.check_result && job.check_result.errors) || []).filter((error) => NOT_SOURCED.test(error));
  const recheck = job.status === "needs_fix" ? recheckButton(job) : null;
  if (job.status !== "needs_fix" || !errors.length) return recheck;
  const numbers = errors.some((error) => NOT_SOURCED_NUMBER.test(error));
  const terms = errors.some((error) => !NOT_SOURCED_NUMBER.test(error));
  const lines = job.blocked_lines || [];
  // A line your own record contradicts, such as a win it calls a finalist, is to change, never to add (#603).
  const against = lines.filter((line) => line.against);
  const offered = lines.filter((line) => !line.against);
  // One that only shares words with a line under Unsupported may be about something else, which only you can say.
  const doubted = offered.filter((line) => line.ruled_out);
  const plain = offered.filter((line) => !line.ruled_out);
  const rewrite = job.hand_edited ? "" : { resume: "Refresh resume", letter: "Refresh cover letter" }[job.blocked_fix] || "";
  const several = offered.length > 1;
  const them = (many) => (many ? "them" : "it");
  const isnt = several ? "they aren't" : "it isn't";
  const its = several ? "they're" : "it's";
  // Lines are named when some can be added and some can't, since "it" would be either.
  const mixed = against.length > 0 && offered.length > 0;
  const lineNames = (some) => `line${some.length === 1 ? "" : "s"} ${listed(some.map((line) => line.line))}`;
  const contrary = `${capital(lineNames(against))} ${against.length === 1 ? "goes" : "go"} against your record, so`;
  const ways = [
    mixed && rewrite ? `${rewrite} rewrites the lines from your fact bank. ${contrary} ${against.length === 1 ? "it has" : "they have"} to change.` : null,
    mixed && !rewrite ? `${contrary} change ${them(against.length > 1)}.` : null,
    !offered.length && against.length ? `Your record says otherwise. ${rewrite ? `${rewrite} rewrites ${them(against.length > 1)} from your fact bank.`
      : "Change the draft to say what it says."}` : null,
    !offered.length && !against.length && rewrite ? `${rewrite} rewrites the draft from your fact bank.` : null,
    mixed && rewrite || !offered.length ? null : rewrite ? `If ${isnt} true, ${rewrite} rewrites ${them(several)} from your fact bank.`
      : offered.some((line) => line.facts.length) ? "If your fact is right, change the line to match it."
        : `If ${mixed ? `${lineNames(offered)} ${several ? "aren't" : "isn't"}` : isnt} true, take ${them(several)} out of the draft.`,
    plain.length ? `If ${mixed || doubted.length ? `${lineNames(plain)} ${plain.length > 1 ? "are" : "is"}` : its} true, add ${them(plain.length > 1)} to your fact bank.` : null,
    ...doubted.map((line) => `Your facts rule out “${line.ruled_out}”. If ${lines.length > 1 ? lineNames([line]) : "this line"} is about something else and true, add it.`),
  ].filter(Boolean);
  const add = offered.length ? h("button", { class: "btn", type: "button", onclick: () => {
    profileFactsToAdd = lines;
    closeDrawer();
    profileFactsFrom = { job: job.id, tab: tabAddress() };
    showTab("profile/achievements", true);
  } }, several ? `Add ${offered.length} lines to your fact bank` : "Add it to your fact bank") : null;
  const lost = (job.rewrites_your_edit || []).map((kind) => REWRITES[kind].label);
  return h("div", { class: "not-sourced" },
    h("ul", {}, ways.map((way) => h("li", {}, way))),
    lost.length ? h("p", { class: "muted" }, `${lost.join(" and ")} would throw away your edit${lost.length > 1 ? "s" : ""}.`) : null,
    approveTerms(job, [add, recheck ? recheck.firstChild : null].filter(Boolean)),
    !offered.length ? null : h("details", {}, h("summary", {}, "True, but still blocked?"),
      numbers ? h("p", {}, "A number has to be in your fact bank as written, so a sum or a rounded figure blocks. Give its parts, such as "
        + "“3 PhD students and 2 MSc theses” rather than “5 researchers”.") : null,
      terms ? h("p", {}, "A term passes in words your fact bank uses, or once you approve it, here or under Profile › Skills and terms.") : null,
      h("p", {}, "Confirming a line as honest covers only titles, roles and wins.")));
}

function checkBlock(job) {
  if (checkingAgain.has(job.id)) return verdictBox("verdict", checkingAgain.get(job.id));
  const result = job.check_result;
  if (!result) return null;
  const where = job.check_where || {};
  const list = (items, at = []) => h("ul", {}, items.map((item, i) => h("li", {}, item, flaggedLines(at[i]))));
  // A ready draft whose pass no longer covers it says so here too, where its verdict would be.
  const verdict = passedBlock(job) || (job.status === "ready" ? changedBlock(job) : null);
  const blocks = verdict ? [verdict] : [];
  if (result.errors && result.errors.length) {
    blocks.push(verdictBox("bad verdict", "The assay blocked this draft", blockedList(job, list), notSourcedBlock(job)));
  }
  const confirming = confirmLinesBlock(job);
  if (confirming) blocks.push(confirming);
  blocks.push(...worthALook(job, where.warnings));
  // The drafter is worth naming only when it's an older one. Before sending, the warning to rebuild already says so.
  if (job.frozen && (job.older_drafter || []).length) {
    blocks.push(h("p", { class: "muted" }, `Sent with drafter ${job.older_drafter.join(" and ")}. What was sent is the record, so it isn't rebuilt.`));
  }
  return blocks;
}

// A box for why, opened under what it's about, with Save and Cancel. Enter saves, Escape closes it, and either way focus
// goes back to the button that opened it unless what it did redraws the page. `send(reason, extra)` does the work, and
// may answer that it needs a code. An open one holds off redraws of the panel (redrawKeeping), as a code's box does.
let reasonForms = 0;
function askReason(opener, holder, { label, note, go, send }) {
  // One at a time. What was typed in another is kept for when it's opened again.
  document.querySelectorAll(".reason-form").forEach((other) => other.putAway());
  const id = `reason-${++reasonForms}`;
  const error = h("p", { class: "error", role: "alert" });
  const input = h("input", { id, maxlength: "300", autocomplete: "off", "aria-describedby": `${id}-note` });
  input.value = opener.typedReason || "";
  const save = h("button", { class: "btn primary", type: "button" }, go);
  const close = () => { form.remove(); opener.typedReason = ""; opener.disabled = false; opener.focus(); };
  const run = (extra) => send(input.value.trim(), extra);
  save.addEventListener("click", async () => {
    error.textContent = "";
    if (!input.value.trim()) {
      error.textContent = "Say why, in a few words. It's kept beside this so you can see later why it was fine.";
      input.focus();
      return;
    }
    save.disabled = true;  // Until it's answered, and for as long as a code's box is open under it.
    try {
      await run({});
    } catch (err) {
      if (err.status !== 428) {
        error.textContent = err.message;
        save.disabled = false;
        input.focus();
        return;
      }
      input.disabled = cancel.disabled = true;
      const prompt = codePrompt(err.data, (requestId, code) => run({ request_id: requestId, code }), close);
      form.append(prompt);
    }
  });
  const cancel = h("button", { class: "btn", type: "button", onclick: close }, "Cancel");
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.isComposing && !save.disabled) save.click();
    if (e.key === "Escape") {
      e.stopPropagation();  // Closes this, not the panel it's in.
      close();
    }
  });
  const form = h("div", { class: "reason-form stack" }, h("label", { for: id }, label), input,
    h("p", { class: "muted", id: `${id}-note` }, note), h("div", { class: "row" }, save, cancel), error);
  form.putAway = () => { opener.typedReason = input.value; form.remove(); opener.disabled = false; };
  opener.disabled = true;
  holder.append(form);
  input.focus();
}

// After a finding is allowed or a term approved: the page and, if it's open, the panel, drawn from the new record, with
// focus on what says so and the result read out.
async function findingSettled(job, said) {
  document.querySelectorAll(".reason-form").forEach((form) => form.remove());  // Or it would hold off the redraw.
  await refresh();
  const panel = openJobId === job.id && !$("drawer").hidden;
  if (panel) await openJob(job.id);
  const within = $(panel ? "drawer" : "stage-page");
  const box = within.querySelector(".findings-box") || within.querySelector(".allowed-findings > summary") || within.querySelector(".verdict");
  if (box) box.focus();
  announce(said);
}

// What the assay warns about, each with Allow, which keeps your reason and stops it asking (allowed.py), then what you've
// allowed, folded, each with its reason and a way back. A term it asks about can be approved from here too. Once sent it's
// a record, so there's nothing to press.
function worthALook(job, at = []) {
  const result = job.check_result || {};
  const warnings = result.warnings || [];
  const fine = result.allowed || [];
  const acts = !job.frozen;
  const item = (finding, i) => {
    const li = h("li", { class: "finding" }, h("span", {}, finding), flaggedLines(at[i]));
    if (!acts) return li;
    const line = (job.warns_of_line || [])[i];
    const button = h("button", { class: "btn small", type: "button", disabled: inDemo(), title: demoTitle(), "aria-label": `Allow: ${clip(finding, 160)}`,
      onclick: () => askReason(button, li, {
        label: "Why is this fine?", go: "Allow",
        note: line ? "It stops asking about this line in every draft, until the line changes." : "It stops asking about this in this draft.",
        send: async (reason) => {
          await api("/api/findings/allow", { job: job.id, finding, reason });
          await findingSettled(job, `Allowed. ${line ? "This line isn't asked about again, in any draft." : "It isn't asked about again in this draft."}`);
        } }) }, "Allow");
    li.append(h("div", { class: "row finding-acts" }, button));
    return li;
  };
  // A draft blocked for a number or term has them with its verdict (notSourcedBlock).
  const terms = job.status === "needs_fix" && (result.errors || []).some((error) => NOT_SOURCED.test(error)) ? null : approveTerms(job);
  const kept = (row) => {
    const error = h("p", { class: "error", role: "alert" });
    const stop = h("button", { class: "btn small", type: "button", disabled: inDemo(), title: demoTitle(), "aria-label": `Stop allowing: ${clip(row.finding, 160)}`,
      onclick: async () => {
        stop.disabled = true;
        try {
          await api("/api/findings/stop", { job: job.id, finding: row.finding });
          await findingSettled(job, "It's back under Worth a look.");
        } catch (err) {
          error.textContent = err.message;
          stop.disabled = false;
        }
      } }, "Stop allowing");
    return h("li", { class: "allowed-finding" }, h("span", {}, row.finding),
      h("p", {}, h("strong", {}, "Your reason: "), row.reason, h("span", { class: "muted" }, ` ${shortDate(row.at)}, ${row.everywhere ? "for this line in every draft" : "for this draft"}.`)),
      acts ? h("div", { class: "row finding-acts" }, stop) : null, error);
  };
  return [
    warnings.length ? h("div", { class: "callout findings-box", tabindex: "-1" }, h("strong", {}, "Worth a look"), h("ul", {}, warnings.map(item)), terms) : null,
    fine.length ? h("details", { class: "allowed-findings" }, h("summary", {}, `Allowed by you (${fine.length})`), h("ul", {}, fine.map(kept))) : null].filter(Boolean);
}

// A button for each term the findings ask about that no source has, which adds it to your approved terms with your
// reason. It asks for a code, since it holds for every draft, then checks this one again. `beside` are buttons it goes
// in one row with, so the ways out of a block stay in view together.
function approveTerms(job, beside = []) {
  const terms = job.frozen ? [] : job.terms_asked || [];
  if (!terms.length) return beside.length ? h("div", { class: "row" }, beside) : null;
  const holder = h("div", { class: "approve-terms" });
  holder.append(h("div", { class: "row" }, beside, terms.map((term) => {
    const button = h("button", { class: beside.length ? "btn" : "btn small", type: "button", disabled: inDemo(), title: demoTitle() || `If ${term} is true of you, add it to your approved terms`, onclick: () => {
      askReason(button, holder, {
        label: `How is ${term} true of you?`, go: `Approve ${term}`,
        note: "It goes into your approved terms with your reason, for every draft. Take it out in Profile › Skills and terms.",
        send: async (reason, extra) => {
          const data = await api("/api/blocked-terms/approve", { job: job.id, term, reason, ...extra });
          const found = data.check ? await checkFound(job.id, job.status) : "";
          await findingSettled(job, [`Approved ${term}.`, found, othersChecked(data.rechecked)].filter(Boolean).join(" "));
        } });
    } }, `Approve ${term}`);
    return button;
  })));
  return holder;
}

// The fewest skill terms a posting must have before the share of them is worth acting on, the same as the assay's
// (checks.OVERLAP_MIN_TERMS): of three, one more or less is a third.
const OVERLAP_MIN_TERMS = 5;

// Whether the share has advice with it, and what that says when it's too high or too low.
function overlapAdvice(overlap) {
  // A check from before `wanted` was kept has none.
  const judged = (overlap.wanted ?? (overlap.covered || []).length + (overlap.missing || []).length) >= OVERLAP_MIN_TERMS;
  return { judged, band: !judged ? ""
    : overlap.pct > 85 ? " That's high enough to read as copied from the posting, which screeners now mark down: aim for 60 to 80%."
    : overlap.pct < 40 ? " Below about 40%, a filter on skills may not pick it up." : "" };
}

// How much of the posting's skill terms the resume uses, under the resume itself.
function overlapNote(job) {
  const overlap = (job.check_result || {}).overlap;
  if (!overlap || overlap.pct === null || checkingAgain.has(job.id)) return null;
  const missing = overlap.missing.length ? ` Not on the resume: ${overlap.missing.join(", ")}.` : "";
  const pct = overlap.pct;
  // Once sent, the figure is a fact about what the company has, and advice to change it can't be acted on.
  const band = job.frozen ? "" : overlapAdvice(overlap).band;
  const uses = job.frozen ? "The resume sent uses" : "The resume uses";
  return h("p", { class: "muted" }, `${uses} ${pct}% of the skill terms in this posting.${job.frozen ? "" : missing}${band}`);
}

// The verdict on a draft that's ready to send, where a blocked one shows what blocked it (#306): only while the pass
// still covers the files and the sources as they are now. Once either changes, Overview and checkBlock() say to check it
// again instead.
// A pass from before Pyrite recorded what it covered can't say that, so it shows nothing here, and nor does a draft
// being refreshed, whose pass covers a file the refresh is replacing.
const SINCE_CHECKED = "Nothing it was checked against has changed since.";
function passedBlock(job) {
  const result = job.check_result;
  if (!result || !result.ok || !result.checked || !result.checked_sources || job.status !== "ready"
    || job.refreshing || (job.changed_since_check || []).length) return null;
  const when = result.checked_at ? ` ${agoWords(result.checked_at)}` : "";
  const warned = (result.warnings || []).length;
  const lines = confirmedLines.get(job.id) || [];
  return verdictBox("good passed verdict",
    // A pass with warnings says so in its first words, as the lists of drafts to send mark it (#582).
    ...(warned ? [`Passed, with ${warned === 1 ? "1 thing" : `${warned} things`} worth a look`, h("p", {}, `Checked${when}. ${SINCE_CHECKED}`)]
      : ["The assay passed this draft", `${when}. ${SINCE_CHECKED}`]),
    confirmedNote(job.confirmed_in_draft || []),
    lines.length && othersChecked(confirmedOthers.get(job.id)) ? h("p", {}, othersChecked(confirmedOthers.get(job.id))) : null,
    // Just confirmed here, the note above says why it passed now, and what blocked it was that line.
    lines.length ? null : retriedNote(job));
}

// The lines this draft passed with because you confirmed them, for as long as it holds them (#637).
function confirmedNote(lines) {
  if (!lines.length) return null;
  if (lines.length === 1) return h("p", {}, `1 line passed because you confirmed it: “${lines[0]}”`);
  return h("div", {}, h("p", {}, `${lines.length} lines passed because you confirmed them:`), h("ul", {}, lines.map((line) => h("li", {}, `“${line}”`))));
}

// 1st, 2nd, 3rd, 4th … 11th, 12th, 13th, 21st.
const ordinal = (n) => `${n}${[11, 12, 13].includes(n % 100) ? "th" : { 1: "st", 2: "nd", 3: "rd" }[n % 10] || "th"}`;

// Whether its pass is that of a rewrite you asked for, which its own line under the verdict says: what the one before was
// blocked for is what you asked it to fix (#710).
const passedByRewrite = (job) => Boolean(job.refresh && job.refresh.state === "done" && job.check_result
  && toDate(job.check_result.checked_at) <= toDate(job.refresh.at));

// A draft that passed after the assay blocked a try at it, with what the first was blocked for (#524): the clearest sign
// the check caught something, and where to read closest. Every finding of that try is there, the first in the sentence
// and the rest under a toggle, so none goes unread. One that passed first time says nothing here.
function retriedNote(job) {
  const after = job.passed_after;
  if (!after || !after.blocked || passedByRewrite(job)) return null;
  const tries = `Passed on the ${ordinal(after.blocked + 1)} try.`;
  const findings = (after.findings || []).length ? after.findings : [after.first].filter(Boolean);
  if (!findings.length) return h("p", { class: "passed-retried" }, `${tries} Read this draft closely before you send it.`);
  const first = findings[0];
  const stop = /[.!?…]['"’”]*$/.test(first) ? "" : ".";
  if (findings.length === 1) {
    return h("p", { class: "passed-retried" }, `${tries} The 1st was blocked for: ${first}${stop} Read the same part of this draft closely before you send it.`);
  }
  const rest = findings.length - 1;
  return h("div", { class: "passed-retried" },
    h("p", {}, `${tries} The 1st was blocked for ${findings.length} problems. The first: ${first}${stop} Read the parts they name closely before you send it.`),
    h("details", {}, h("summary", {}, `The other ${rest === 1 ? "problem" : `${rest} problems`}`),
      h("ul", {}, findings.slice(1).map((finding) => h("li", {}, finding)))));
}

// What checking the other ready drafts again after a confirmation found, as the server answered (recheck_ready).
function othersChecked(rechecked) {
  if (!rechecked || !rechecked.checked) return "";
  const dropped = (rechecked.dropped || []).length;
  const checked = rechecked.checked === 1 ? "Your other ready draft was checked again with it too" : `Your other ${rechecked.checked} ready drafts were checked again with it too`;
  const rest = rechecked.left ? ` ${rechecked.left} more ${rechecked.left === 1 ? "follows" : "follow"}.` : "";
  if (!dropped) return `${checked}, and ${rechecked.checked === 1 ? "it still passes" : "they all still pass"}.${rest}`;
  return `${checked}: ${dropped === rechecked.checked ? (dropped === 1 ? "it" : "they") : dropped} no longer ${dropped === 1 ? "passes" : "pass"}, so ${dropped === 1 ? "it's" : "they're"} under Failed the fact check now.${rest}`;
}

// A box focus goes to when a check ends: a group named by its first line, so a screen reader says what it is. The result
// itself is said in #said, never by a live region here (#597). Words given first run on from the heading, as one line.
let verdictIds = 0;
// The word "assay" in a verdict is a way to what it means, and says it in one line on hover and focus (#572).
function assayLinked(text) {
  const means = ((state && state.means) || {}).assay;  // Profile can be drawn before the state is in.
  const at = means ? text.search(/\bassay\b/) : -1;
  if (at < 0) return text;
  return [text.slice(0, at), h("a", { class: "term", href: "#help/words/drafts-and-the-assay", "data-means": means, "aria-description": means }, "assay"), text.slice(at + 5)];
}

function verdictBox(kind, heading, ...rest) {
  const id = `verdict-${++verdictIds}`;
  const runsOn = typeof rest[0] === "string" ? rest.shift() : "";
  // Its first line is a heading too, so moving by headings finds the verdict (#591).
  return h("div", { class: `callout ${kind}`, role: "group", "aria-labelledby": id, tabindex: "-1" },
    ((head) => (runsOn ? h("p", {}, head, runsOn) : head))(h("strong", { id, role: "heading", "aria-level": "3" }, assayLinked(heading))), ...rest);
}

// The lines you confirmed in this panel since it last checked the draft, by job, so a redraw still says what happened,
// and what checking the other ready drafts again found.
const confirmedLines = new Map();
const confirmedOthers = new Map();

// A line of a blocked draft that the title, role and win checks stop, which you can confirm as honest (#417). It goes into
// facts.md under "Confirmed lines", where only that exact line passes those checks: its numbers, terms and
// citations are checked as before. The server decides which lines can be, and says why when one can't: a bare title,
// or a line naming anything under Do not use or Unsupported, is listed without a button, and those past the first ten
// are counted in one note.
// Confirming asks for a code, as approving a term does, so nothing but you at this computer can add one.
let confirmLineIds = 0;

// "a Controls Engineer", "an Engineering Lead".
const withArticle = (title) => `${/^[aeiou]/i.test(title) ? "an" : "a"} ${title}`;

// What a line blocked for a title calls you, and the titles your record holds, said before the question of whether to
// confirm it (#580). "" for a line that gives no title.
function titleQuestion(titles, record) {
  if (!titles.length) return "";
  const held = record.length ? `Your record's ${record.length === 1 ? "title is" : "titles are"} ${listed(record)}.`
    : "Your record holds no job titles.";
  return `This line calls you ${listed(titles.map(withArticle))}. ${held} Confirm only if you held ${titles.length === 1 ? "this title" : "these titles"}.\n\n`;
}

// The same for a line that claims a win: what the record calls it, in its own words.
const winQuestion = (wins) => (wins.length
  ? `${wins.map((win) => `Your record says ${win.called}: “${win.fact}”.`).join(" ")} Confirm only if this line is true.\n\n` : "");

// The way past a title or win block that isn't confirming it: a note on saying it as the work, or as the record has it,
// and Edit the draft before This line is honest, so it's offered first (#580).
function asWorkBlock(job, entry) {
  const note = [
    entry.titles.length ? h("p", { class: "confirm-as-work" }, `This line calls you ${withArticle(entry.titles[0])}, a title your record doesn't hold. `
      + "If you didn't hold it, say it as the work you did, not as the title.") : null,
    ...entry.wins.map((win) => h("p", { class: "confirm-as-work" },
      `This line reads as claiming a win, and your record says ${win.called}: “${win.fact}”. If that's right, say so in the line instead.`))].filter(Boolean);
  const edit = job.can_edit && !inDemo() ? h("button", { class: "btn", type: "button",
    title: "Change the line yourself. Saving checks it again, and keeps the file from before.",
    onclick: () => openEditor(job, true) }, "Edit the draft") : null;
  return { note, edit };
}

// A generic resume's lines are asked about here too (#839): `job` is then its folder in place of a number, with `generic`
// true, and `confirmed` is what its page does once a line is in.
function confirmLinesBlock(job) {
  // Passed, or moved on: the passed verdict says what the confirmation did while this page is open, and the note has
  // done its job.
  if (job.status !== "needs_fix") {
    if (!passedBlock(job)) confirmedLines.delete(job.id);
    return null;
  }
  const done = confirmedLines.get(job.id) || [];
  // Confirming checks the draft again by itself (#525), so this says what that found and has no Check again of its
  // own: the blocked verdict above has the one button.
  const doneBlock = done.length ? verdictBox("confirm-done", done.length === 1 ? "Line confirmed" : `${done.length} lines confirmed`,
    h("ul", {}, done.map((line) => h("li", {}, `“${line}”`))),
    h("p", {}, "It's in facts.md under “Confirmed lines”, where you can read it or take it off under Advanced in Profile › Achievements. "
      + (job.refresh && job.refresh.state === "running" ? "The resume being refreshed is checked with it when the refresh is done."
        : job.generic ? "The resume was checked again with it, and is still blocked."
        : "The draft was checked again with it, and is still blocked for what's listed above.")),
    othersChecked(confirmedOthers.get(job.id)) ? h("p", {}, othersChecked(confirmedOthers.get(job.id))) : null) : null;
  // A line you confirmed leaves the list, in every document that has it: the fact bank now holds it.
  const entries = Object.entries(job.confirmable || {}).flatMap(([kind, lines]) => lines.map((entry) => ({ kind, ...entry })))
    .filter((entry) => !done.includes(entry.stored));
  if (!entries.length) return doneBlock;
  const offered = entries.filter((entry) => !entry.refused);
  const codeNote = job.confirm_needs_code === false
    ? "While a new workspace is being set up, it asks for no code; once your profile is set, it asks for one from this computer, since it lets drafts say more."
    : "It asks for a code from this computer, since it lets drafts say more.";
  // Where focus goes once the list is drawn again: the note saying what was confirmed, or the line's own button.
  const redraw = (focus) => {
    const fresh = confirmLinesBlock(job) || h("div");
    block.replaceWith(fresh);
    const target = typeof focus === "function" ? focus(fresh) : null;
    if (target) target.focus();
  };
  const item = (entry) => {
    const id = `confirm-line-${++confirmLineIds}`;
    const where = `${DRAFT_FILES[entry.kind]}, line ${entry.line}${entry.where && entry.where.includes(", ") ? `, under ${entry.where.split(", ").slice(1).join(", ")}` : ""}`;
    const li = h("li", { class: "stack" });
    const quote = h("blockquote", { class: "confirm-line-text", id }, entry.stored);
    // What it's blocked for, said once: the verdict above points here for a line it offers, so the finding is folded
    // under the line and its button rather than above them (#532).
    const findings = entry.errors.length ? h("details", { class: "confirm-why" },
      h("summary", {}, "What it's blocked for"),
      h("ul", {}, entry.errors.map((said) => h("li", {}, said)))) : null;
    // What confirming leaves, such as a number with no fact or a term with no source, which goes on blocking the line.
    const still = entry.still && entry.still.length ? [
      h("p", { class: "muted" }, entry.refused ? "Also blocked for:" : "Still blocked for, since confirming doesn't cover it:"),
      h("ul", { class: "confirm-still" }, entry.still.map((said) => h("li", {}, said)))] : [];
    if (entry.refused) {
      li.append(h("span", { class: "muted" }, where), quote,
        h("p", { class: "confirm-refused" }, h("strong", {}, "Can't be confirmed. "), entry.refused), ...still, findings);
      return li;
    }
    const error = h("p", { class: "error", role: "alert" });
    const button = h("button", { class: "btn", type: "button", disabled: inDemo(), title: demoTitle(),
      "aria-label": `This line is honest: ${where}`, "aria-describedby": id, "data-line": `${entry.kind}:${entry.line}`, onclick: async () => {
      error.textContent = "";
      // Where it sits is part of what's confirmed: the same words under another role are another claim (#433).
      const sits = entry.where ? ` It holds only there, ${entry.where}: moved anywhere else, it's checked as before.` : "";
      // A line that gives a title the record doesn't hold says which, and the record's, where the question is read
      // aloud, not only in the box above it (#580). Confirming stays your choice.
      const titled = titleQuestion(entry.titles, job.record_titles || []) + winQuestion(entry.wins);
      const question = `${titled}Confirm this line of ${DRAFT_FILES[entry.kind]} as honest, exactly as written?\n\n“${entry.stored}”\n\nIt goes into facts.md under “Confirmed lines”. ${job.generic ? "Generic resumes" : "Drafts"} may then use this line as it is past the title, role and win checks.${sits} Its numbers, terms and citations are still checked, and nothing else gains anything from it.`;
      if (!window.confirm(question)) {
        button.focus();
        return;
      }
      // Where it sits too, since the same words under two roles are two lines to confirm (#433).
      const body = { ...(job.generic ? { generic: job.id } : { job: job.id }), kind: entry.kind, line: entry.text, where: entry.where, based_on: { facts: job.facts_version } };
      // The server checks the draft again once the line is in (#525), which rebuilds its documents when it passes, so
      // the button says so while it waits. Then the panel is drawn from the new verdict.
      const said = button.textContent;
      const confirmed = async (data) => {
        confirmedLines.set(job.id, [...(confirmedLines.get(job.id) || []), data.stored]);
        confirmedOthers.set(job.id, data.rechecked || null);
        job.facts_version = data.facts_version;
        if (job.generic) {
          await job.confirmed(data);
          return;
        }
        await refresh();
        if ((await openJob(job.id)) === false) redraw((fresh) => fresh.querySelector(".confirm-done"));
        const note = document.querySelector("#drawer .confirm-done, #drawer .callout.passed");
        if (note) note.focus();
        // Said as Save and check says its own: this is the click that can turn a block into a pass (#597).
        const found = data.check ? await checkFound(job.id, "needs_fix") : "The resume being refreshed is checked with it when the refresh is done.";
        announce(["Confirmed.", found, othersChecked(data.rechecked)].filter(Boolean).join(" "));
      };
      const send = async (extra) => {
        button.textContent = "Confirming and checking again…";
        try {
          return await api("/api/facts/confirm-line", { ...body, ...extra });
        } finally {
          button.textContent = said;
        }
      };
      try {
        await confirmed(await send({}));
      } catch (err) {
        if (err.status !== 428) {
          error.textContent = err.message;
          return;
        }
        button.disabled = true;
        const prompt = codePrompt(err.data,
          async (requestId, code) => confirmed(await send({ request_id: requestId, code })),
          () => { prompt.remove(); button.disabled = false; button.focus(); });
        li.append(prompt);
      }
    } }, "This line is honest");
    // The other honest way first, for a line that gives a title or claims a win: say what's true, in the editor (#580).
    const asWork = !job.generic && (entry.titles.length || entry.wins.length) ? asWorkBlock(job, entry) : null;
    li.append(h("span", { class: "muted" }, where), quote, ...(asWork ? asWork.note : []),
      h("div", { class: "row" }, asWork ? asWork.edit : null, button), error, ...still, findings);
    return li;
  };
  // The lines past the first ten offered are said once for each document, right after its own (#472, #484).
  const laterNote = (kind) => {
    const later = entries.filter((entry) => entry.later && entry.kind === kind);
    const lines = later.map((entry) => entry.line);
    if (!lines.length) return null;
    const one = lines.length === 1;
    const shown = lines.slice(0, 12).join(", ");
    return h("li", { class: "stack confirm-later" },
      h("strong", {}, `${one ? "1 more line is" : `${lines.length} more lines are`} blocked for ${blockedFor(later)}`),
      h("span", { class: "muted" }, `${DRAFT_FILES[kind]}, line${one ? "" : "s"} ${shown}${lines.length > 12 ? ` and ${lines.length - 12} more` : ""}`),
      h("p", {}, `They're offered once you've dealt with the lines above: confirm the ones that are true${job.generic ? "" : ", then Check again"}. This many usually means the draft needs rewriting more than confirming line by line.`));
  };
  const listed = Object.keys(DRAFT_FILES).flatMap((kind) => [
    ...entries.filter((entry) => !entry.later && entry.kind === kind).map(item), laterNote(kind)]);
  const heading = offered.length === 0 ? `Blocked for ${blockedFor(entries)}`
    : offered.length === 1 ? "Is this line true as written?" : "Are these lines true as written?";
  // The lines and their buttons first, then one sentence and three short points, and the rest under More (#532), so the
  // line in question is in view at 150% zoom.
  const block = h("div", { class: "stack" }, doneBlock, verdictBox("confirm-lines", heading,
    h("ul", { class: "confirm-list" }, listed),
    offered.length ? [
      h("p", { class: "confirm-lead" }, "These checks are strict on purpose, so now and then they block a true line. Confirming one:"),
      h("ul", { class: "confirm-points" },
        h("li", {}, "lets that exact line, where it sits, pass the title, role and win checks;"),
        h("li", {}, "still checks its numbers, terms and citations, and nothing under Do not use or Unsupported can be confirmed;"),
        h("li", {}, "puts it in facts.md under “Confirmed lines”: take it off there, or under Advanced in Profile › Achievements.")),
      h("details", { class: "confirm-more" }, h("summary", {}, "More"),
        h("p", {}, "Only the line as it stands, where it stands, is confirmed: any other line, this one once changed, or this one moved under another role or section, is checked as before, "
          + "and nothing else gains anything from it. "
          + (job.generic ? "This resume is checked again straight after. It clears nothing in a job's draft. "
            : "The draft is checked again by itself straight after, and your other ready drafts with it. ") + codeNote))] : null));
  return block;
}

const refreshing = (job) => Boolean(job.refresh && job.refresh.state === "running");
const prepping = (job) => Boolean(job.prep && job.prep.state === "running");
const researching = (job) => Boolean(job.culture && job.culture.state === "running");
const noting = (job) => Boolean(job.note_run && job.note_run.state === "running");
const working = (job) => refreshing(job) || prepping(job) || researching(job) || answering(job) || noting(job);
const fileHref = (file) => `/files/${file.split("/").map(encodeURIComponent).join("/")}`;

// The three rewrites Claude can do on a draft you haven't sent, and what each says. Each takes the optional line typed
// beside the buttons, which goes into the prompt as your instruction, apart from the posting.
const REWRITES = {
  resume: { action: "refresh_resume", spend: "refresh", label: "Refresh resume", running: "Refreshing resume…", noun: "resume",
    question: "Have Claude rewrite this resume from the posting and your fact bank?",
    kept: "The new resume replaces this one only if it passes the assay, and this one is kept as resume.previous.md." },
  letter: { action: "refresh_letter", spend: "refresh_letter", label: "Refresh cover letter", running: "Refreshing letter…", noun: "cover letter",
    question: "Have Claude rewrite this cover letter from the posting and your fact bank?",
    kept: "The new letter replaces this one only if it passes the assay, and this one is kept as cover-letter.previous.md." },
  again: { action: "draft_again", spend: "redraft", label: "Draft again", running: "Drafting again…", noun: "draft",
    question: "Have Claude write this draft again from the start: the resume, the letter and the notes, from your master files, as the daily run first did?",
    kept: "The new draft replaces this one only if it passes the assay, and this one is kept as resume.previous.md, cover-letter.previous.md and notes.previous.md." },
};
const rewriteOf = (job) => REWRITES[(job.refresh && job.refresh.which) || "resume"] || REWRITES.resume;

// Why a rewrite waits: a run that's going may be writing this blocked draft now, so the two would write over each other
// (#261). The server refuses it too (refresh.waits); this says so before asking to spend your Claude plan.
function rewriteWaits(job) {
  if (job.rewrite_waits) return job.rewrite_waits;
  const tasks = state.tasks || {};
  const run = job.status !== "needs_fix" ? null : tasks.claude && tasks.claude.state === "running" ? "daily run"
    : tasks.tailor && tasks.tailor.state === "running" ? "tailoring batch" : null;
  return run ? `The ${run} may be rewriting this draft now. Rewrite it once that run is done.` : "";
}

const rewriteRefused = (kind, why, id) => panelRefused(`Couldn't start ${kind.label}`, why, id);

// A rewrite starts again from the posting and the fact bank, so the edits you made by hand won't be in it (#569). For
// the question of any rewrite, here and on Being tailored.
const editsLost = (job) => (job.hand_edited
  ? "\n\nYou edited this draft by hand since Claude wrote it. The rewrite starts again from scratch, so your edits won't be kept." : "");

async function startRefresh(job, which, askEl) {
  const kind = REWRITES[which];
  const waits = rewriteWaits(job);
  if (waits) return rewriteRefused(kind, waits, job.id);
  const ask = askEl ? askEl.value.trim() : "";
  const said = ask ? `\n\nYour line for it: “${ask}”` : "";
  // A new letter can't clear a resume's findings, so on a draft blocked for its resume the question says that first and
  // what does, and that the letter is judged on the letter alone (#573).
  const resumeFirst = which === "letter" && job.resume_blocks;
  const lead = resumeFirst ? "The resume is blocked, so this draft can't pass until the resume is fixed: Refresh resume or "
    + "Edit the draft does that. A new cover letter won't.\n\nHave Claude rewrite the cover letter anyway?" : kind.question;
  const kept = resumeFirst ? "The new letter is kept only if it passes the assay, with this one as cover-letter.previous.md, and a failed try "
    + "doesn't count against the daily run's tries." : kind.kept;
  const question = `${lead}${spendLead(kind.spend)}${said}${editsLost(job)}\n\n${kept}${spendSaid(kind.spend)}${sendsSaid(kind.spend)}`;
  if (!window.confirm(question)) return;
  try {
    // As soon as the panel shows it, not once the page's own list has been read too.
    await act(job.id, { action: kind.action, ask }, ["rewriteAsk"],
      { shown: () => { if (focusLost() || ($("drawer").contains(document.activeElement) && !typingIn($("drawer")))) goToFix(job, "#drawer .refresh-going"); } });
  } catch (err) {
    rewriteRefused(kind, err.message, job.id);
  }
}

// The rewrite buttons, with the line of your own that goes with whichever you click.
function refreshButtons(job) {
  if (!job.can_refresh) return [];
  const askEl = h("input", { type: "text", class: "rewrite-ask", maxlength: "300", disabled: refreshing(job) || inDemo(),
    placeholder: "What to change (optional), e.g. lead with the test rig", "aria-label": "What to change in the rewrite (optional)" });
  keepDraft(job.id, "rewriteAsk", askEl, "");
  const button = (which) => h("button", { class: "btn", type: "button", disabled: refreshing(job) || inDemo(), title: demoTitle(),
    onclick: () => startRefresh(job, which, askEl) }, refreshing(job) && rewriteOf(job) === REWRITES[which] ? REWRITES[which].running : REWRITES[which].label);
  return [askEl, job.letter_blocks ? null : button("resume"), job.can_refresh_letter ? button("letter") : null, button("again")];
}

// What a run said, a paragraph a line.
const detailLines = (detail) => (detail || "").split("\n").filter(Boolean).map((line) => h("p", {}, line));

function refreshBlock(job) {
  const result = job.refresh;
  // Sent, there's nothing left to read through before you send it.
  if (!result || (job.frozen && result.state === "done")) return null;
  const kind = rewriteOf(job);
  if (result.state === "running") {
    return h("div", { class: "callout refresh-going", tabindex: "-1" }, h("strong", {}, `Claude is rewriting this ${kind.noun}`),
      h("p", {}, "This usually takes a few minutes, and you can close this panel meanwhile. The current version stays until the new one passes the assay."
        + `${result.ends ? ` ${result.ends}` : ""}`));
  }
  if (result.state === "failed") {
    return h("div", { class: "callout bad refresh-failed", tabindex: "-1" }, h("strong", {}, `Last ${kind.label} failed, ${ago(result.at)}`), detailLines(result.detail));
  }
  const kept = kind === REWRITES.letter ? "cover-letter.previous.md" : kind === REWRITES.again ? "resume.previous.md, cover-letter.previous.md and notes.previous.md" : "resume.previous.md";
  // Under a verdict that says it passed, one line does (#710). What the run said of it is in the timeline.
  if (passedBlock(job)) {
    return h("div", { class: "callout info rewritten" }, result.unchanged ? `${result.detail.replace(/\.$/, "")}, ${ago(result.at)}.`
      : [h("strong", {}, `${capitalized(kind.noun)} rewritten ${ago(result.at)}.`), ` The one before is in ${kept}.`]);
  }
  return h("div", { class: "callout" }, h("strong", {}, `${kind.label} done ${ago(result.at)}`), h("p", {}, result.detail),
    h("p", { class: "muted" }, `Read it through before you send it. The version before this one is in ${kept} in its folder.`));
}

// #183: the application's own questions, each answer drafted by Claude and shown only once it passes the assay.
const answering = (job) => Boolean(job.answers_run && job.answers_run.state === "running");

function answersBlock(job) {
  const data = job.answers;
  if (!data) return null;
  const items = data.questions || [];
  if (!items.length && !job.can_answer) return null;
  const copy = (text) => h("button", { class: "btn small", type: "button", title: "Copy this answer",
    onclick: (event) => { navigator.clipboard.writeText(text).then(() => { event.target.textContent = "Copied"; }, () => {}); } }, "Copy");
  const list = items.map((item) => h("div", { class: "stack answer-item" },
    h("b", {}, item.question, item.limit ? h("span", { class: "muted" }, ` (${item.limit})`) : null),
    item.ok ? [h("p", { class: "answer-text" }, item.answer), h("div", { class: "row" }, copy(item.answer)),
      item.warnings.length ? h("ul", { class: "muted" }, item.warnings.map((w) => h("li", {}, w))) : null]
      : item.errors.length ? h("div", { class: "callout bad" }, h("strong", {}, "No answer passed the assay"), h("ul", {}, item.errors.map((e) => h("li", {}, e))))
        : item.left ? h("div", { class: "callout info" }, h("strong", {}, "Left for you to write"), h("p", {}, item.left))
          : h("p", { class: "muted" }, "Not drafted yet.")));
  const run = job.answers_run;
  const status = answering(job) ? h("div", { class: "callout" }, h("strong", {}, "Claude is drafting the answers"),
    h("p", {}, "Each is shown only once it passes the assay. You can close this panel meanwhile."))
    : run && run.state === "failed" ? h("div", { class: "callout bad" }, h("strong", {}, `Drafting answers failed, ${ago(run.at)}`), h("p", {}, run.detail)) : null;
  let form = null;
  if (job.can_answer || (items.length === 0 && inDemo())) {
    const box = h("textarea", { rows: "4", "aria-label": "The application's questions, one to a line", disabled: inDemo() || answering(job),
      placeholder: "Paste each question on a line of its own, with its limit in brackets if it has one:\nWhy do you want to work here? (150 words)" });
    keepDraft(job.id, "questions", box, items.map((item) => item.pasted).join("\n"));
    const go = async () => {
      if (!window.confirm(`Have Claude draft an answer to each question from your fact bank, resume and notes?${spendLead("answers")}\n\nEach answer is shown only if it passes the assay.${spendSaid("answers")}${sendsSaid("answers")}`)) return;
      try {
        await act(job.id, { action: "answers", questions: box.value }, ["questions"]);
      } catch (err) {
        panelRefused("Couldn't draft the answers", err.message, job.id);
      }
    };
    form = h("div", { class: "stack" }, box, h("div", { class: "row" },
      h("button", { class: "btn", type: "button", disabled: inDemo() || answering(job), title: demoTitle(), onclick: go },
        answering(job) ? "Drafting answers…" : items.some((item) => item.ok) ? "Save and draft the rest" : "Draft answers"),
      data.file ? h("a", { class: "btn small", href: fileHref(data.file), target: "_blank", rel: "noopener" }, "answers.md") : null));
  }
  // Most applications ask none, so with none pasted it's a fold.
  if (!items.length && !status) {
    return panelFold(job, "questions", "Application questions", Boolean((drafts.get(job.id) || {}).questions), form);
  }
  return h("div", {}, h("h3", {}, "Application questions"),
    job.frozen && items.length ? h("p", { class: "muted" }, "Sent with the application, so these are the record of what you answered.") : null,
    status,
    // A run that failed says it in the box above.
    data.kept && !(run && run.state === "failed" && run.detail.includes(data.kept)) ? h("p", {}, data.kept) : null, list, form);
}

// The draft's own text, so it can be read against the posting without opening the PDF, and edited while it's a draft.
// Which panels are open for editing. It outlives a redraw of the panel, and the boxes' text is kept as drafts are.
// The documents' digests when the editor opened, so a save can't land on a draft a refresh rewrote meanwhile.
const editingDrafts = new Map();
let draftCheckTimer = null;
const DRAFT_FILES = { resume: "resume.md", letter: "cover-letter.md" };

function draftBlock(job) {
  const text = job.draft_text || {};
  if (!text.resume && !text.letter) return null;
  if (editingDrafts.has(job.id) && job.can_edit) return draftEditor(job);
  // The resume is open, to read, or the letter where it's the one that's blocked, or all there is.
  const first = text.resume && !(job.status === "needs_fix" && job.blocked_fix === "letter") ? "resume" : "letter";
  // One that passed or was sent is drawn as it reads (#711). One with something to fix keeps its lines as they are, since
  // what's found names them by number, as the boxes under Edit have them. Only that one scrolls in a box of its own (#731),
  // so the keyboard needs a stop on it.
  const reads = job.frozen || (job.status === "ready" && !(job.changed_since_check || []).length);
  const body = (kind, label) => (reads
    ? h("div", { class: "prose markdown draft-drawn", role: "region", "aria-label": label }, resumeDrawn(text[kind], { below: 3 }))
    : h("pre", { class: "draft-pre", tabindex: "0", role: "region", "aria-label": `${label}, as text` }, text[kind]));
  const doc = (kind, label) => (text[kind] ? keptFold(job.id, kind, { class: "draft-text", open: kind === first }, label, body(kind, label)) : null);
  const edit = job.can_edit ? h("button", { class: "btn small", type: "button",
    title: "Change the resume or letter here. Saving rebuilds the documents and checks them again.",
    onclick: () => openEditor(job) }, "Edit") : null;
  // Under What you sent, the text is of those copies and needs no heading. With none kept, it's the folder's.
  const head = job.frozen && (job.sent_files || []).length ? null : h("div", { class: "draft-head" }, h("h3", {}, "The draft"), edit);
  return h("div", {}, head, doc("resume", "Resume"), doc("letter", "Cover letter"));
}

// Selects a line of a text box and scrolls it into view, for a finding's "Line n".
function goToLine(box, number) {
  const lines = box.value.split("\n");
  const start = lines.slice(0, number - 1).reduce((sum, line) => sum + line.length + 1, 0);
  // Where the line sits once wrapped: the box's own text up to it, measured in a copy of the box with no height.
  const probe = box.cloneNode();
  probe.style.cssText = `position:absolute;visibility:hidden;height:0;width:${box.clientWidth}px`;
  probe.value = box.value.slice(0, start);
  box.parentNode.append(probe);
  const top = probe.scrollHeight;
  probe.remove();
  box.focus();
  box.setSelectionRange(start, start + (lines[number - 1] || "").length);
  box.scrollTop = Math.max(0, top - box.clientHeight / 3);
  box.scrollIntoView({ block: "nearest" });
}

// Open the draft's editor and put it in view with focus in its first box, so pressing Edit, by mouse or keyboard, shows
// where to type (round 3's QA, bug 3). From another tab, Documents is opened first.
async function openEditor(job, fromElsewhere = false) {
  editingDrafts.set(job.id, job.draft_hash || {});
  // Opened anew, its verdict is said again, though it's the one said when it was last open.
  saidBefore.delete(`draft-${job.id}`);
  if (fromElsewhere) pickDrawerTab("documents", false);
  await redrawInPlace(job.id);
  const box = $("drawer").querySelector("textarea.draft-edit");
  if (!box) return;
  box.scrollIntoView({ block: "start" });
  box.focus({ preventScroll: true });
}

// The panel drawn again where it stands, for a change of view inside it such as opening the editor.
const redrawInPlace = (id) => openJob(id);

// The live check's verdict on the whole draft in one line, as a screen reader is told it (#578): the draft's verdict
// first, then what blocks it, document by document, then the documents with nothing to fix, as in "Blocked: the resume
// has 1 problem. Line 6: Resume has numbers not in the fact bank: 5. The cover letter has no problems." A draft that's
// blocked is never said to pass, in any part of the line, so nothing in it sounds like the last word (r4 adversarial 4).
const DRAFT_NAMES = { resume: "Resume", letter: "Cover letter" };
// A finding as a sentence: its own full stop kept, one added where it has none.
const sentence = (text) => (/[.!?…]['"’”]*$/.test(text) ? text : `${text}.`);
const SAID_PROBLEMS = 3;
const theDraft = (kind) => `the ${DRAFT_NAMES[kind].toLowerCase()}`;
const capital = (text) => text.charAt(0).toUpperCase() + text.slice(1);

function draftCheckSaid(found) {
  const kinds = Object.keys(DRAFT_FILES).filter((kind) => found[kind]);
  const blocked = kinds.filter((kind) => found[kind].errors.length);
  const clean = kinds.filter((kind) => !found[kind].errors.length);
  const warned = (kind) => ((found[kind].warnings || []).length
    ? ` ${capital(theDraft(kind))} has ${plural(found[kind].warnings.length, "thing")} worth a look.` : "");
  if (!blocked.length) return `Passes: ${clean.map(theDraft).join(" and ")}.${clean.map(warned).join("")}`;
  const head = `Blocked: ${blocked.map((kind) => `${theDraft(kind)} has ${plural(found[kind].errors.length, "problem")}`).join(" and ")}.`;
  const reasons = blocked.map((kind) => {
    const result = found[kind];
    // Each finding once, at its line where the check placed it, then those it couldn't.
    const placed = new Set(result.lines.flatMap((mark) => mark.errors));
    const said = [...result.lines.map((mark) => sentence(`Line ${mark.line}: ${mark.errors.join("; ")}`)),
      ...result.errors.filter((error) => !placed.has(error)).map(sentence)];
    const lead = blocked.length > 1 ? `${DRAFT_NAMES[kind]}: ` : "";
    const more = said.length > SAID_PROBLEMS ? ` And ${said.length - SAID_PROBLEMS} more, listed under the box.` : "";
    return `${lead}${said.slice(0, SAID_PROBLEMS).join(" ")}${more}${warned(kind)}`;
  });
  const rest = clean.map((kind) => `${capital(theDraft(kind))} has no problems.${warned(kind)}`);
  return [head, ...reasons, ...rest].join(" ");
}

function draftEditor(job) {
  const text = job.draft_text;
  const boxes = {};
  const verdicts = {};
  const parts = Object.keys(DRAFT_FILES).filter((kind) => typeof text[kind] === "string").map((kind) => {
    const box = h("textarea", { rows: "18", class: "draft-edit", spellcheck: "true", "aria-label": `Edit ${DRAFT_FILES[kind]}` });
    keepDraft(job.id, `${kind}Edit`, box, text[kind]);
    box.addEventListener("input", () => { clearTimeout(draftCheckTimer); draftCheckTimer = setTimeout(check, 600); });
    boxes[kind] = box;
    // Not a live region of its own: the verdict of the whole draft is said once, below, by announceChange (#578).
    verdicts[kind] = h("div", { class: "stack" }, h("p", { class: "muted" }, "Checking…"));
    return h("div", { class: "stack" }, h("b", {}, DRAFT_FILES[kind]), box, verdicts[kind]);
  });
  const edits = () => Object.fromEntries(Object.entries(boxes).map(([kind, box]) => [kind, box.value]));
  function show(kind, found) {
    const lines = found.lines.map((mark) => h("li", {},
      h("button", { class: "btn small", type: "button", onclick: () => goToLine(boxes[kind], mark.line) }, `Line ${mark.line}`), " ",
      h("span", { class: "muted" }, ((line) => (line.length > 90 ? `${line.slice(0, 90).replace(/\s+\S*$/, "")}…` : line))(boxes[kind].value.split("\n")[mark.line - 1] || "")),
      h("ul", {}, mark.errors.map((error) => h("li", {}, error)))));
    const marked = new Set(found.lines.flatMap((mark) => mark.errors));
    const whole = found.errors.filter((error) => !marked.has(error));
    fill(verdicts[kind],
      found.errors.length ? h("div", { class: "callout bad" }, h("strong", {}, "The assay would block this"),
        lines.length ? h("ul", { class: "draft-lines" }, lines) : null,
        whole.length ? h("ul", {}, whole.map((error) => h("li", {}, error))) : null)
        : h("p", { class: "profile-ok" }, "Passes the fact check as it stands. Saving builds it and checks the page count too."),
      found.warnings.length ? h("div", { class: "callout" }, h("strong", {}, "Worth a look"), h("ul", {}, found.warnings.map((w) => h("li", {}, w)))) : null);
  }
  // A check that answers once this editor has left the page, saved, cancelled or drawn again, says nothing: what's said
  // then is the save's verdict, or the new editor's own check.
  const here = () => Object.values(boxes).some((box) => box.isConnected);
  async function check() {
    try {
      const found = await api(`/api/job/${job.id}/draft-check`, edits());
      if (!here()) return;
      Object.entries(found).forEach(([kind, result]) => { if (verdicts[kind]) show(kind, result); });
      announceChange(`draft-${job.id}`, draftCheckSaid(found));
    } catch (err) {
      if (!here()) return;
      Object.values(verdicts).forEach((el) => fill(el, h("div", { class: "callout bad" }, h("strong", {}, "Couldn't check the edit"), h("p", {}, err.message))));
      announceChange(`draft-${job.id}`, `Couldn't check the edit: ${err.message}`);
    }
  }
  const saves = Object.keys(boxes).map((kind) => `${kind}Edit`);
  const save = async () => {
    clearTimeout(draftCheckTimer);
    const base = editingDrafts.get(job.id) || {};
    // It stays open on what you've typed since, which goes over what this save left and nothing written after it.
    const landed = (answer) => { if (drafted(job.id, ...saves)) editingDrafts.set(job.id, answer.draft_hash || base); else editingDrafts.delete(job.id); };
    try {
      if (!(await act(job.id, { action: "edit_draft", base, ...edits() }, saves, { landed }))) return;
    } catch (err) {
      panelRefused("Couldn't save the draft", err.message, job.id);
      return;
    }
    // The verdict is the point of saving, so focus goes to it and it's said in a line, as confirming a line does (#577).
    const verdict = openJobId === job.id && $("drawer").querySelector(".verdict");
    if (verdict && !typingIn($("drawer"))) {
      verdict.scrollIntoView({ block: "nearest" });
      verdict.focus();
    }
    announce(`Saved. ${await checkFound(job.id, job.status)}`);
  };
  const cancel = () => { clearTimeout(draftCheckTimer); editingDrafts.delete(job.id); forgetDraft(job.id, saves); redrawInPlace(job.id); };
  check();
  return h("div", { class: "stack" }, h("h3", {}, "Edit the draft"),
    h("p", { class: "muted" }, "In the form docs/documents.md describes. The fact check runs as you type. Saving keeps your edit whatever the verdict, rebuilds the documents and checks them again; the file from before is kept as resume.previous.md or cover-letter.previous.md."),
    parts,
    h("div", { class: "row" }, h("button", { class: "btn primary", type: "button", onclick: save }, "Save and check"),
      h("button", { class: "btn", type: "button", onclick: cancel }, "Cancel")));
}

async function startPrep(job) {
  const kept = job.prep_file ? "The new brief replaces this one only if it passes the assay." : "The brief is kept only if it passes the assay.";
  const question = `Have Claude write an interview prep brief from the posting, your resume and your fact bank?${spendLead("prep")}\n\n${kept}${spendSaid("prep")}${sendsSaid("prep")}`;
  if (!window.confirm(question)) return;
  try {
    // The brief it writes opens unfolded, where the run's note now is, rather than folded below the draft (round 3's
    // QA, bug 8).
    briefsOpen.add(job.id);
    await act(job.id, { action: "interview_prep" });
    if (openJobId !== job.id) return;
    const block = $("drawer").querySelector("#prep-brief");
    if (block) block.scrollIntoView({ block: "start" });
    // Said, with focus on the note that it's being written, and said again when it's done (#577).
    const going = $("drawer").querySelector("#prep-brief .prep-going");
    if (going) going.focus();
    announce("Claude is writing the interview prep brief. It takes a few minutes, and this says when it's done.");
  } catch (err) {
    panelRefused("Couldn't write the interview prep", err.message, job.id);
  }
}

// Shown on any job you've heard back from. One it can't be written for, such as one with no folder, is greyed with why.
function prepButton(job) {
  if (!job.can_prep) return null;
  return h("button", { class: "btn prep-start", type: "button", disabled: prepping(job) || inDemo() || Boolean(job.prep_blocked),
    title: job.prep_blocked || demoTitle(), onclick: () => startPrep(job) },
    prepping(job) ? "Writing interview prep…" : job.prep_file ? "Redo interview prep" : "Interview prep");
}

// A day and time as people say it here, with the year only when it isn't this one: "Dec 19, 10:02 AM".
function dayAndTime(iso) {
  const when = toDate(iso);
  const year = when.getFullYear() === new Date().getFullYear() ? undefined : "numeric";
  return when.toLocaleString(undefined, { month: "short", day: "numeric", year, hour: "numeric", minute: "2-digit" });
}

// The briefs opened on Documents in this page, by job, so the panel drawn again keeps one open where you left it.
const briefsOpen = new Set();

// Interview prep on Documents (#544): a run going or failed, then the brief itself, folded under a line that says when
// it was written, with the assay's notes on it, as the draft's text is under The draft. The interview's item on To do
// opens it here.
function prepBlock(job) {
  const result = job.prep;
  const detail = detailLines(result && result.detail);
  const run = !result ? null : result.state === "running"
    ? h("div", { class: "callout prep-going", tabindex: "-1" }, h("strong", {}, "Claude is writing your interview prep"),
      h("p", {}, `This usually takes a few minutes, and you can close this panel meanwhile. A brief is kept only if it passes the assay.${job.prep_md ? " The one below stays unless the new one passes." : ""}`))
    : result.state === "failed" ? h("div", { class: "callout bad" }, h("strong", {}, `Last interview prep failed, ${ago(result.at)}`), detail)
      : null;
  if (!job.prep_md) return run && h("div", { id: "prep-brief" }, run);
  const text = h("details", { class: "draft-text prep-brief-text" },
    h("summary", {}, job.prep_written ? `Interview prep brief, written ${dayAndTime(job.prep_written)}` : "Interview prep brief"),
    h("div", { class: "prose markdown" }, markdown(job.prep_md)));
  text.open = briefsOpen.has(job.id);
  text.addEventListener("toggle", () => (text.open ? briefsOpen.add(job.id) : briefsOpen.delete(job.id)));
  // What the run that wrote it said, such as what the assay asks you to look at, read before the brief. Not after a
  // failed redo: that's said above, and the brief below is the earlier one.
  const notes = result && result.state === "done" && detail.length ? h("div", { class: "callout" }, detail) : null;
  return h("div", { id: "prep-brief" }, run, h("h3", {}, "Interview prep"), notes, text,
    h("p", { class: "muted" }, "Read it against what you remember. The assay catches invented numbers and terms, not a true fact framed misleadingly."),
    h("div", { class: "row" }, fileLink(job.prep_file, "Open the file", "btn small")));
}

// The points a web research run dropped, to end a sentence on those it kept. Of them, `full` are the ones whose sources did
// come up, and which there was no room for (#850).
const droppedPoints = ({ points, full = 0 }) => {
  const said = [points > full ? `${plural(points - full, "point")} that didn't` : "", full ? `${plural(full, "point")} it had no room for` : ""];
  return points ? `, and dropped ${said.filter(Boolean).join(" and ")}` : "";
};

// What the web says about how the employer works, which every job there shares, and where to read reviews yourself.
// Built like an industry's outlook: every point links the source the research run found it in.
function culturePart(job) {
  const c = job.culture;
  const links = job.culture_links || [];
  if (!c && !links.length) return null;
  const report = c && c.report;
  const running = researching(job);
  const error = h("p", { class: "error", role: "alert" });
  const start = c ? h("button", { class: "btn", type: "button", disabled: running || inDemo(), title: demoTitle(), onclick: async () => {
    start.disabled = true;
    try {
      await api(`/api/job/${job.id}/culture`, {});
      await openJob(job.id);
    } catch (err) {
      error.textContent = err.message;
      start.disabled = false;
    }
  } }, running ? "Researching…" : report ? "Research again" : "Research with Claude") : null;
  let line;
  if (running) line = `Searching the web, started ${ago(c.started_at)}. This takes a few minutes, and you can close this panel meanwhile.`;
  else if (c && c.state === "failed") line = h("span", { class: "alert" }, `The last try didn't finish: ${c.detail}${report ? " The research below is the one before it." : ""}`);
  else if (report) line = `Researched ${ago(report.generated_at)}${c.stale ? ", so it may be out of date" : ""}. Every job at ${job.company} shares it, and tailoring sums it up in the notes.`;
  else if (c) line = `Claude searches the web for how this employer works: process, performance reviews, layoffs and its labor record. Every point links its source. Each run uses your Claude plan for a few minutes. ${spendShort("culture")}`;
  if (line && !running && !report && !(c && c.state === "failed")) line = [line, " ", sendsLine("culture")];
  const sources = report ? new Map(report.sources.map((s) => [s.n, s])) : new Map();
  const cite = (n) => {
    const source = sources.get(n);
    const href = source && safeHref(source.url);
    return href ? h("a", { class: "cite", href, target: "_blank", rel: "noopener noreferrer", title: source.title }, `[${n}]`) : null;
  };
  const empty = report ? report.nothing_found || [] : [];
  return h("div", { class: "outlook" },
    h("h3", {}, "Employer"),
    start ? h("div", { class: "outlook-head" }, start, h("span", { class: "muted" }, line)) : null,
    error,
    report ? [
      report.sections.map((section) => [
        h("h4", {}, section.heading),
        h("ul", {}, section.points.map((point) => h("li", {}, point.text, point.sources.map(cite)))),
      ]),
      empty.length ? h("p", { class: "info-note" }, `Found nothing on: ${empty.join(", ")}. That means nothing turned up, not that the record is clean.`) : null,
      report.sources.length ? h("details", { class: "outlook-sources" }, h("summary", {}, `Sources (${report.sources.length})`),
        h("ol", {}, report.sources.map((s) => h("li", { value: String(s.n) },
          safeHref(s.url) ? h("a", { href: safeHref(s.url), target: "_blank", rel: "noopener noreferrer" }, s.title) : s.title,
          [s.publisher, s.date].filter(Boolean).length ? h("span", { class: "muted" }, ` · ${[s.publisher, s.date].filter(Boolean).join(", ")}`) : null)))) : null,
      h("p", { class: "info-note" }, "Written by Claude from a web search. Pyrite kept only points whose sources came up in that search",
        droppedPoints(report.dropped),
        ". It can't tell whether a page says what a point claims, so open the source before relying on it."),
    ] : null,
    links.length ? h("p", { class: "muted" }, "Read reviews yourself, since review sites don't allow automated reading: ",
      links.flatMap((link, i) => [i ? " · " : "", h("a", { href: safeHref(link.url), target: "_blank", rel: "noopener noreferrer" }, link.name)])) : null);
}

// Reopening would wipe anything being typed in the panel, so only do it once the result is in.
async function watchRefresh(id) {
  if (openJobId !== id) return;
  try {
    const job = await api(`/api/job/${id}`);
    if (!working(job)) {
      await refresh(true);
      if (openJobId === id) await openJob(id);
      return;
    }
  } catch (err) {
    // The dashboard may be restarting, so keep waiting.
  }
  refreshWatch = setTimeout(() => watchRefresh(id), 5000);
}

// Today in this computer's time zone, as a date input wants it, or the day `plus` days on from it.
function localToday(plus = 0) {
  const now = new Date();
  now.setDate(now.getDate() + plus);
  return localDay(now);
}

// The day a moment falls on here, the same way.
const localDay = (at) => `${at.getFullYear()}-${String(at.getMonth() + 1).padStart(2, "0")}-${String(at.getDate()).padStart(2, "0")}`;

// A box for the day something was done, which takes none to come. With `starts`, it starts on today. A page is often left
// open past midnight, so both are looked at again each minute and as you press anything: what you did goes under the day
// it is then, unless you picked the day yourself.
function dayDone(el, starts = false) {
  el.max = localToday();
  el.dataset.today = el.max;
  if (starts) el.dataset.starts = "";
  delete el.dataset.picked;
  return el;
}

function dayTurned() {
  const now = localToday();
  for (const el of document.querySelectorAll("input[data-today]")) {
    const was = el.dataset.today;
    if (was === now) continue;
    el.dataset.today = el.max = now;
    if (!("starts" in el.dataset)) continue;
    if (el.value === was && !("picked" in el.dataset)) el.value = now;
    if (el.filed === was) el.filed = now;
  }
}
setInterval(dayTurned, 60000);
// Ahead of what the press does, and of the browser's own look at the day.
["click", "focusin"].forEach((kind) => document.addEventListener(kind, dayTurned, true));
document.addEventListener("input", (e) => { if ("today" in e.target.dataset) e.target.dataset.picked = ""; }, true);

// #229, #685: the note this application is due. Pyrite writes it from the record, so it's there to copy at once. For a
// first note Claude can pick up to two lines of your fact bank, which are copied in as you wrote them.
async function startNote(job, error) {
  if (!window.confirm(`Have Claude pick facts for this note?${spendLead("note")}\n\nUp to two lines of your fact bank go in word for word. Claude writes nothing.${spendSaid("note")}${sendsSaid("note")}`)) return;
  if (!await actHere(job, { action: "note_facts" }, error) || openJobId !== job.id) return;
  const going = $("drawer").querySelector("#reaching-out .note-going");
  if (going) going.focus();
  announce("Picking facts for the note. This says when it's done.");
}

function noteBlock(job) {
  const note = job.note;
  if (!note) return null;
  const text = h("p", { class: "answer-text note-draft", tabindex: "-1" }, note.text);
  const copy = h("button", { class: "btn small", type: "button", onclick: async () => {
    try {
      await navigator.clipboard.writeText(note.text);
      copy.textContent = "Copied";
      announce("Copied the note.");
    } catch (err) {
      // No clipboard, as on a page served without HTTPS under another name: selected instead, ready for Ctrl+C.
      window.getSelection().selectAllChildren(text);
      announce("Couldn't copy it, so it's selected: copy it with the keyboard.");
    }
  } }, "Copy");
  const run = note.run || {};
  const error = h("p", { class: "error", role: "alert" });
  const label = noting(job) ? "Picking…" : note.picked ? "Pick again" : "Add facts that fit";
  return h("div", { class: "stack note-block" },
    noting(job) ? h("div", { class: "callout note-going", tabindex: "-1" }, h("strong", {}, "Picking facts"),
      h("p", {}, "This takes a minute. You can close this panel."))
      : run.state === "failed" ? h("div", { class: "callout bad" }, h("strong", {}, `Picking facts stopped, ${ago(run.at)}`), h("p", {}, run.detail)) : null,
    note.text ? text : null,
    note.said ? h("p", { class: "muted" }, note.said) : null,
    // What was said there is yours to add, so it's read before Copy, which doesn't take your notes (#646, #685).
    note.text && note.talked ? h("p", { class: "note-add" }, "After you paste it, add one thing you talked about.") : null,
    note.text && note.round_notes ? h("p", { class: "muted answer-text note-yours" }, `Your notes, not in the note: ${note.round_notes}`) : null,
    // What holds it back is a line in place of the note (#660).
    note.blocked ? h("p", { class: "muted" }, note.blocked) : null,
    note.text ? h("div", { class: "row" }, copy, note.can_pick
      ? h("button", { class: "btn small", type: "button", disabled: noting(job) || inDemo(), title: demoTitle(), onclick: () => startNote(job, error) }, label) : null) : null,
    error);
}

// Logs a note or message about a sent application. Each one shows in the timeline, and the follow-up reminder moves to a week after it.
function outreachBlock(job) {
  if (!job.can_reach_out) return null;
  const day = dayDone(h("input", { type: "date", "aria-label": "Day you reached out" }), true);
  keepDraft(job.id, "outreachDay", day, localToday());
  const to = h("input", { placeholder: "Who, such as the hiring manager (optional)", "aria-label": "Who you reached out to", maxlength: "120" });
  keepDraft(job.id, "outreachTo", to, "");
  const note = h("input", { placeholder: "What you sent or asked (optional)", "aria-label": "Note about reaching out", maxlength: String(LIMITS.note) });
  keepDraft(job.id, "outreachNote", note, "");
  const said = job.reached_out
    ? "Logged in the timeline. Log each note you send."
    : job.note && job.note.kind === "reach_out" ? "A short note to the hiring manager within a few days of applying. Logging it moves the follow-up reminder to a week after it."
    : "Logging a note moves the follow-up reminder to a week after it.";
  return h("div", { id: "reaching-out" }, h("h3", { tabindex: "-1" }, "Reaching out"), h("p", { class: "muted" }, said), noteBlock(job),
    h("div", { class: "stack" }, to, note, h("div", { class: "row" }, day,
      h("button", { class: "btn", type: "button",
        onclick: () => tryAct(job.id, { action: "reached_out", date: day.value, to: to.value, note: note.value }, "Couldn't log that",
          ["outreachDay", "outreachTo", "outreachNote"]) }, "Reached out"))));
}

// Goes up with each job asked for, each closing and each address gone to, but not when the open job is drawn again.
let panelAsked = 0;

// `list` is the order of the list it was opened from, for Previous and Next, and `advance` says whether a pass or a
// tailor moves on to the next one in it, as Prospects and To do do. Returns whether the job could be opened.
// Answers whether it opened: false when it couldn't, and null when the server says there's no such job.
// `still`, asked once the job's answer is in, says whether to go on: false leaves the panel as it is.
// An answer that comes after you closed the panel, or asked for another job, is dropped, and undefined says so: on a slow
// machine it opened the panel again, and took the address with it.
async function openJob(id, list, advance = false, still = () => true) {
  const again = openJobId === id;
  if (roundAsked !== id) roundAsked = null;
  if (!again) panelAsked += 1;
  const asked = panelAsked;
  const dropped = () => asked !== panelAsked || (again && openJobId !== id);
  let job;
  let at;
  try {
    // Read again when a save of its boxes lands meanwhile, which this answer may be from before.
    do {
      at = savesLanded.get(id);
      job = await api(`/api/job/${id}`);
    } while (at !== savesLanded.get(id));
  } catch (err) {
    if (dropped()) return undefined;
    if (err.status === 404) return null;  // Gone, which each caller says in its own words, or needn't.
    // Said here, once, so no click on a job does nothing (#811). One that needs the key has its own dialog.
    if (err.status !== 401) toast(err.message);
    return false;
  }
  if (dropped()) return undefined;
  if (!still()) return false;
  panelDrawn = { says: panelSays(job), verdict: job.verdict || "" };
  if (list) {
    nav = list;
    navAdvance = advance;
  } else if (!nav.includes(id)) {
    nav = [];
    navAdvance = false;
  }
  const wasOpen = !$("drawer").hidden;
  // Drawn again for the same job, it stays where you were in it, so you see what the button did (#678).
  const scrolled = wasOpen && openJobId === id ? $("drawer").scrollTop : 0;
  if (!wasOpen) hashBeforeJob = tabAddress();
  if (job.status === "new" && !job.seen && !state.demo) markSeen(id);
  openJobId = id;
  // The address names the job while its panel is open, so it can be bookmarked or linked from a note.
  if (!wasOpen && location.hash.startsWith("#companies/") && history.state !== OVER) companyLeaveFor(`#job-${id}`);
  else addressPut(`#job-${id}`, history.state);
  clearTimeout(refreshWatch);
  if (working(job)) refreshWatch = setTimeout(() => watchRefresh(id), 5000);
  const noteEl = h("input", { placeholder: "Add a note to this update (optional)", "aria-label": "Note for this update", style: "width:100%",
    maxlength: String(LIMITS.note) });
  keepDraft(id, "update", noteEl, "");
  const notesStatus = h("span", { class: "muted part-status", role: "status" });
  const notesEl = h("textarea", { rows: 3, "aria-label": "Your notes", maxlength: String(LIMITS.notes) });
  keepDraft(id, "notes", notesEl, job.notes || "", notesStatus);
  const nextStatus = h("span", { class: "muted part-status", role: "status" });
  const nextText = h("input", { placeholder: "e.g. Phone screen with the hiring manager", "aria-label": "Next step", maxlength: String(LIMITS.nextStep) });
  keepDraft(id, "nextText", nextText, job.next_action || "");
  const nextDate = h("input", { type: "date", "aria-label": "Next step date" });
  keepDraft(id, "nextDate", nextDate, job.next_action_date || "");
  // The text and the date save together, so either one unsaved shows on the one status.
  sayUnsaved(nextStatus, id, { nextText, nextDate });
  const href = safeHref(job.url);

  // A blocked draft's status says so, and leads to what blocked it.
  const status = job.status === "needs_fix" ? h("button", { class: "linkish", type: "button", onclick: () => {
    pickDrawerTab("documents", true);
    $("drawer").scrollTop = 0;
  } }, "Blocked by the fact check") : job.encouraged && job.status === "rejected" ? ENCOURAGED_LABEL
    : job.unread_source ? "Check again before you send it" : jobStatus(job);
  const facts = [["Status", status], ["Location", [job.location || "Not stated", " ", NOT_SENT.includes(job.status) ? outsidePills(job) : null]], ["Also listed in", (job.also_listed || []).join("; ")],
    ["Pay", job.pay_home ? [job.comp, ". That's worth ", h("button", { class: "linkish pay-worth", type: "button", onclick: () => {
      pickDrawerTab("posting", true);
      $("drawer").querySelector(".relocation").scrollIntoView({ block: "start" });
    } }, payWorth(job.pay_home)), "."] : job.comp],
    ["Role type", [job.track, MANAGES[job.manages]].filter(Boolean).join(" · ")],
    ["Resume written with", job.written_with ? [`${job.written_with}, from `, h("a", { href: "#profile/my_roles" }, "My roles")] : ""],
    ["Fit", job.fit ? `${capitalized(job.fit)}: ${job.fit_reason}` : ""], [job.added ? "Added" : "Found", shortDate(job.first_seen)],
    ["Posted", job.posted_at ? shortDate(job.posted_at) : ""],
    ["First posted", job.first_posted_at && job.first_posted_at !== job.posted_at ? `${shortDate(job.first_posted_at)} (${daysAgo(job.age_days)})` : ""],
    ["Listed for", !job.first_posted_at || job.first_posted_at === job.posted_at ? (job.age_days === null ? "" : job.age_days === 0 ? "Posted today" : plural(job.age_days, "day")) : ""],
    ["Reposted", job.reposts ? `${job.reposts} time${job.reposts > 1 ? "s" : ""}${job.last_reposted_at ? `, last ${shortDate(job.last_reposted_at)}` : ""}` : ""],
    ["Re-dated", job.redates ? `${job.redates} time${job.redates > 1 ? "s" : ""}` : ""],
    ["Applied", job.applied_at ? `${shortDate(appliedDay(job))} (${daysAgo(job.days_since_applied)})` : ""],
    ["Heard back", job.response_at ? shortDate(jobDay(job, job.response_at)) : ""],
    ["Offer", job.offer_at ? shortDate(jobDay(job, job.offer_at)) : ""]].filter(([, value]) => value);

  const dayCounts = new Map();
  const eventDay = (e) => shortDate(jobDay(job, e.ts));
  job.events.forEach((e) => dayCounts.set(eventDay(e), (dayCounts.get(eventDay(e)) || 0) + 1));
  const blocks = {
    // What's happening with it now and what you'd do next. In the order you apply: what could stop you, then the posting
    // and the files to upload, then where it stands.
    overview: [
      beforeApplyBlock(job),
      job.posting_closed_at ? h("div", { class: "callout bad" }, `This posting came down around ${shortDate(job.posting_closed_at)}.`) : null,
      job.ghost_risk ? h("div", { class: "callout bad" }, h("strong", {}, "Possible ghost job"),
        h("p", {}, `${capitalized(job.ghost_reason)}. A prompt to look closer, not proof: some companies keep real openings up all year. Consider asking a recruiter whether it's actively being filled.`)) : null,
      dealbreakerBlock(job),
      replyBlock(job),
      // Nothing has shown Pyrite that such a posting is real, and a made-up one is most often one that was sent to you.
      job.added && NOT_SENT.includes(job.status) ? h("p", { class: "muted added-note" }, "You added this one, and no board you watch lists it. Check it's on the company's own site.") : null,
      applyRow(job, href, true, noteEl),
      changedBlock(job),
      keptCopyBlock(job),
      stuckBlock(job),
      beforeSendBlock(job),
      offerTermsBlock(job),
      h("dl", { class: "facts" }, facts.flatMap(([key, value]) => [h("dt", {}, key), h("dd", {}, value)])),
      stretchBlock(job),
      rankBlock(job),
      job.employer ? companyInterest(job.employer, job) : null,
      h("div", { id: "next-step" }, h("h3", {}, "Next step"), h("div", { class: "stack" },
        job.status === "interviewing" ? null : mailRead(job.id, job.mail_read), nextText,
        h("div", { class: "row" }, nextDate, h("button", { class: "btn", type: "button",
          onclick: () => tryAct(job.id, { action: "next_action", text: nextText.value, date: nextDate.value, was: () => nextStepBase(id, nextText, nextDate) }, undefined, ["nextText", "nextDate"]) }, "Save"),
        job.next_action_date ? calendarLink(`/api/job/${job.id}/next-step.ics`, "Add the next step to your calendar") : null,
        nextStatus))),
      roundsBlock(job),
      peopleBlock(job),
      outreachBlock(job),
      h("div", {}, h("h3", {}, "Your notes"), h("div", { class: "stack" }, notesEl, h("div", { class: "row" },
        h("button", { class: "btn", type: "button", onclick: () => tryAct(job.id, { action: "note", notes: notesEl.value, was: () => boxBase(id, "notes", notesEl) }, undefined, ["notes"]) }, "Save notes"),
        notesStatus))),
    ],
    // The draft, the check that covers it, and the runs that rewrite or prepare.
    // One screen for three moments: a blocked draft, one to read and send, and what was sent. What a draft that passed
    // asks for is reading, so its tools go below it.
    documents: [
      autofillBlock(job),
      sentDriftBlock(job) || frozenBlock(job),
      keptCopyBlock(job),
      checkBlock(job),
      job.status === "ready" ? null : toolsRow(job),
      refreshBlock(job),
      draftBlock(job),
      sendBlock(job, href),
      overlapNote(job),
      answersBlock(job),
      job.status === "ready" ? toolsRow(job) : null,
      prepBlock(job),
      job.notes_md || job.notes_unread ? panelFold(job, "notes", "Fit and interview notes", Boolean(job.notes_unread),
        job.notes_unread ? h("p", { class: "callout bad notes-unread" }, `${job.notes_unread} What can't be read shows as \uFFFD here, and a rewrite of the draft waits until it can.`) : null,
        h("div", { class: "prose markdown" }, markdown(job.notes_md))) : null,
    ],
    // What the posting says, and what Pyrite made of it.
    posting: [
      job.may_be_repost ? h("div", { class: "callout" }, "This Workday link ends in -1 or similar, which often means the requisition has more than one posting. It may have been posted before. This is only a hint, and it doesn't affect priority.") : null,
      freshnessPills(job).length ? h("div", { class: "signals" }, freshnessPills(job)) : null,
      (job.flags.length ? h("div", { class: "callout" }, h("strong", {}, "Flagged"), h("ul", {}, job.flags.map((flag) => h("li", {},
        flag, flagQuote(job, flag) ? `. ${flagQuote(job, flag)}` : "")))) : null),
      readBlock(job),
      relocationBlock(job),
      culturePart(job),
      job.description ? h("div", {}, h("h3", {}, "Posting"), h("div", { class: "prose" }, job.description)) : null,
    ],
    activity: [
      h("div", {}, h("h3", {}, "Timeline"), h("ul", { class: "timeline" }, job.events.map((e) => h("li", {},
        h("time", {}, eventWhen(e, eventDay(e), dayCounts)), eventName(e), e.detail ? h("span", { class: "detail" }, ["reply_detected", "reply_dismissed", "read_as_receipt", "came_before", "may_be_about", "may_be_about_dismissed"].includes(e.kind) ? replyDetailShown(e.detail) : e.opens ? namingJob(e) : e.detail) : null,
        e.mail_text ? mailFold(`${job.id} ${e.detail}`, e.mail_text, "") : null)))),
    ],
  };
  // A second record of an application is only what's kept of it: what it was, and what was sent.
  if (job.application) {
    blocks.overview = [
      joinedBlock(job),
      h("dl", { class: "facts" }, facts.flatMap(([key, value]) => [h("dt", {}, key), h("dd", {}, value)])),
      job.notes ? h("div", {}, h("h3", {}, "Your notes"), h("p", { class: "prose" }, job.notes)) : null,
    ];
    blocks.documents = [sentDriftBlock(job) || frozenBlock(job), keptCopyBlock(job), draftBlock(job), answersBlock(job)];
  }
  if (!blocks.documents.some(Boolean)) blocks.documents = [h("p", { class: "muted" }, "Nothing written for this job yet. Its resume and letter show here once they are.")];

  fill($("drawer"),
    h("div", { class: "drawer-head" },
      stageIcon(STAGE_ICONS[job.status], 48, "drawer-stage"),
      h("div", { class: "drawer-title" }, h("h2", {}, job.title), h("p", { class: "muted" }, companyLink(job), " · ",
        h("span", { class: "job-number", title: `The number pyrite commands take, as in pyrite status ${job.id}` }, `Job ${job.id}`))),
      h("button", { class: "btn", type: "button", onclick: closeDrawer }, "Close")),
    navBar(id),
    job.application ? null : scamWarning(job),
    job.application ? null : jobActions(job, noteEl),
    ...drawerTabs(id, blocks),
  );
  if (editBegun(job.id)) showEditForm(job, true);
  $("drawer").setAttribute("aria-label", `${job.title}, ${job.company}`);
  $("drawer").hidden = false;
  placeDrawer();
  markOpenJob();
  $("drawer").scrollTop = scrolled;
  // Focus goes into the panel so the keyboard shortcuts and Tab start there, not on the page behind it. What just
  // finished for this job, such as a brief written, takes it. Drawn again, the control that had it keeps it.
  const { selector, toFix, stay } = focusOnOpen && focusOnOpen.id === id ? focusOnOpen : {};
  const then = selector ? $("drawer").querySelector(selector) : null;
  if (selector) focusOnOpen = null;
  if (!wasOpen || !$("drawer").contains(document.activeElement)) {
    const again = wasOpen && !then && focusPlace && focusPlace.layer === $("drawer") ? focusNearest(focusPlace) : null;
    if (again) focusPut(again, focusPlace.el);
    else $("drawer").focus();
  }
  if (then && document.activeElement === $("drawer")) {
    if (stay) then.focus({ preventScroll: true });
    else if (toFix) goToFix(job, selector);
    else {
      then.scrollIntoView({ block: "start" });
      then.focus();
    }
  }
  return true;
}

// ---- After the reply: interview rounds and the people on a job ----

// A calendar file to open in your own calendar. Nothing is sent anywhere.
const calendarLink = (href, title) => h("a", { class: "btn small", href, download: "", title }, "Calendar");

const roundWhen = (at) => (at.includes("T")
  ? `${dayName(at.slice(0, 10))}, ${toDate(at).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" })}`
  : dayName(at));

// A form's error shown beside the form, so the panel doesn't jump to the top to say what's wrong. `saves` are the
// draft fields the form's boxes keep, dropped once it goes through, as act() has them.
// Answers whether it went through.
async function actHere(job, body, errorEl, saves = []) {
  errorEl.textContent = "";
  try {
    return await act(job.id, body, saves);
  } catch (err) {
    if (!refusedElsewhere(job.id, err.message, errorEl)) errorEl.textContent = err.message;
    return false;
  }
}

// A form's boxes keep what's typed in them through a redraw of the panel, such as Save notes makes, as the notes do.
// `boxes` maps each draft field to its box, whose value as built is the empty form's. Answers whether any holds text.
function keepForm(id, boxes) {
  Object.entries(boxes).forEach(([field, el]) => keepDraft(id, field, el, el.value));
  return Object.keys(boxes).some((field) => field in (drafts.get(id) || {}));
}

// A round's words, as its line on the panel has them: "Phone screen, Thu, Dec 10, 2:30 PM".
const roundSaid = (job, r) => `${(job.round_kinds || {})[r.kind] || "Interview"}, ${roundWhen(r.at)}`;

// Remove takes a round's notes with it and sits beside Edit notes, so it offers Undo, as Take off does (#677). What you
// typed and hadn't saved comes back too.
async function removeRound(job, r) {
  if (!(await tryAct(job.id, { action: "delete_round", id: r.id }, "Couldn't take it off"))) return;
  toast(`${job.company}: took off ${roundSaid(job, r)}.`, () => api(`/api/job/${job.id}/action`, { action: "undo_round", id: r.id }));
}

// What to ask before a round goes on a day before the one you applied, or "". In January the old year is an easy slip, so
// both days are said with theirs. It asks and doesn't refuse, since some employers talk to you before you apply.
function beforeApplied(job, day, ask) {
  const applied = appliedDay(job);
  const year = (iso) => toDate(iso).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
  return !applied || toDate(day) >= new Date(toDate(applied).getFullYear(), toDate(applied).getMonth(), toDate(applied).getDate()) ? ""
    : `That round is on ${year(day)}, before the day you applied, ${year(applied)}. Check the year. ${ask}`;
}

// A round moved to another day or time keeps its notes. The boxes keep what's picked through a redraw, as its notes do.
function roundMover(job, r) {
  const [wasDay, wasTime = ""] = r.at.split("T");
  const fields = [`round${r.id}Day`, `round${r.id}Time`];
  const day = h("input", { type: "date", "aria-label": "Round's new day" });
  const time = h("input", { type: "time", "aria-label": "Round's new time (optional)" });
  keepDraft(job.id, fields[0], day, wasDay);
  keepDraft(job.id, fields[1], time, wasTime);
  const error = h("p", { class: "error", role: "alert" });
  const save = async () => {
    if (!day.value) {
      error.textContent = "Pick the round's day first. The time can stay empty.";
      day.focus();
      return;
    }
    const early = day.value === wasDay ? "" : beforeApplied(job, day.value, "Move it there anyway?");
    if (early && !window.confirm(early)) {
      day.focus();
      return;
    }
    const at = time.value ? `${day.value}T${time.value}` : day.value;
    if (await actHere(job, { action: "update_round", id: r.id, fields: { at } }, error, fields)) {
      announce(`Round moved: ${roundSaid(job, { ...r, at })}.`);
      if (!typingIn($("drawer"))) $("drawer").querySelector(`li.round[data-round="${r.id}"]`)?.focus();
    }
  };
  const form = h("div", { class: "stack", hidden: !fields.some((field) => field in (drafts.get(job.id) || {})) },
    h("div", { class: "row" }, day, time, h("button", { class: "btn small primary", type: "button", onclick: save }, "Save time"),
      h("button", { class: "btn small", type: "button", onclick: () => {
        forgetDraft(job.id, fields);
        [day.value, time.value] = [day.filed, time.filed];
        form.hidden = true;
        button.focus();
      } }, "Cancel")), error);
  const button = h("button", { class: "btn small", type: "button", onclick: () => { form.hidden = false; day.focus(); } }, "Edit time");
  return { button, form };
}

// The job whose Add a round form is open to ask its interview's day: Interview was just logged, or To do's Set a day
// opened it. The move is on record already, so Not yet, or closing the panel, only puts the question away (#867).
let roundAsked = null;
const ROUND_BOXES = ["roundDay", "roundTime", "roundKind", "roundWho"];
const asksRoundDay = (body) => body.action === "heard_back" && body.kind === "interview";

// The panel asks it the next time it draws this job, on Overview, where the form is.
function askRoundNext(id) {
  roundAsked = id;
  drawerTab = "overview";
  focusOnOpen = { id, selector: ".add-round input[type=date]" };
}

async function askRoundDay(id, list, advance) {
  askRoundNext(id);
  return openJob(id, list, advance);
}

function roundsBlock(job) {
  if (!job.applied_at) return null;
  // Another answer since, such as Rejected, here or in another tab, puts the question away.
  const asked = roundAsked === job.id && job.status === "interviewing";
  const kinds = job.round_kinds || {};
  const list = (job.rounds || []).map((r) => {
    const notes = h("textarea", { rows: 3, maxlength: "5000", "aria-label": "What was asked and how it went",
      placeholder: "What was asked, and how it went" });
    const field = `round${r.id}Notes`;
    keepDraft(job.id, field, notes, r.notes || "");
    const editor = h("div", { class: "stack", hidden: !(field in (drafts.get(job.id) || {})) }, notes, h("div", { class: "row" },
      h("button", { class: "btn small primary", type: "button", onclick: () => tryAct(job.id, { action: "update_round", id: r.id, fields: { notes: notes.value }, was: () => boxBase(job.id, field, notes) }, "Couldn't save the notes", [field]) }, "Save notes"),
      h("button", { class: "btn small", type: "button", onclick: () => { forgetDraft(job.id, [field]); notes.value = notes.filed; editor.hidden = true; } }, "Cancel")));
    const { button: move, form: mover } = roundMover(job, r);
    return h("li", { class: "round", "data-round": r.id, "data-undone-with-move": r.id === job.undo_takes_round ? "yes" : null, tabindex: "-1" },
      h("div", { class: "row" }, h("strong", {}, kinds[r.kind] || "Interview"), h("span", {}, roundWhen(r.at)),
        r.with_whom ? h("span", { class: "muted" }, `with ${r.with_whom}`) : null),
      r.notes ? h("p", { class: "round-notes" }, r.notes) : null,
      h("div", { class: "row" },
        h("button", { class: "btn small", type: "button", onclick: () => { editor.hidden = false; notes.focus(); } }, r.notes ? "Edit notes" : "How it went"),
        move,
        calendarLink(`/api/job/${job.id}/round-${r.id}.ics`, "Add this round to your calendar"),
        h("button", { class: "btn small danger", type: "button", onclick: () => removeRound(job, r) }, "Remove")),
      mover, editor);
  });
  const day = h("input", { type: "date", "aria-label": "Round's day" });
  const time = h("input", { type: "time", "aria-label": "Round's time (optional)" });
  const kind = h("select", { "aria-label": "Kind of round" }, Object.entries(kinds).map(([key, name]) => h("option", { value: key }, name)));
  const who = h("input", { placeholder: "With whom (optional)", "aria-label": "Who it's with", maxlength: "300" });
  if (asked) kind.value = "other";  // Not said yet, so it isn't put down as the first kind on the list.
  const roundError = h("p", { class: "error", role: "alert" });
  const boxes = Object.fromEntries(ROUND_BOXES.map((field, i) => [field, [day, time, kind, who][i]]));
  const begun = keepForm(job.id, boxes);
  // A day box left empty, or holding a part of a date, gives no value: said in the box's own terms, with focus on it,
  // rather than as the server's YYYY-MM-DD (#577). Once added, the new round is said and takes focus.
  const add = async () => {
    if (!day.value) {
      roundError.textContent = "Pick the round's day first: the day box is empty or holds only part of a date. The time can stay empty.";
      day.focus();
      return;
    }
    const early = beforeApplied(job, day.value, "Add it anyway?");
    if (early && !window.confirm(early)) {
      day.focus();
      return;
    }
    const had = new Set((job.rounds || []).map((r) => r.id));
    // A new round can be given the number of one taken off, whose unsaved notes aren't its own.
    forgetDraft(job.id, Object.keys(drafts.get(job.id) || {}).filter((field) => {
      const [, number] = field.match(/^round(\d+)/) || [];
      return number && !had.has(Number(number));
    }));
    roundAsked = null;
    const added = await actHere(job, { action: "add_round", fields: { at: time.value ? `${day.value}T${time.value}` : day.value, kind: kind.value, with_whom: who.value } },
      roundError, Object.keys(boxes));
    if (openJobId !== job.id) return;  // On to another job, whose rounds aren't this one's.
    if (!added) {
      if (asked) roundAsked = job.id;
      $("drawer").querySelector(".add-round input[type=date]")?.focus();
      return;
    }
    const round = [...$("drawer").querySelectorAll("li.round[data-round]")].find((li) => !had.has(Number(li.dataset.round)));
    if (!round) return;
    if (!typingIn($("drawer"))) {
      round.scrollIntoView({ block: "nearest" });
      round.focus();
    }
    const said = [...round.querySelector(".row").children].map((el) => el.textContent.trim()).join(", ");
    // Given right after Interview, it's part of that move, which Undo takes back whole, so both are named.
    if (round.dataset.undoneWithMove) toast(`${job.company}: moved to ${statusName("interviewing")} and added ${said}.`, undoOf(job.id));
    announce(`Round added: ${said}.`);
  };
  const usual = "The next one becomes the next step, unless you wrote your own.";
  const hint = h("p", { class: "muted" }, asked ? "When is it? Only the day is needed." : usual);
  const notYet = asked ? h("button", { class: "btn small", type: "button", onclick: () => {
    roundAsked = null;
    forgetDraft(job.id, ROUND_BOXES);
    [day.value, time.value, kind.selectedIndex, who.value] = ["", "", 0, ""];
    [hint.textContent, roundError.textContent, notYet.hidden, adding.open] = [usual, "", true, false];
    adding.querySelector("summary").focus();
  } }, "Not yet") : null;
  const adding = h("details", { class: "add-round", "aria-label": "Add a round", open: begun || asked }, h("summary", {}, "Add a round"),
    h("div", { class: "stack" }, hint, job.status === "interviewing" ? mailRead(job.id, job.mail_read) : null, h("div", { class: "row" }, day, time, kind), who,
      h("div", { class: "row" }, h("button", { class: "btn small primary", type: "button", onclick: add }, "Add round"), notYet), roundError));
  return h("div", { class: "rounds-block" }, h("h3", {}, "Interviews"),
    list.length ? h("ol", { class: "rounds" }, list) : null,
    adding);
}

function peopleBlock(job) {
  if (!job.applied_at) return null;
  const roles = job.person_roles || {};
  const list = (job.people || []).map((p) => h("li", { "data-person": p.id },
    h("strong", {}, p.name), " ", h("span", { class: "muted" }, roles[p.role] || ""), p.email ? [" · ", h("span", { class: "mono" }, p.email)] : null, " ",
    h("button", { class: "btn small danger", type: "button", onclick: () => tryAct(job.id, { action: "delete_person", id: p.id }, "Couldn't take them off") }, "Remove")));
  const name = h("input", { placeholder: "Name", "aria-label": "Their name", maxlength: "120" });
  const role = h("select", { "aria-label": "Their role" }, Object.entries(roles).map(([key, label]) => h("option", { value: key }, label)));
  const email = h("input", { type: "email", placeholder: "Email (optional)", "aria-label": "Their email" });
  const personError = h("p", { class: "error", role: "alert" });
  const boxes = { personName: name, personRole: role, personEmail: email };
  const begun = keepForm(job.id, boxes);
  return h("div", { class: "people-block" }, h("h3", {}, "People"),
    list.length ? h("ul", { class: "people" }, list) : null,
    h("details", { class: "add-person", open: begun }, h("summary", {}, "Add a person"),
      h("div", { class: "stack" }, h("p", { class: "muted" }, "Mail from an address here counts as about this employer's applications when Pyrite looks for replies, so add outside recruiters and personal addresses."),
        h("div", { class: "row" }, name, role), email,
        h("div", { class: "row" }, h("button", { class: "btn small primary", type: "button",
          onclick: () => actHere(job, { action: "add_person", fields: { name: name.value, role: role.value, email: email.value } }, personError, Object.keys(boxes)) }, "Add person")),
        personError)));
}

// ---- The panel's layout: pinned beside the list on a wide screen, a dialog over it on a narrow one ----

const PINNED = window.matchMedia("(min-width: 1600px)");
const DRAWER_TABS = [["overview", "Overview"], ["documents", "Documents"], ["posting", "Posting"], ["activity", "Activity"]];
// The tab you were on carries to the next job you open, so stepping through a list compares like with like.
let drawerTab = "overview";

// A dialog shuts the page behind it out; a pinned pane sits beside the list, which stays live so a click there opens
// another job in the same pane.
// The card or row of the job the panel shows, marked so it's clear beside a pinned panel which one is open.
function markOpenJob() {
  document.querySelectorAll(".open-job").forEach((el) => el.classList.remove("open-job"));
  if (openJobId === null || $("drawer").hidden) return;
  document.querySelectorAll(`#board .card[data-id="${openJobId}"], #radar tr[data-id="${openJobId}"], #archive tr[data-id="${openJobId}"], #company-page li[data-id="${openJobId}"]`)
    .forEach((el) => el.classList.add("open-job"));
}

function placeDrawer() {
  const open = !$("drawer").hidden;
  const pinned = open && PINNED.matches;
  document.body.classList.toggle("pane-pinned", pinned);
  $("drawer").setAttribute("aria-modal", pinned ? "false" : "true");
  $("scrim").hidden = !open || pinned;
  pageBehind().forEach((el) => { el.inert = open && !pinned; });
}
PINNED.addEventListener("change", placeDrawer);

function drawerTabs(id, blocks) {
  const tabs = DRAWER_TABS.map(([key, label]) => h("button", {
    type: "button", role: "tab", id: `job-tab-${key}`, "data-tab": key, "aria-controls": `job-panel-${key}`,
    "aria-selected": String(key === drawerTab), tabindex: key === drawerTab ? "0" : "-1", onclick: () => pickDrawerTab(key, false),
  }, label));
  const panels = DRAWER_TABS.map(([key]) => h("div", { class: "drawer-panel", role: "tabpanel", id: `job-panel-${key}`,
    "aria-labelledby": `job-tab-${key}`, "data-tab": key, hidden: key !== drawerTab }, ...blocks[key].filter(Boolean)));
  const list = h("div", { class: "drawer-tabs", role: "tablist", "aria-label": `Job ${id}` }, tabs);
  list.addEventListener("keydown", tabKeys);
  return [list, ...panels];
}

function pickDrawerTab(key, focus) {
  drawerTab = key;
  $("drawer").querySelectorAll("[role=tab]").forEach((tab) => {
    const on = tab.dataset.tab === key;
    tab.setAttribute("aria-selected", String(on));
    tab.tabIndex = on ? 0 : -1;
    if (on && focus) tab.focus();
  });
  $("drawer").querySelectorAll("[role=tabpanel]").forEach((panel) => { panel.hidden = panel.dataset.tab !== key; });
}

// Left and Right move along the tabs, Home and End go to either end, as a tab list does.
function tabKeys(e) {
  const keys = DRAWER_TABS.map(([key]) => key);
  const at = keys.indexOf(drawerTab);
  const to = { ArrowRight: at + 1, ArrowLeft: at - 1, Home: 0, End: keys.length - 1 }[e.key];
  if (to === undefined) return;
  e.preventDefault();
  e.stopPropagation();
  pickDrawerTab(keys[(to + keys.length) % keys.length], true);
}

// The stage's one primary button, Pass beside it on a job not yet sent as Prospects' rows have it, and the rest under More.
function jobActions(job, noteEl) {
  const buttons = actionButtons(job, noteEl);
  const shown = buttons.filter((b, i) => i === 0 || (NOT_SENT.includes(job.status) && b.textContent === "Pass"));
  const rest = [...buttons.filter((b) => !shown.includes(b)), ...fixButtons(job)];
  const more = rest.length ? h("details", { class: "more", "aria-label": "More actions" }, h("summary", { class: "btn" }, "More"),
    h("div", { class: "more-menu" }, rest)) : null;
  return h("div", { class: "stack job-actions" }, noteEl, h("div", { class: "row" }, shown, more),
    h("div", { class: "callout applied-form", hidden: true }),
    h("div", { class: "callout edit-form", hidden: true }),
    // A button's error shows here, beside the buttons, whichever tab is open.
    h("div", { id: "refresh-error" }));
}

// The first time you open a prospect. It's only a marker for the Prospects tab, so a failure is ignored.
function markSeen(id) {
  api(`/api/job/${id}/action`, { action: "seen" }).catch(() => {});
  const job = state.jobs.find((j) => j.id === id);
  if (job) {
    job.seen = true;
    const company = companyNamed(job.company_key);
    if (company && company.unseen && !job.applied_at && !job.posting_closed_at) company.unseen -= 1;
    renderRadar();
    renderCompanies();
    renderRail();
  }
}

// J and K step through the list, T tailors and P passes, as long as you aren't typing in a box.
// Whether single letters are keys: on unless Settings › Dashboard › Single-letter keys is off (#581), as for a screen
// reader, which moves around the page by letters. Ctrl+K, the arrows, Enter and Esc aren't letters, so they stay.
const letterKeys = () => !state || state.letter_keys !== false;

function drawerKeys(e) {
  if (!letterKeys() || !openJobId || keysForList(e) || e.ctrlKey || e.metaKey || e.altKey || /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName)) return;
  const key = e.key.toLowerCase();
  const at = nav.indexOf(openJobId);
  if ((key === "j" || key === "k") && at >= 0) {
    const to = nav[at + (key === "j" ? 1 : -1)];
    if (to !== undefined) openJob(to);
    e.preventDefault();
    return;
  }
  if ((key !== "p" && key !== "t") || e.repeat) return;
  const job = state.jobs.find((j) => j.id === openJobId);
  // Only before anything is written: a ready draft is passed on with the button, never a stray key.
  if (!job || !["new", "shortlisted", "needs_fix"].includes(job.status)) return;
  // T stands for a button, and the first in line has none.
  if (key === "t" && job.status === "shortlisted" && firstInLine(job)) return;
  e.preventDefault();
  triage(job, key === "p" ? "pass" : "tailor_next", true);
}

// With no panel open, J and K move down and up the list on show: To do's items, the board's cards, or the rows of
// Prospects and Closed. Enter then opens the one you're on, as a click would.
const LIST_ITEMS = {
  todo: "#orders button.order",
  pipeline: "#board .card",
  stage: "#stage-page .stage-open",
  radar: "#view-radar :is(tr[data-id] .linkish, .map-town-row, .map-side .map-jobs .linkish)",
  companies: "#company-list .company-row",
  archive: "#view-archive tr[data-id] .linkish",
};

// With the panel pinned beside the list, a key pressed outside the panel is the list's, not the panel's.
const keysForList = (e) => !openJobId || (PINNED.matches && !$("drawer").contains(e.target));

function listKeys(e) {
  const key = e.key.toLowerCase();
  if ((key !== "j" && key !== "k") || !letterKeys() || !keysForList(e) || e.ctrlKey || e.metaKey || e.altKey || /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName)) return false;
  const view = document.querySelector(".view:not([hidden])");
  const selector = view && LIST_ITEMS[view.id.replace("view-", "")];
  if (!selector) return false;
  // Only what can be seen: a folded group's items are skipped. Chromium lays out a closed <details> fold's content
  // without showing it, so offsetParent alone would count it.
  const items = [...document.querySelectorAll(selector)].filter((el) => (el.checkVisibility ? el.checkVisibility() : el.offsetParent !== null));
  if (!items.length) return false;
  const at = items.indexOf(document.activeElement);
  const to = at < 0 ? (key === "j" ? 0 : items.length - 1) : Math.min(Math.max(at + (key === "j" ? 1 : -1), 0), items.length - 1);
  e.preventDefault();
  items[to].focus();
  items[to].scrollIntoView({ block: "nearest" });
  return true;
}

// ---- Go to ----
// Ctrl+K, or ⌘K on a Mac, opens a box that finds a job, a view, a section of Profile, a setting, a page of the guide or
// one of the top bar's actions by a few letters of its name, and goes there.

const ON_MAC = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent);
const PALETTE_SHOWN = 40;
let paletteHits = [];
let paletteAt = 0;

const statusName = (status) => {
  const column = COLUMNS.find((c) => c.statuses.includes(status));
  if (column) return column.title;
  return status === "new" ? "Prospect" : capitalized(String(status || "").replaceAll("_", " "));
};
const LEFT_OUT = "Left out by your filters";
const jobStatus = (job) => (job.left_out ? LEFT_OUT : statusName(job.status));

// What an event in a job's timeline was, in words: the server sends each with its label, from words.EVENT_NAMES.
// When an entry of the timeline was: its day, and its time where that day has others, so a run's tries aren't read as part
// of a later rewrite (#611). An application recorded for a day given without a time is stamped noon UTC (tracking.py).
const DAY_ONLY = /T12:00:00\+00:00$/;
// A time read here says nothing on a day that's another one here, as the day you applied can be on a trip.
function eventWhen(e, day, dayCounts) {
  if (DAY_ONLY.test(e.ts) || day !== shortDate(e.ts) || dayCounts.get(day) < 2) return day;
  return `${day}, ${toDate(e.ts).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" })}`;
}

const eventName = (e) => e.label || capitalized(String(e.kind || "").replaceAll("_", " "));

// Everything the box can go to. A button the top bar can't press now, such as a run that's going, is left out.
function paletteEntries() {
  const entries = tabs.map((tab) => ({ kind: "View", label: tab.querySelector(".rail-label").textContent, go: () => showTab(decodeURIComponent(tabTarget(tab))) }));
  state.funnel.filter((f) => f.stage !== "Prospects").forEach((f, index) => entries.push({
    kind: "View", label: f.stage, where: `Pipeline, ${plural(f.count, "job")}`, go: () => showTab(`pipeline/${COLUMNS[index].slug}`) }));
  for (const p of state.places || []) {
    const guide = p.tab.startsWith("help/");
    entries.push({ kind: p.panel ? "Setting" : guide ? "Guide" : "Section", label: p.label, where: p.where, also: p.also,
      go: p.panel ? () => openSetting(p.tab, p.label) : guide ? () => { window.location.hash = `#${p.tab}`; } : () => showTab(p.tab) });
  }
  entries.push({ kind: "Section", label: "Where your prospects are best", where: "Prospects, Outlook", also: "heat map outlook pay by state moving relocate", go: () => { showTab("radar"); prospectView(ON_OUTLOOK); } });
  entries.push({ kind: "Section", label: "Map of your prospects", where: "Prospects, Map", also: "job locations", go: () => { showTab("radar"); prospectView("map"); } });
  if (state.sized_map) entries.push({ kind: "Section", label: "Map sized by jobs", where: "Prospects, Map", also: "industry stretched experiment", go: () => { showTab("radar"); mapView = MAP_SIZED; prospectView("map"); } });
  const actions = [["add-open"], ["run-sweep", "Reads the job boards and checks mail"], ["run-claude", "Judges new postings and tailors the best"],
    ["update-open"], ["setup-open"]];
  for (const [id, where] of actions) {
    const button = $(id);
    if (button && !button.hidden && !button.disabled) entries.push({ kind: "Action", label: button.textContent.trim(), where, go: () => button.click() });
  }
  entries.push({ kind: "Action", label: "Keys", where: letterKeys() ? "Or press ?" : "Help, what each key does", go: openKeys });
  entries.push({ kind: "Section", label: "Claude usage", where: "Sources, what Pyrite's Claude calls have used", go: openUsage });
  entries.push({ kind: "Action", label: "Search prospects", where: letterKeys() ? "Or press /" : "Prospects, its search box", go: () => { showTab("radar"); $("radar-search").focus(); } });
  (state.companies || []).forEach((c) => entries.push({ kind: "Company", label: c.name, where: `Companies, ${plural(c.jobs, "job")}`, go: () => companyGo(c.key) }));
  // The furthest along first, then prospects and the closed ones, each by Priority, so a short search lands on the one
  // you mean (#884).
  const along = (job) => (job.status === "new" ? -1 : ACTIVE.includes(job.status) ? COLUMNS.findIndex((c) => c.statuses.includes(job.status)) : -2);
  [...state.jobs].sort((a, b) => along(b) - along(a) || (b.rank || 0) - (a.rank || 0)).forEach((job) => entries.push({
    kind: "Job", label: `${job.company}: ${job.title}`, where: jobStatus(job), also: `${job.status} ${job.location || ""}`,
    job: job.id, go: () => openJob(job.id) }));
  return entries;
}

// Every word typed has to start a word of the entry's name or where it is, in any order: for a job, that's its stage,
// its status and its place. One that starts the name itself counts for most. With nothing typed, the views and
// actions show, and the rest waits for a search.
function paletteMatch(entries, query) {
  const words = searchText(query).split(/\s+/).filter(Boolean);
  if (!words.length) return entries.filter((e) => e.kind === "View" || e.kind === "Action");
  const order = { View: 0, Section: 1, Action: 2, Company: 3, Setting: 4, Guide: 5, Job: 6 };
  const scored = [];
  entries.forEach((entry, index) => {
    const name = searchText(entry.label);
    const starts = searchText(` ${name} ${entry.where || ""} ${entry.also || ""}`).replace(/[^\p{L}\p{N}\s]+/gu, " ");
    if (!words.every((w) => starts.includes(` ${w}`) || name.includes(w))) return;
    const points = (name.startsWith(words[0]) ? 4 : 0) + words.filter((w) => ` ${name}`.includes(` ${w}`)).length;
    scored.push({ entry, points, index });
  });
  scored.sort((a, b) => b.points - a.points || order[a.entry.kind] - order[b.entry.kind] || a.index - b.index);
  return scored.map((s) => s.entry);
}

function renderPalette() {
  const query = $("palette-input").value;
  paletteHits = paletteMatch(paletteEntries(), query).slice(0, PALETTE_SHOWN);
  paletteAt = Math.min(paletteAt, Math.max(paletteHits.length - 1, 0));
  fill($("palette-list"), paletteHits.length ? paletteHits.map((entry, index) => h("li", {
    id: `palette-${index}`, role: "option", class: "palette-hit", "aria-selected": String(index === paletteAt), "data-index": String(index),
    onclick: () => paletteGo(index) },
  h("span", { class: `palette-kind kind-${entry.kind.toLowerCase()}` }, entry.kind),
  h("span", { class: "palette-label" }, entry.label),
  entry.where ? h("span", { class: "palette-where" }, entry.where) : null))
    : h("li", { class: "palette-none" }, `Nothing goes by “${query.trim()}”.`));
  markPalette();
}

function markPalette() {
  $("palette-list").querySelectorAll(".palette-hit").forEach((li, index) => li.setAttribute("aria-selected", String(index === paletteAt)));
  const active = $(`palette-${paletteAt}`);
  if (active) {
    $("palette-input").setAttribute("aria-activedescendant", active.id);
    active.scrollIntoView({ block: "nearest" });
  } else $("palette-input").removeAttribute("aria-activedescendant");
}

function openPalette() {
  if (!state || document.querySelector("dialog[open]")) return;
  paletteAt = 0;
  $("palette-input").value = "";
  renderPalette();
  $("palette").showModal();
  $("palette-input").focus();
}

function paletteGo(index) {
  const entry = paletteHits[index];
  if (!entry) return;
  $("palette").close();
  // A view or an action belongs to the page behind the job panel, so the panel closes first. A job opens in it.
  if (openJobId && !entry.job) closeDrawer();
  const had = document.activeElement;
  const at = tabAddress();
  entry.go();
  // A page, a section or the guide opens on its title, unless it put focus somewhere itself (#732), or you chose to stay
  // with what you're typing.
  const stayed = tabAddress() === at && (profilePending || profileTyping());
  if (["View", "Section", "Guide", "Company"].includes(entry.kind) && document.activeElement === had && !stayed) focusOnTitle();
}

// What the job panel covers while it's open.
function pageBehind() {
  return [$("skip"), document.querySelector(".rail"), document.querySelector(".topbar"), document.querySelector("main")].filter(Boolean);
}

function closeDrawer() {
  roundAsked = null;
  panelAsked += 1;
  openJobId = null;
  replyOpened = null;
  focusOnOpen = null;
  $("drawer").hidden = true;
  placeDrawer();
  markOpenJob();
  // Back to the tab's own address, as it was before the panel opened.
  if (/^#job-\d+$/.test(location.hash)) addressPut(hashBeforeJob, history.state);
  hashBeforeJob = "";
  // Back to what opened it, or to the job where it is now (focus.js).
  focusKeep();
}

// ---- Help ----
// The guide in docs/, served by the dashboard from the code it runs, so it matches that code and works offline. The
// address names the page and a heading on it, as #help/prospects/adding-companies. A link from one page to another, or
// to a heading, stays in Help. One to a file outside docs/, such as the project README, is left as text.

let helpIndex = null;  // What /api/help said: the pages, and the version running.
let helpOnShow = null;  // The page drawn, as /api/help/<name> sent it.
let helpAt = "";  // The page and heading on show, for coming back to Help.

// Where the guide's own files are on GitHub, for a link out of docs/ such as the project README.
const GUIDE_ON_GITHUB = "https://github.com/3DTHNeal/pyrite/blob/main/";

function helpLink(href, from) {
  const [file, heading] = String(href).split("#");
  if (!file) return heading ? `#help/${from}/${heading}` : null;
  const name = (file.match(/^(?:\.\/)?([a-z0-9-]+|README)\.md$/) || [])[1];
  if (name) return `#help/${name}${heading ? `/${heading}` : ""}`;
  // Out of docs/, to a file of the repository: one ../ at most, and no scheme, so it stays on GitHub.
  const out = file.match(/^\.\.\/([\w./-]+)$/);
  return out && !out[1].split("/").includes("..") ? `${GUIDE_ON_GITHUB}${out[1]}${heading ? `#${heading}` : ""}` : null;
}

// Whether this copy can update itself, as the update check last said, and why not.
function helpUpdates() {
  const info = updateInfo;
  if (!info) return null;
  const said = info.demo ? "The demo doesn't ask GitHub for a newer Pyrite." : info.off ? "Checking GitHub for updates is off, under Settings › Dashboard."
    : info.error ? `Pyrite can't check for updates. ${info.error}`
      : info.available && info.why_not ? `A newer Pyrite is on GitHub, but it can't be brought in from here yet. ${info.why_not}`
        : info.available ? "A newer Pyrite is on GitHub: Update available, at the top, brings it in."
        : "This is the newest Pyrite on GitHub.";
  return h("p", { class: `help-updates${info.error ? " fix" : " muted"}` }, withCode(said));
}

function helpAbout(about) {
  const commit = about.commit ? ` · commit ${about.commit}` : "";
  return [
    h("p", { class: "muted" }, `Pyrite ${about.version}${commit}`),
    helpUpdates(),
    about.latest ? h("details", { class: "help-latest" }, h("summary", {}, `What came in ${about.latest.heading}`),
      h("div", { class: "prose markdown" }, markdown(about.latest.text, { below: 1 }))) : null,
  ];
}

function drawHelpPages() {
  const pages = helpIndex ? helpIndex.pages : [];
  // On a narrow window the pages are one box, as Profile's sections are, so the page itself isn't below them all (#658).
  // The box is made once and kept, since an arrow key in it changes the page, and the next one goes on from there (#683).
  let box = document.querySelector(".help-pages-box");
  if (!box) {
    box = h("select", { class: "help-pages-box", "aria-label": "Page" }, pages.map((p) => h("option", { value: p.name }, p.title)));
    box.addEventListener("change", () => showTab(`help/${box.value}`));
  }
  if (helpOnShow) box.value = helpOnShow.name;
  document.querySelectorAll("#help-pages a").forEach((a) => a.remove());
  if (!pages.length) fill($("help-pages"));
  else if (!box.isConnected) fill($("help-pages"), box);
  $("help-pages").append(...pages.map((p) => h("a", { href: `#help/${p.name}`,
    ...(helpOnShow && helpOnShow.name === p.name ? { "aria-current": "page" } : {}) }, p.title)));
  fill($("help-about"), helpIndex ? helpAbout(helpIndex) : []);
}

// The page chosen starts at its top, or at the heading asked for, with focus there if you chose it on Help itself: not
// from the rail, whose button keeps it, not from the box of pages right above it, and not as the dashboard loads.
function helpScroll(heading) {
  const target = heading && $("help-page").querySelector(`[data-heading="${CSS.escape(heading)}"]`);
  if (target) target.scrollIntoView({ block: "start" });
  else window.scrollTo(0, 0);
  const title = target || $("help-page").querySelector("h1");
  if (document.activeElement && document.activeElement.matches(".help-pages-box")) return;
  // What had focus may have gone with the panel or the view you came from, though the browser still names it (#704).
  const lost = focusLost() || !focusShown(document.activeElement);
  if (title && focusPlace && (lost || $("view-help").contains(document.activeElement))) focusPut(title);
}

let helpAsked = 0;  // Which page was asked for last, so a slower answer for an earlier one isn't drawn over it.

async function helpShow(at) {
  const [asked, heading = ""] = String(at || "").split("/");
  const name = asked || "README";
  helpAt = heading ? `${name}/${heading}` : name;
  const mine = ++helpAsked;
  try {
    if (!helpIndex) {
      helpIndex = await api("/api/help");
      drawHelpPages();
    }
    if (!helpOnShow || helpOnShow.name !== name) {
      const page = await api(`/api/help/${encodeURIComponent(name)}`);
      if (mine !== helpAsked) return helpAt;
      helpOnShow = page;
      fill($("help-page"), markdown(helpOnShow.text, { below: 0, link: (href) => helpLink(href, name) }));
      drawHelpPages();
    }
    helpScroll(heading);
  } catch (err) {
    if (mine !== helpAsked) return helpAt;
    helpOnShow = null;
    fill($("help-page"), h("p", { class: "muted" }, helpIndex && helpIndex.pages.length
      ? `The guide has no page called ${name}.` : "This copy of Pyrite has no docs folder, so the guide can't be shown. "
        + "It's on GitHub too, in the docs folder of github.com/3DTHNeal/pyrite."));
    drawHelpPages();
  }
  return helpAt;
}

// ? lists the keys, from the guide's own table of them, so the two can't disagree.
async function openKeys() {
  if (document.querySelector("dialog[open]")) return;
  fill($("keys-list"), h("p", { class: "muted" }, "Loading…"));
  $("keys-dialog").showModal();
  try {
    const page = await api("/api/help/dashboard");
    const part = (page.text.match(/^## Keys\s*$([\s\S]*?)(?=^## |(?![\s\S]))/m) || [])[1];
    fill($("keys-list"), part ? markdown(part, { below: 1, link: (href) => helpLink(href, "dashboard") })
      : h("p", { class: "muted" }, "The guide's list of keys isn't in this copy of Pyrite."));
  } catch (err) {
    fill($("keys-list"), h("p", { class: "muted" }, "The guide's list of keys isn't in this copy of Pyrite."));
  }
}

// The address Help's page will have, at once, while it loads.
function helpSection(at) {
  helpShow(at);
  return helpAt;
}

// ---- Wiring ----

// An address's word as a name to match: "Work search", "work_search" and "WORK-SEARCH" all read "work-search".
const addressWord = (text) => String(text || "").trim().toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");

// The one of `places`, each { id, label }, that an address names: by its id or its label, or by a word its label starts
// with or holds when only one place's does, as #prospects finds Prospects, #settings/daily finds Daily run and
// #profile/name finds Name and contact. Null when none does, or several do.
function addressMatch(word, places) {
  const key = addressWord(word);
  if (!key) return null;
  const exact = places.find((p) => addressWord(p.id) === key || addressWord(p.label) === key);
  if (exact) return exact;
  const some = places.filter((p) => addressWord(p.label).startsWith(key) || addressWord(p.label).split("-").includes(key));
  return some.length === 1 ? some[0] : null;
}

// Once a section is looked up, which for Profile and Settings waits for their data, the address names it as it's
// called, so a reload or a bookmark comes back to it.
function addressSettle(tab, section) {
  if (openJobId || !tabs.some((t) => t.dataset.tab === tab && t.getAttribute("aria-current") === "page")) return;
  // An address already on another view or section is a move the page hasn't followed yet, which this would undo.
  if (location.hash.slice(1).split("/")[0] !== tab || location.hash !== addressAt) return;
  addressPut(`#${tab}${section ? `/${section}` : ""}`);
}

// Puts `hash` in the address, or none, in place of what's there. `step` is what companies.js keeps with a step of its own.
function addressPut(hash, step = null) {
  if (location.hash !== hash) history.replaceState(step, "", hash || location.pathname + location.search);
  addressAt = location.hash;
  addressStep = history.state;
}

// An address that named something the page doesn't have says so, rather than showing something else without a word.
function addressMissed(word, shown) {
  toast(`There's nothing called “${word}” here, so this is ${shown}.`);
}

// The views are named in the rail. Each is still called a tab in the code and the address, as it was.
const tabs = [...document.querySelectorAll(".rail-nav button[data-tab]")];

// The tab you're on is in the address, so a reload or a bookmark comes back to it. On the Profile and Settings tabs
// so is the section, as #profile/achievements or #settings/mail, and a stage's own page is under Pipeline, as
// #pipeline/ready.
function showTab(name, focus = false) {
  // The Facts tab is now Advanced: edit as text, under Achievements, so an old link or bookmark opens it there.
  if (String(name || "").split("/")[0] === "facts") name = "profile/achievements";
  const [base, ...rest] = String(name || "").split("/");
  const named = tabs.find((t) => t.dataset.tab === base) || addressMatch(base, tabs.map((t) => ({ id: t.dataset.tab,
    label: t.querySelector(".rail-label").textContent, tab: t })))?.tab;
  const tab = named || tabs[0];
  if (base && !named) addressMissed(base, `the ${tab.querySelector(".rail-label").textContent} view`);
  const stage = tab.dataset.tab === "pipeline" && stageColumn(rest.join("/")) ? rest.join("/") : "";
  if (tab.dataset.tab === "pipeline" && rest.join("/") && !stage) addressMissed(rest.join("/"), "the Pipeline board");
  const view = stage ? "stage" : tab.dataset.tab;
  // On a stage's page, the rail marks that stage as the page, and Pipeline as the part of the dashboard it's in, which
  // is all a narrow screen's strip of views can show.
  tabs.forEach((b) => {
    if (b === tab) b.setAttribute("aria-current", stage ? "true" : "page");
    else b.removeAttribute("aria-current");
  });
  document.querySelectorAll(".rail-stage").forEach((b) => {
    if (stage && b.dataset.stage === stage) b.setAttribute("aria-current", "page");
    else b.removeAttribute("aria-current");
  });
  // A new view starts at its top, as a new page would, and so does another stage's page.
  const arriving = Boolean(document.querySelector(`#view-${view}[hidden]`)) || (stage && stage !== stageAt);
  if (arriving) window.scrollTo(0, 0);
  document.querySelectorAll(".view").forEach((el) => { el.hidden = el.id !== `view-${view}`; });
  if (focus) tab.focus();
  const section = tab.dataset.tab === "profile" ? profileShow(rest.join("/"))
    : tab.dataset.tab === "settings" ? settingsShow(rest.join("/"))
      : tab.dataset.tab === "pipeline" ? stageShow(stage)
        : tab.dataset.tab === "companies" ? companiesShow(rest.join("/"), arriving)
          : tab.dataset.tab === "help" ? helpSection(rest.join("/")) : "";
  const hash = tab === tabs[0] ? "" : `#${tab.dataset.tab}${section ? `/${section}` : ""}`;
  // While a job's panel is open the address is the job's, and the tab's waits for the panel to close.
  if (openJobId) hashBeforeJob = hash;
  else addressPut(hash);
  // Settings loads when you come to it, not on each move between its sections, and never over edits you haven't saved.
  if (tab.dataset.tab === "settings" && !dirtyParts.size && (arriving || !settings)) loadSettings();
  renderTitle();
  if (tab.dataset.tab === "industries") loadIndustries();
  if (tab.dataset.tab === "worksearch") loadWorkSearch();
  if (tab.dataset.tab === "radar") outlookOpened();
}

// Coming back to the Profile or Settings tab returns to the section you left it on.
const tabTarget = (tab) => {
  const company = companyNamed(companyAt);
  const at = { profile: profileAt, settings: settingsAt, help: helpAt, companies: company && encodeURIComponent(companyWord(company)) }[tab.dataset.tab];
  return at ? `${tab.dataset.tab}/${at}` : tab.dataset.tab;
};

// The address of the tab on show, as showTab writes it, for when a job's panel closes over it.
function tabAddress() {
  if (stageOnShow()) return `#pipeline/${stageOnShow()}`;
  const tab = tabs.find((t) => t.getAttribute("aria-current") === "page") || tabs[0];
  return tab === tabs[0] ? "" : `#${tabTarget(tab)}`;
}
tabs.forEach((tab) => tab.addEventListener("click", () => showTab(decodeURIComponent(tabTarget(tab)))));
// The arrow keys move up and down the rail, or along it where a narrow screen lays it across the top.
document.querySelector(".rail-nav").addEventListener("keydown", (e) => {
  // A view switched off, such as Work search, is hidden and skipped.
  const shown = tabs.filter((tab) => !tab.hidden);
  const at = shown.indexOf(document.activeElement);
  if (at < 0) return;
  const to = { ArrowDown: at + 1, ArrowRight: at + 1, ArrowUp: at - 1, ArrowLeft: at - 1, Home: 0, End: shown.length - 1 }[e.key];
  if (to === undefined) return;
  e.preventDefault();
  shown[(to + shown.length) % shown.length].focus();
});
$("status").addEventListener("click", () => toggleStatus());
// Past the rail and the top bar to the view on show. A button, since the address is what names the view.
$("skip").addEventListener("click", () => { const heading = focusHeading(focusScope(null)); if (heading) focusPut(heading); });
// The status details close on Escape or a click anywhere else, as a menu would.
document.addEventListener("click", (e) => { if (!$("status-pop").hidden && !e.target.closest(".status-wrap")) toggleStatus(false); });
// #job-56 opens job 56's panel over the tab you're on. Anything else is a tab.
const jobInAddress = () => Number((location.hash.match(/^#job-(\d+)$/) || [])[1]) || null;

// What the address names after its #. Typed in the address bar, "#Work search" arrives as "#Work%20search".
function addressNamed() {
  const named = location.hash.slice(1);
  try {
    return decodeURIComponent(named);
  } catch {
    return named;  // A stray % that isn't an escape: taken as it is.
  }
}

async function followAddress() {
  const id = jobInAddress();
  if (!id) {
    // A link out of a job's panel lands on what it names, though closing the panel gave focus back to what opened it
    // (#727). Going back to the page the panel was over leaves it there.
    const from = openJobId ? tabAddress() : null;
    panelAsked += 1;
    if (openJobId) closeDrawer();
    showTab(addressNamed());
    if (from !== null && tabAddress() !== from) focusOnTitle();
  } else if (id !== openJobId) {
    const opened = await openJob(id);
    if (opened || opened === undefined) return;
    showTab("");  // No such job, so the address goes back to the first tab rather than naming it.
    if (opened === null) toast(`There's no job ${id} here, so this is the ${tabs[0].querySelector(".rail-label").textContent} view.`);
  }
}

window.addEventListener("hashchange", followAddress);
window.addEventListener("beforeunload", (e) => { if (unsavedWork()) e.preventDefault(); });
$("radar-search").addEventListener("input", renderRadar);
["company-search", "company-sent"].forEach((id) => $(id).addEventListener("input", companiesNarrowed));
$("company-sort").addEventListener("input", renderCompanies);
$("company-add").addEventListener("click", companyAddForm);
["archive-search", "archive-outcome"].forEach((id) => $(id).addEventListener("input", renderArchive));
RADAR_FILTERS.forEach((id) => $(id).addEventListener("input", () => { radarKeep({ [id]: $(id).value }); renderRadar(); }));
GROUP_LIMITS.forEach((id) => $(id).addEventListener("input", () => limitTyped(id)));
$("radar-group").addEventListener("input", () => pickGroup($("radar-group").value));
$("radar-close").addEventListener("change", () => setCloseOnly($("radar-close").checked));
document.querySelectorAll("#radar-views button").forEach((button) => button.addEventListener("click", () => prospectView(button.dataset.prospects)));
$("radar-limits-clear").addEventListener("click", clearRadarLimits);
placeRadarFilters();
radarNarrow.addEventListener("change", () => { placeRadarFilters(); if (state) renderRadar(); });
// Fitted again when its frame changes width: the window resized, or the view shown after being hidden. A change of
// height alone, such as a fold making rows taller, needs nothing.
let radarFrameWidth = 0;
new ResizeObserver(([entry]) => {
  if (entry.contentRect.width === radarFrameWidth) return;
  radarFrameWidth = entry.contentRect.width;
  fitRadar();
}).observe($("radar").parentElement);
// The map is drawn to the room it has, so it's drawn anew once that changes, and once its view is shown after being hidden.
let mapFrameWidth = 0;
new ResizeObserver(([entry]) => {
  const width = Math.round(entry.contentRect.width);
  if (width === mapFrameWidth) return;
  mapFrameWidth = width;
  if (width && state) requestAnimationFrame(renderRadar);
}).observe($("radar-map"));
$("scrim").addEventListener("click", closeDrawer);
// The More menu closes on a click anywhere else, as a menu does.
document.addEventListener("click", (e) => {
  const menu = document.querySelector("#drawer details.more[open]");
  if (menu && !menu.contains(e.target)) menu.open = false;
});
document.addEventListener("keydown", (e) => {
  // Go to opens from anywhere, a box you're typing in included, but never over another dialog.
  if ((ON_MAC ? e.metaKey : e.ctrlKey) && !e.altKey && !e.shiftKey && e.key.toLowerCase() === "k") {
    e.preventDefault();
    if ($("palette").open) $("palette").close();
    else openPalette();
    return;
  }
  // A dialog on top handles its own keys, Escape included.
  if (document.querySelector("dialog[open]")) return;
  if (listKeys(e)) return;
  const menu = document.querySelector("#drawer details.more[open]");
  if (e.key === "Escape" && menu) {
    menu.open = false;
    menu.querySelector("summary").focus();
  } else if (e.key === "Escape" && openJobId && !editsText(e.target)) closeDrawer();
  else if (e.key === "Escape" && !$("status-pop").hidden) {
    toggleStatus(false);
    $("status").focus();
  } else if (e.key === "?" && letterKeys() && !e.ctrlKey && !e.metaKey && !e.altKey && !/^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName)) {
    e.preventDefault();
    openKeys();
  } else if (e.key === "/" && letterKeys() && !openJobId && !e.ctrlKey && !e.metaKey && !e.altKey && !/^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName)) {
    e.preventDefault();
    showTab("radar");
    $("radar-search").focus();
    $("radar-search").select();
  } else drawerKeys(e);
});

$("palette-open").addEventListener("click", openPalette);
$("keys-close").addEventListener("click", () => $("keys-dialog").close());
$("help-keys").addEventListener("click", openKeys);
$("palette-keys").textContent = ON_MAC ? "⌘K" : "Ctrl K";
$("palette-open").title = `Find a job, a view or an action by name. ${ON_MAC ? "⌘K" : "Ctrl+K"} from anywhere`;
$("palette-open").setAttribute("aria-keyshortcuts", ON_MAC ? "Meta+K" : "Control+K");
$("palette-input").addEventListener("input", () => { paletteAt = 0; renderPalette(); });
$("palette-input").addEventListener("keydown", (e) => {
  const step = { ArrowDown: 1, ArrowUp: -1 }[e.key];
  if (step && paletteHits.length) {
    e.preventDefault();
    paletteAt = (paletteAt + step + paletteHits.length) % paletteHits.length;
    markPalette();
  } else if (e.key === "Enter") {
    e.preventDefault();
    paletteGo(paletteAt);
  }
});
// The pointer chooses as the arrow keys do.
$("palette-list").addEventListener("mousemove", (e) => {
  const hit = e.target.closest(".palette-hit");
  if (!hit || Number(hit.dataset.index) === paletteAt) return;
  paletteAt = Number(hit.dataset.index);
  markPalette();
});
// A click outside the box closes it, as Escape does. Either way, focus goes back where it was (focus.js).
$("palette").addEventListener("click", (e) => { if (e.target === $("palette")) $("palette").close(); });

$("run-sweep").addEventListener("click", () => startRun("sweep"));
$("run-claude").addEventListener("click", () => startRun("claude"));
$("add-open").addEventListener("click", () => { $("add-error").textContent = ""; forgetSameRole(); $("add-dialog").showModal(); });
$("add-cancel").addEventListener("click", () => $("add-dialog").close());

// A link put in the Add a posting form is read for the posting it leads to. Only boxes still empty are filled, so
// nothing typed is replaced, and a link that can't be read just says so: the posting can still be added by hand. What an
// earlier link filled in and nobody changed is that posting's, so another link empties it first, whatever it gives.
const ADD_FILLS = ["company", "title", "location", "description"];
const listed = (names) => (names.length < 3 ? names.join(" and ") : `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`);
let addReads = 0;  // Counts the reads asked for, so an answer to an earlier link is dropped.
let addLinkRead = "";  // The link last read, so leaving the box doesn't read it again.
let addFilled = {};  // What a link filled in, by box, as the box has it.

async function readAddLink() {
  const url = $("add-url").value.trim();
  if (!/^https?:\/\/\S+$/i.test(url) || url === addLinkRead) return;
  addLinkRead = url;
  const mine = ++addReads;
  const note = $("add-read");
  note.textContent = "Reading the posting at that link…";
  for (const [name, value] of Object.entries(addFilled)) {
    if ($(`add-${name}`).value === value) $(`add-${name}`).value = "";
  }
  addFilled = {};
  try {
    const found = await api("/api/jobs/read", { url });
    if (mine !== addReads) return;
    const filled = ADD_FILLS.filter((name) => {
      const box = $(`add-${name}`);
      if (box.value.trim() || !found[name]) return false;
      box.value = found[name];
      addFilled[name] = box.value;
      return true;
    });
    const missing = ["company", "title"].filter((name) => !$(`add-${name}`).value.trim());
    note.textContent = (filled.length
      ? `Filled in the ${listed(filled)} from the link. Check ${filled.length === 1 ? "it" : "them"} before adding.`
      : "Read the link, and it had nothing for the boxes still empty.")
      + (missing.length ? ` The page doesn't name the ${listed(missing)}, so type ${missing.length === 1 ? "it" : "them"} in.` : "");
  } catch (err) {
    if (mine === addReads) note.textContent = err.message;
  }
}

function forgetAddLink() {
  addReads += 1;
  addLinkRead = "";
  $("add-read").textContent = "";
}

// A posting with the company and title of a job already tracked, or its link, isn't added until you say so: it may be the
// same job, which would be tailored and sent twice, or another opening. The yes holds for that company, title and link.
let addAnyway = false;

function askSameRole(same) {
  const box = $("add-same");
  fill(box,
    h("p", {}, `You already have ${same.company}: ${same.title}${same.at_link ? " at this link" : ""}, as job ${same.id} (${statusName(same.status)}). `
      + (same.at_link ? "This may be the same job under another name, or another opening on the same page."
        : "This may be the same job at another link, or another opening, such as one in another place.")),
    h("div", { class: "row" },
      h("button", { class: "btn", type: "button", onclick: async () => {
        $("add-form").reset();
        $("add-dialog").close();
        await openJob(same.id);
      } }, "Open it"),
      h("button", { class: "btn primary", type: "button", onclick: () => { addAnyway = true; $("add-form").requestSubmit(); } },
        "Add it anyway")));
  box.hidden = false;
  box.scrollIntoView({ block: "nearest" }); // On a phone it opens under the foot of the form.
}

function forgetSameRole() {
  addAnyway = false;
  $("add-same").hidden = true;
  fill($("add-same"));
}

$("add-form").addEventListener("reset", forgetSameRole);
// Already applied asks for the day and what came of it, so an application from before Pyrite, or one sent another way,
// goes on record as sent rather than as a prospect to tailor.
function showAppliedPart() {
  $("add-applied-part").hidden = !$("add-applied").checked;
  if (!$("add-applied-on").value) dayDone($("add-applied-on"), true).value = localToday();
  $("add-save").textContent = $("add-applied").checked ? "Add as applied" : "Add";
}
$("add-applied").addEventListener("change", showAppliedPart);
$("add-form").addEventListener("reset", () => setTimeout(showAppliedPart));
$("add-company").addEventListener("input", forgetSameRole);
$("add-title").addEventListener("input", forgetSameRole);
$("add-url").addEventListener("input", forgetSameRole);

$("add-url").addEventListener("change", readAddLink);
// The pasted text isn't in the box until the paste has finished.
$("add-url").addEventListener("paste", () => setTimeout(readAddLink));
$("add-form").addEventListener("reset", () => { forgetAddLink(); addFilled = {}; });
$("add-dialog").addEventListener("close", () => { if (!$("add-url").value.trim()) forgetAddLink(); });
// A form, so Enter in any one-line box adds the posting, and Company and Title are asked for before anything is sent.
$("add-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const field = (name) => $(`add-${name}`).value;
  const save = $("add-save");
  if (save.disabled) return;
  save.disabled = true;
  $("add-error").textContent = "";
  try {
    const applied = $("add-applied").checked;
    const added = await api("/api/jobs", {
      company: field("company"), title: field("title"), url: field("url"), location: field("location"), description: field("description"),
      anyway: addAnyway, applied_on: applied ? field("applied-on") : "", outcome: applied ? field("outcome") : "",
    });
    const { id, existing, status, same, application, was } = added;
    const sent = appliedDay(added);
    if (same) {
      askSameRole(same);
      return;
    }
    $("add-form").reset();
    $("add-dialog").close();
    await refresh();
    await openJob(id);
    // A posting already tracked opens that job rather than adding it again, which would tailor it a second time. Marked
    // as already applied, it's that job's one application, recorded or put back, rather than a second one (#315).
    const undo = async () => { await api(`/api/job/${id}/action`, { action: "undo" }); await openJob(id); };
    if (!existing) return;
    if (application === "recorded") toast(`Already tracked, so it wasn't added again. Its application is recorded on it instead, sent ${shortDate(sent)}.`, undo);
    else if (application === "moved") toast(`Already tracked, with its application sent ${shortDate(sent)}. That's one application, so it's back from ${statusName(was)} to ${statusName(status)} rather than added again.`, undo);
    // The employer's rejection stands, as one application's outcome, rather than going back to Waiting to hear (#371).
    else if (application === "kept" && status === "rejected") toast(`Already tracked, with its application sent ${shortDate(sent)}, and the employer's rejection on record stands, so nothing was added or changed. If the rejection is wrong, change the status here.`);
    else if (application === "kept") toast(`Already tracked (${statusName(status)}), with its application sent ${shortDate(sent)}, so nothing was added or changed.`);
    else toast(`Already tracked (${statusName(status)}), so it wasn't added again. Here it is.`);
  } catch (err) {
    $("add-error").textContent = err.message;
  } finally {
    save.disabled = false;
  }
});

// Update available: shown when GitHub's main has code this copy of Pyrite lacks. The server asks GitHub at most once
// an hour, so asking it often costs nothing. Restart to update: shown instead when Pyrite's code folder has changed
// since the dashboard started, such as by `git pull`, and there's no update to do from here, which would restart it
// anyway. A running dashboard keeps the code and the page it started with.
let updateInfo = null;
const UPDATED = "pyrite-updated";  // What an update said, kept across the reload onto the new code.
const commits = (n) => `${n} commit${n === 1 ? "" : "s"}`;
const restartOnly = (info) => Boolean(info.moved) && !(info.available && !info.why_not);

async function checkUpdate(fresh = false) {
  try {
    updateInfo = await api(`/api/update${fresh ? "?fresh=1" : ""}`);
  } catch (err) {
    return false;  // A check that failed shows nothing, and the next one tries again.
  }
  const button = $("update-open");
  const { moved } = updateInfo;
  button.hidden = !updateInfo.available && !moved;
  button.textContent = restartOnly(updateInfo) ? "Restart to update" : "Update available";
  button.title = restartOnly(updateInfo)
    ? `Pyrite's code folder changed from ${moved.from} to ${moved.to} after the dashboard started, so it still runs ${moved.from}.`
    : updateInfo.available ? `GitHub's main has ${commits(updateInfo.behind)} this copy of Pyrite doesn't.` : "";
  if (helpIndex) drawHelpPages();  // Help's foot says whether this copy can update, and why not.
  renderLacks();
  return true;
}

// Under the status line, and counted there as a problem: an update that couldn't install a package went on without it (#938).
// The page a dashboard is updated from says why. After one that updated by itself, nothing did.
function renderLacks() {
  const said = updateInfo.lacks ? "Pyrite was updated, but a package it needs couldn't be installed. Run `pip install -r tools/requirements.txt`, then restart the dashboard." : "";
  if ($("update-lacks").textContent === said) return;
  fill($("update-lacks"), said ? h("span", { class: "alert" }, said) : null);
  if (state && !keptAt) renderStatus();
}

let updateSwitches = false;  // Whether the update the dialog is offering switches the code folder to main first.
let updateRestarts = false;  // Whether the dialog offers only a restart, onto the code already in the folder.
let updateGoing = false;  // Whether an update has been asked for and the page is still following it.

// The dialog's buttons: `go` names the one that does it, which is hidden when `blocked`, and Check again shows instead.
function updateButtons(go, blocked) {
  $("update-go").hidden = blocked;
  $("update-go").disabled = false;
  $("update-go").textContent = go;
  $("update-recheck").hidden = !blocked;
  $("update-recheck").disabled = false;
  $("update-cancel").disabled = false;
  $("update-cancel").textContent = blocked ? "Close" : "Not now";
  $("update-error").textContent = "";
}

function showRestart(info) {
  const { from, to, why_not: whyNot } = info.moved;
  $("update-title").textContent = "Restart Pyrite";
  $("update-summary").textContent = `Pyrite's code folder changed from ${from} to ${to} after the dashboard started, so the `
    + `dashboard still runs ${from} until it restarts.`;
  $("update-changes").hidden = true;
  // An update that can't be done from here is still worth knowing about, though it isn't this dialog's to do.
  const further = info.available && info.why_not ? ` GitHub's main is ahead of it too. ${info.why_not}` : "";
  $("update-note").textContent = (whyNot || `Restarting runs the code in the folder now. ${updateTouches(info.moved)}`) + further;
  $("update-note").classList.toggle("muted", !whyNot && !further);
  updateButtons("Restart", Boolean(whyNot));
}

// What an update changes in the workspace, by the name the server gives each (update.VERSIONS).
const UPDATE_CHANGES = {
  database: "brings your database up to date, once a copy of it is kept",
  scores: "scores your prospects again",
  drafts: "checks your ready drafts again",
};

function updateTouches(info) {
  const does = (info.workspace || []).map((name) => UPDATE_CHANGES[name]).filter(Boolean);
  if (!does.length) return "Your workspace isn't touched.";
  const last = does.pop();
  return `In your workspace, it ${does.length ? `${does.join(", ")} and ${last}` : last}.`;
}

const NEWS_LINES = 20;  // How much of what's new shows before you ask for the rest.

// What an update brings: the notes written for you, by heading (#803), or what its commits say when it has none.
function whatsNew(info, all = false) {
  if (!(info.notes || []).length) {
    const shown = info.changes.slice(0, NEWS_LINES);
    return [h("ul", {}, shown.map((subject) => h("li", {}, subject)), info.changes.length > shown.length ? h("li", { class: "muted" }, "and more") : null)];
  }
  let room = all ? Infinity : NEWS_LINES;
  const groups = info.notes.map(({ heading, entries }) => {
    const shown = entries.slice(0, room);
    room -= shown.length;
    return shown.length ? [h("h3", {}, heading), h("ul", {}, shown.map((entry) => h("li", { tabindex: "-1" }, entry)))] : null;
  });
  const left = all ? 0 : info.notes.reduce((sum, { entries }) => sum + entries.length, 0) - NEWS_LINES;
  return [groups, left > 0 ? h("button", { class: "linkish", type: "button", onclick: () => {
    fill($("update-changes"), whatsNew(info, true));
    $("update-changes").querySelectorAll("li")[NEWS_LINES].focus();  // The first of those that weren't there.
  } }, `and ${left} more`) : null].flat(Infinity);
}

function showUpdate(info) {
  updateRestarts = restartOnly(info);
  if (updateRestarts) {
    showRestart(info);
    return;
  }
  $("update-title").textContent = "Update Pyrite";
  const span = `${info.current} to ${info.latest}`;
  // Merges aren't listed, so a main that is ahead only by merging what this copy already has lists nothing.
  const listed = Boolean((info.notes || []).length || info.changes.length);
  $("update-summary").textContent = listed
    ? `GitHub's main is ahead of this copy of Pyrite (${span}). What's new:`
    : `GitHub's main is ahead of this copy of Pyrite (${span}), but only by merges of work this copy already has.`;
  // The dialog is drawn again once the code folder has been read. The same update is left as it is, with your place in it.
  if ($("update-changes").dataset.span !== span) fill($("update-changes"), whatsNew(info));
  $("update-changes").dataset.span = span;
  $("update-changes").hidden = !listed;
  const does = "tries the new code on a copy of your database first. If that works, it moves its code forward to match, installs its packages again if they changed, and restarts the dashboard";
  updateSwitches = Boolean(info.switch) && !info.why_not;
  let note = info.why_not || `Pyrite ${does}. ${updateTouches(info)}`;
  if (updateSwitches) {
    note = `Pyrite's code folder ${info.branch ? `is on the branch ${info.branch}` : "isn't on a branch"}, and everything there is already in GitHub's main. `
      + `Pyrite ${does.replace("it moves its code", "it switches the folder to main, moves its code")}. ${info.branch ? `The branch ${info.branch} is kept. ` : ""}${updateTouches(info)}`;
  }
  $("update-note").textContent = note;
  // What stops the update is the one thing to read, so it isn't greyed like the description of a working one.
  $("update-note").classList.toggle("muted", !info.why_not);
  const said = info.why_not ? "" : info.tried || info.cut_off || "";
  updateButtons(said ? "Try again" : updateSwitches ? "Switch to main and update" : "Update and restart", Boolean(info.why_not));
  if (said) $("update-error").textContent = said;
}

// Opening the dialog, and Check again in it, read the code folder again, so neither shows a branch or an edit that has
// since gone. That takes a moment, so the last answer shows at once, with nothing to press until the new one is in.
async function openUpdate() {
  const dialog = $("update-dialog");
  const offered = (info) => info && (info.available || info.moved);
  // After one that didn't work, what matters is whether a fix is out, so GitHub is asked again now.
  const fresh = Boolean((updateInfo && updateInfo.tried) || $("update-error").textContent);
  if (!dialog.open && offered(updateInfo)) {
    showUpdate(updateInfo);
    dialog.showModal();
  }
  $("update-go").disabled = true;
  $("update-recheck").disabled = true;
  const answered = await checkUpdate(fresh);
  const info = updateInfo;
  if (offered(info)) {
    showUpdate(info);
    if (!dialog.open) dialog.showModal();
    if (!answered) {
      // Nothing can be done through a dashboard that isn't answering, so the way on is to check again once it is.
      $("update-error").textContent = "The dashboard didn't answer, so this is what it said last. Check again once it's back.";
      $("update-go").disabled = true;
      $("update-recheck").hidden = false;
    }
    return;
  }
  if (dialog.open) dialog.close();
  if (info) toast(info.error || "Pyrite is up to date.");
}

// After an update, or setup making a workspace, the server stops and a new one starts. The page reloads once the new
// one answers, at `hash` if one is given. `what` says what was done, for when it doesn't come back.
async function waitForRestart(old, what = "The code was updated", hash = "") {
  const until = Date.now() + 60000;
  while (Date.now() < until) {
    await new Promise((resolve) => { setTimeout(resolve, 1000); });
    try {
      const { server } = await api("/api/alive");
      if (server !== old) {
        if (hash) history.replaceState(null, "", hash);
        location.reload();
        return;
      }
    } catch (err) {
      // Down between the old server and the new one.
    }
  }
  throw new Error(`${what}, but the dashboard hasn't come back after a minute. Run \`pyrite open\`, or Pyrite.cmd on Windows, to start it.`);
}

// ---- Setup: making a workspace, while nothing names one ----

const SETUP_LATER = "pyrite-setup-later";
const SETUP_DONE = "pyrite-setup-done";
let setupGoing = false;

function openSetup() {
  const info = state.setup;
  if (!info) return;
  const folder = $("setup-folder");
  if (!folder.value) folder.value = info.suggested;
  $("setup-folder-help").textContent = `Anywhere outside Pyrite's code folder, ${info.code_folder}. A folder that doesn't exist yet is made.`;
  const git = $("setup-git");
  git.disabled = !info.git;
  git.closest("label").title = info.git ? "" : "git isn't installed, or isn't on PATH, so this needs it first.";
  const dialog = $("setup-dialog");
  if (!dialog.open) dialog.showModal();
  if (!$("setup-name").value) $("setup-name").focus();
}

// Opens by itself on the first load, and again on a later one unless you chose to look around first.
function offerSetup() {
  $("setup-open").hidden = !state.setup;
  if (!state.setup || $("setup-dialog").open) return;
  let later = false;
  try { later = sessionStorage.getItem(SETUP_LATER) === "1"; } catch (err) { /* Then it just opens again. */ }
  if (!later) openSetup();
}

function saySetUp() {
  let said = null;
  try {
    said = sessionStorage.getItem(SETUP_DONE);
    sessionStorage.removeItem(SETUP_DONE);
  } catch (err) {
    return;
  }
  if (said) toast(said);
}

$("setup-open").addEventListener("click", openSetup);
$("setup-later").addEventListener("click", () => {
  try { sessionStorage.setItem(SETUP_LATER, "1"); } catch (err) { /* It opens again on the next load, which is fine. */ }
  $("setup-dialog").close();
});
// Escape doesn't close it while the workspace is being made, since the page still has to follow the restart.
$("setup-dialog").addEventListener("cancel", (e) => { if (setupGoing) e.preventDefault(); });
// A folder that's a workspace already, such as one copied from another computer, is offered as it is (#306), until the
// folder in the box is another.
let setupUse = "";
function offerToUse(folder) {
  setupUse = folder;
  $("setup-use").hidden = !folder;
}
$("setup-folder").addEventListener("input", () => offerToUse(""));
$("setup-use").addEventListener("click", () => setUp({ folder: setupUse, use: true }));
$("setup-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const start = document.querySelector("input[name='setup-start']:checked");
  const body = {
    name: $("setup-name").value.trim(),
    folder: $("setup-folder").value.trim(),
    start: start ? start.value : "blank",
    git: $("setup-git").checked && !$("setup-git").disabled,
    // Asked once, here: either answer is written into the new workspace's settings (#566).
    updates: (document.querySelector("input[name='setup-updates']:checked") || {}).value !== "off",
  };
  setUp(body);
});

async function setUp(body) {
  const going = (on) => {
    setupGoing = on;
    for (const id of ["setup-go", "setup-later", "setup-use"]) $(id).disabled = on;
  };
  going(true);
  $("setup-error").textContent = "";
  $("setup-note").textContent = body.use ? "Opening your workspace…" : "Making your workspace…";
  let done;
  try {
    done = await api("/api/setup", body);
  } catch (err) {
    going(false);
    $("setup-note").textContent = "";
    $("setup-error").textContent = err.message;
    offerToUse((err.data && err.data.workspace) || "");
    if (setupUse) $("setup-use").focus();
    return;
  }
  const said = done.used ? `Using your workspace at ${done.folder}.` : `Made your workspace at ${done.folder}.`;
  // The copy kept from the old workspace isn't this one's, so the new one's first load waits for its own.
  dropKept();
  if (!done.restarting) {
    $("setup-note").textContent = `${said} Restart the dashboard to open it.`;
    return;
  }
  $("setup-note").textContent = `${said} Opening it…`;
  try { sessionStorage.setItem(SETUP_DONE, done.used ? said : `${said} The Profile tab lists what's left to set up.`); } catch (err) { /* A nicety. */ }
  try {
    // The Profile tab is where setup goes on: it lists what's left, most important first. One used as it is opens on To do.
    await waitForRestart(done.server, done.used ? "Pyrite uses your workspace now" : "Your workspace was made", done.used ? "#todo" : "#profile");
  } catch (err) {
    setupGoing = false;
    $("setup-error").textContent = err.message;
  }
}

$("update-open").addEventListener("click", openUpdate);
$("update-recheck").addEventListener("click", openUpdate);
$("update-cancel").addEventListener("click", () => $("update-dialog").close());
// Escape doesn't close it while an update is going, since the page still has to follow the restart.
$("update-dialog").addEventListener("cancel", (e) => { if (updateGoing) e.preventDefault(); });
$("update-go").addEventListener("click", async () => {
  updateGoing = true;
  $("update-go").disabled = true;
  $("update-cancel").disabled = true;
  $("update-error").textContent = "";
  const restart = updateRestarts;
  $("update-note").textContent = restart ? "Restarting the dashboard…" : "Trying the new code on a copy of your database, then updating. This can take a minute or two.";
  // Either way the update on offer is over, so the button for it goes and the dialog can be closed.
  const over = (note, error, recheck) => {
    updateGoing = false;
    $("update-note").textContent = note;
    $("update-error").textContent = error;
    $("update-go").hidden = true;
    $("update-recheck").hidden = !recheck;
    $("update-recheck").disabled = false;
    $("update-cancel").disabled = false;
    $("update-cancel").textContent = "Close";
  };
  let done;
  try {
    done = restart ? await api("/api/restart", {}) : await api("/api/update", { switch: updateSwitches });
  } catch (err) {
    // What refused it may have changed what the update would do, so the way on is to check again, not to repeat it.
    // No answer at all is most often a dashboard that has stopped, and then there's nothing to check again until it's back.
    const up = err.status || await api("/api/alive").then(() => true, () => false);
    const unsaid = `The dashboard ${up ? "didn't say" : "stopped before it said"} how the ${restart ? "restart" : "update"} went.`;
    over("", err.status ? err.message : up ? `${unsaid} Check again to see.`
      : `${unsaid} Run \`pyrite open\`, or Pyrite.cmd on Windows, to start it, then look here again.`, Boolean(up));
    return;
  }
  if (restart && !done.restarting) {
    over("This dashboard can't restart itself, so stop it and start it again to run the new code.", "", false);
    return;
  }
  const moved = done.switched ? "Pyrite's code folder was switched to main, and updated" : "Pyrite was updated";
  const said = restart ? `The dashboard restarted on ${done.to}, the code in Pyrite's folder.`
    : `${moved} from ${done.from} to ${done.to}.${done.packages ? ` ${done.packages}` : ""}`;
  if (!done.restarting) {
    over(`${said} Restart the dashboard to run the new code.`, "", false);
    return;
  }
  if (!restart) $("update-note").textContent = `${said} Restarting the dashboard…`;
  try { sessionStorage.setItem(UPDATED, said); } catch (err) { /* The toast after the reload is a nicety. */ }
  try {
    await waitForRestart(done.server, restart ? "The dashboard stopped to restart" : undefined);
  } catch (err) {
    // The dashboard has stopped and no new one is answering, so there is nothing here to check again or repeat.
    over(restart ? "" : said, err.message, false);
  }
});

function sayUpdated() {
  let said = null;
  try {
    said = sessionStorage.getItem(UPDATED);
    sessionStorage.removeItem(UPDATED);
  } catch (err) {
    return;
  }
  if (said) toast(said);
}

restoreRadarFilters();
sayUpdated();
saySetUp();
checkUpdate();
setInterval(() => { if (!document.hidden) checkUpdate(); }, 3600000);
// A job's address opens its panel once the page has loaded what the panel needs, over the first tab.
const startJob = jobInAddress();
if (!startJob) showTab(addressNamed());
showKept();
refresh().then(() => (startJob ? followAddress() : null));
// Pick up what the morning run does while the page sits open, and catch up at once when you come back to the tab.
setInterval(() => { if (!document.hidden) look(); }, 60000);
document.addEventListener("visibilitychange", () => { if (!document.hidden) look(); });
