"use strict";
// The one line that says what a word means, on what carries it in data-means: a fit's mark, or "assay" in a verdict
// (#572). A title shows only under a mouse. This shows under a mouse and, for a keyboard, when the button, link or fold
// that holds the word has focus, so nothing needs a Tab stop of its own. It waits a moment first, so moving through a
// list of cards doesn't flash it at each, stays while the mouse is on it, and Escape puts it away.

const HINT_WAIT = 500;
const HINT_LINGER = 200;
let hintFor = null;  // What the hint on show is about.
let hintByKey = false;  // Whether focus showed it, so Escape is for it rather than for what's behind it.
let hintTimer = 0;

function hintHide() {
  clearTimeout(hintTimer);
  hintFor = null;
  $("hint").hidden = true;
}

function hintShow(el, byKey) {
  const box = $("hint");
  if (!el.isConnected || !el.getClientRects().length || document.querySelector("dialog[open]")) return;
  hintFor = el;
  hintByKey = byKey;
  box.textContent = el.dataset.means;
  box.hidden = false;
  // Under the word, or over it where there's no room, and never off the side.
  const at = el.getBoundingClientRect();
  box.style.left = `${Math.max(8, Math.min(at.left, innerWidth - box.offsetWidth - 8))}px`;
  const under = at.bottom + 6;
  box.style.top = `${under + box.offsetHeight > innerHeight - 8 ? Math.max(8, at.top - box.offsetHeight - 6) : under}px`;
}

function hintSoon(el, byKey) {
  clearTimeout(hintTimer);
  if (el !== hintFor) hintTimer = setTimeout(() => hintShow(el, byKey), HINT_WAIT);
}

function hintGo() {
  clearTimeout(hintTimer);
  if (hintFor) hintTimer = setTimeout(hintHide, HINT_LINGER);
}

document.addEventListener("pointerover", (e) => {
  if (e.pointerType === "touch") return;  // A tap opens what it's on.
  if (e.target.closest("#hint")) return clearTimeout(hintTimer);
  const el = e.target.closest("[data-means]");
  if (el) hintSoon(el, false);
  else if (!hintByKey || !hintFor) hintGo();
});
document.addEventListener("focusin", (e) => {
  hintHide();
  if (!e.target.matches("button, a, summary") || !e.target.matches(":focus-visible")) return;
  const el = e.target.matches("[data-means]") ? e.target : e.target.querySelector("[data-means]");
  if (el) hintSoon(el, true);
});
document.addEventListener("focusout", hintHide);
document.addEventListener("click", hintHide);
document.addEventListener("scroll", (e) => { if (!$("hint").contains(e.target)) hintHide(); }, { capture: true, passive: true });
// Before the page's own Escape, which would close the panel the word is in.
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape" || !hintFor) return;
  const mine = hintByKey;
  hintHide();
  if (!mine) return;
  e.preventDefault();
  e.stopPropagation();
}, true);
// A refresh draws the page again, and a hint for what's gone goes with it.
new MutationObserver(() => { if (hintFor && !hintFor.isConnected) hintHide(); }).observe(document.body, { childList: true, subtree: true });
