"use strict";
// Where the keyboard is, kept through everything the page draws again or closes (#590). Pyrite replaces whole lists,
// tables and panels when something changes, and a browser drops focus onto the page itself when what had it goes, so a
// screen reader starts again from the logo. This notes the control that has focus and, whenever it's lost with that
// control, puts it back: on the same control in what was drawn; or on the job's card where it moved; or on what took
// its place in the list; or on the nearest heading. A dialog or a job's panel that closes gives focus back to what had
// it before it opened, by the same rules. Code that puts focus somewhere itself, such as on a verdict, wins: this looks
// only once that has run, and only when nothing has focus.
//
// Loads before app.js, whose tabAddress() and openJobId say which page is on show, and uses them once the page is up.

const FOCUS_ON = "a[href], button, input, select, textarea, summary, [tabindex]";
const FOCUS_ROW = "[data-id], [data-job], [data-key], [data-round]";
// What names each view's page, where it isn't the heading across its top. A Settings section is named by its button, or by the box
// that stands for them on a narrow window.
const FOCUS_HEADINGS = { "view-stage": "#stage-page h2", "view-profile": "#profile-view h2", "view-help": "#help-page h1", "view-companies": "#company-page h3",
  "view-settings": "#settings-form .subnav [aria-current], #settings-form .subnav-select" };

let focusPlace = null;  // Where focus last was, as focusNoted() has it. Null once a click on the page let go of it.
let focusStandIn = null;  // The heading it was put on for want of anything nearer: nowhere you went yourself.
let focusByKey = false;  // Whether the last thing pressed was a key, so what gets focus is brought into view.
let focusMoved = false;  // Whether it was put somewhere since the key now down was pressed.
const focusBefore = new Map();  // Each open dialog or panel, with where focus was before it.

// Chromium gives a control inside a closed fold a size, though it can't take focus (#674).
const focusShown = (el) => Boolean(el && el.isConnected && el.getClientRects().length && (!el.checkVisibility || el.checkVisibility()));
const focusLayer = (el) => el.closest("dialog, #drawer");
// Which page is on show, in the panel or behind it: another one is read from its heading, not from a button like the
// last one's. Companies is one page whichever company it's at: picking one leaves the list, and focus, where they were.
const focusPage = (layer) => (layer && layer.id === "drawer" ? `job-${openJobId}` : tabAddress().replace(/^(#companies)\/.*/, "$1"));
const focusScope = (layer) => layer || document.querySelector(".view:not([hidden])");
const focusName = (el) => (el.getAttribute("aria-label") || (el.labels && el.labels[0] ? el.labels[0].textContent : el.textContent))
  .replace(/\s+/g, " ").trim();
// A heading's words without its count, which changes as jobs move.
const FOCUS_UNDER = "h2, h3, h4";
const focusCounted = (head) => focusName(head).replace(/[\d,]+/g, "").trim();
// The words of the heading a control is under.
function focusUnder(scope, el) {
  const over = [...scope.querySelectorAll(FOCUS_UNDER)].filter((head) => head.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING);
  return over.length ? focusCounted(over[over.length - 1]) : "";
}
const focusVerb = (name) => name.split(" ")[0];

// The job a row, a card or a To do item is about, as app.js's orderKey() and the pages' data- attributes give it.
function focusJob(row) {
  if (!row) return null;
  const key = row.dataset.key || "";
  // One that may be about several jobs, or one of several emails on a job, is known by its email.
  return row.dataset.id || row.dataset.job || (key.startsWith("Possible reply|") ? key : key.split("|")[1]) || null;
}

const focusRowKey = (row) => ["id", "job", "key", "round"].filter((name) => name in row.dataset)
  .map((name) => `[data-${name}="${CSS.escape(row.dataset[name])}"]`).join("");

// The controls like this one on its page: the same words, and which of those are under the same heading; or, for one in
// a row or with a word such as Remove in common, the same kind. Out of a row that's under the same heading too, since
// another part's Remove takes off something else (#674).
function focusLike(scope, place) {
  const all = [...scope.querySelectorAll(FOCUS_ON)].filter((el) => el.tagName === place.tag && el.type === place.type);
  const near = (el) => focusUnder(scope, el) === place.under;
  const same = (place.row ? all.filter((el) => el.closest(place.row)) : all).filter((el) => focusName(el) === place.name);
  return { same, here: same.filter(near),
    kind: all.filter((el) => el.className === place.cls
      && (place.row ? el.closest(FOCUS_ROW) : focusVerb(focusName(el)) === focusVerb(place.name) && near(el))) };
}

function focusNoted(el) {
  const layer = focusLayer(el);
  const row = el.closest(FOCUS_ROW);
  const place = { el, layer, page: focusPage(layer), tag: el.tagName, type: el.type, cls: el.className, name: focusName(el),
    row: row && row !== layer ? focusRowKey(row) : "", job: focusJob(row) };
  const scope = focusScope(layer);
  if (scope && scope.contains(el)) {
    place.under = focusUnder(scope, el);
    const like = focusLike(scope, place);
    // Counted among those on show, as they're counted again: a list drawn beside this one, and hidden, may have more of them.
    Object.assign(place, { nth: like.here.filter(focusShown).indexOf(el), nthOfKind: like.kind.filter(focusShown).indexOf(el), only: like.same.filter(focusShown).length === 1 });
  }
  return place;
}

function focusHeading(scope) {
  if (!scope) return null;
  // A panel or a dialog is named, so focus on it says what it is.
  if (scope.id === "drawer") return scope;
  return [...scope.querySelectorAll(FOCUS_HEADINGS[scope.id] || "h1, h2")].find(focusShown) || scope.querySelector(".view-head h2");
}

// The same control in what's drawn now, or null.
function focusAgain(place) {
  if (!place || !place.tag || place.page !== focusPage(place.layer)) return null;
  const scope = focusScope(place.layer);
  if (!scope) return null;
  const { same, here } = focusLike(scope, place);
  const on = (some) => some.filter((el) => focusShown(el) && !el.matches(":disabled"));
  // Its heading may have changed, so one that was the only one with its words is still the same control.
  const near = on(here);
  const shown = near.length || !(place.only || place.row) ? near : on(same);
  return shown[place.nth] || shown[shown.length - 1] || null;
}

// A job's card, row or item on the page on show.
function focusJobOn(scope, job) {
  if (!scope || !job) return null;
  const of = (row) => (row.matches(FOCUS_ON) ? row : row.querySelector("button.order, .linkish, .stage-open, button, a[href]"));
  return [...scope.querySelectorAll(FOCUS_ROW)].filter((row) => focusJob(row) === job).map(of).find(focusShown) || null;
}

// `closing` is for where focus was before something that has closed: the job where it moved or the heading, never the
// next job in the list, which you didn't choose.
function focusNearest(place, closing) {
  const scope = focusScope(place.layer);
  const samePage = place.page === focusPage(place.layer);
  const again = focusAgain(place);
  if (again) return again;
  const job = samePage && !place.layer ? focusJobOn(scope, place.job) : null;
  if (job) return job;
  if (samePage && !closing && scope && place.nthOfKind >= 0) {
    const kind = focusLike(scope, place).kind.filter((el) => focusShown(el) && !el.matches(":disabled"));
    if (kind.length) return kind[Math.min(place.nthOfKind, kind.length - 1)];
  }
  // The heading it was under, if that's still there, else the page's own.
  const under = samePage && !closing && scope && place.under
    ? [...scope.querySelectorAll(FOCUS_UNDER)].find((head) => focusShown(head) && focusCounted(head) === place.under) : null;
  return under || focusHeading(scope);
}

function focusPut(target, from) {
  const heading = !target.matches(FOCUS_ON) || /^H[1-6]$/.test(target.tagName);
  if (heading && !target.hasAttribute("tabindex")) target.tabIndex = -1;
  target.focus({ preventScroll: true });
  if (document.activeElement !== target) return;
  focusMoved = true;
  if (focusByKey) target.scrollIntoView({ block: "nearest", inline: "nearest" });
  focusStandIn = heading ? target : null;
  // A box drawn again while it was being typed in keeps its caret.
  if (from && from !== target && typeof from.selectionStart === "number" && typeof target.selectionStart === "number") {
    target.setSelectionRange(from.selectionStart, from.selectionEnd);
  }
}

// Puts focus back if it's been lost. closeDrawer() calls it at once; otherwise it runs once whatever changed the page
// has finished.
function focusKeep() {
  const had = document.activeElement;
  const closed = [...focusBefore].filter(([layer]) => !focusShown(layer));
  // Chromium leaves a disabled button as the active element until it next draws the page.
  if (had && had !== document.body && focusShown(had) && !had.matches(":disabled")) {
    closed.forEach(([layer]) => focusBefore.delete(layer));
    // The view's top heading stood in while its page loaded, and the page's own is here now.
    const own = had === focusStandIn && had.matches(".view-head h2") ? focusHeading(focusScope(null)) : null;
    if (own && own !== had) focusPut(own);
    return;
  }
  let place = focusPlace;
  if (!place) return;
  if (focusShown(place.el)) {
    // A button that's off while its request is out gets focus back when it's on again. Anything else let go of it.
    if (place.el.matches(":disabled")) place.off = true;
    else if (place.off) focusPut(place.el);
    return;
  }
  let closing = false;
  while (place.layer && !focusShown(place.layer)) {
    const { layer, page } = place;
    place = focusBefore.get(layer) || { layer: null, page: tabAddress() };
    closing = true;
    focusBefore.delete(layer);
    // Opened from nowhere, such as by its address, a job's panel closes onto the job.
    if (!place.job && page.startsWith("job-")) place = { ...place, job: page.slice(4) };
    if (focusShown(place.el) && !place.el.matches(":disabled")) {
      focusPut(place.el);
      if (document.activeElement === place.el) return;
    }
  }
  const target = focusNearest(place, closing);
  if (target) focusPut(target, place.el);
}

// Puts focus on the title of the page on show, or in the guide on the heading asked for, for a page you came to from
// somewhere that's still there to keep it, such as the rail (#727, #732). A page still loading has no title yet, so focus
// is let go of, and focusKeep() puts it there once it's drawn.
function focusOnTitle() {
  const title = focusHeading(focusScope(null));
  if (title) focusPut(title);
  else {
    document.activeElement.blur();
    focusPlace = { layer: null, page: null };
  }
  if (!$("view-help").hidden && helpOnShow) helpScroll(helpAt.split("/")[1]);
}

// Whether focus is nowhere you put it: lost, or on a heading it was left on for want of anything nearer.
function focusLost() {
  const had = document.activeElement;
  return !had || had === document.body || had === focusStandIn;
}

document.addEventListener("focusin", (e) => {
  const layer = focusLayer(e.target);
  if (layer && !focusBefore.has(layer)) {
    focusBefore.set(layer, focusPlace && focusPlace.layer !== layer ? focusPlace : { layer: null, page: tabAddress() });
  }
  if (e.target !== focusStandIn) focusStandIn = null;
  focusPlace = focusNoted(e.target);
});
document.addEventListener("keydown", (e) => {
  focusByKey = true;
  // Enter held down presses again and again, and what has focus now isn't what it was pressed on: one press passes one.
  if (!e.repeat) focusMoved = false;
  else if (focusMoved && e.key === "Enter") e.preventDefault();
}, true);
document.addEventListener("pointerdown", () => {
  focusByKey = false;
  // A click on the page itself lets go of focus, and it stays let go.
  setTimeout(() => { if (document.activeElement === document.body && focusPlace && focusShown(focusPlace.el)) focusPlace = null; });
}, true);

let focusWaiting = false;
new MutationObserver(() => {
  if (focusWaiting) return;
  focusWaiting = true;
  setTimeout(() => { focusWaiting = false; focusKeep(); });
}).observe(document.body, { subtree: true, childList: true, attributes: true, attributeFilter: ["hidden", "disabled", "open"] });
