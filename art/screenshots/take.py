"""Take the pictures in docs/screenshots/ again, from the demo.

    python -m pip install -r art/icons/requirements.txt -r tools/requirements-autofill.txt
    python -m playwright install chromium
    python art/screenshots/take.py              # every picture
    python art/screenshots/take.py profile-gaps # only the ones named

It starts `pyrite demo` on its own port, so only the fictional example is ever on screen, and stops it afterwards. A
picture that would show this computer's folders, name or account is refused rather than saved. Look at each one before
committing it: nothing else can read what a picture shows.
"""
import argparse
import getpass
import io
import re
import socket
import subprocess
import sys
from pathlib import Path

from PIL import Image
from playwright.sync_api import Page, sync_playwright

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs" / "screenshots"
COLORS = 256  # A palette is a third of the size of full colour, and a page of flat colours still reads the same.
TALLEST = 640  # A section longer than this is cut between two rows, so its picture stays small.
MARGIN = 30  # Room under the last row, where the next one leaves it.

# Each Profile section's picture, by the name in its address, with what to type first and the heading of the card to
# start from, where the ones above it name a folder on this computer. TALLEST can be lowered for one.
SECTIONS: dict[str, dict] = {
    "basics": {}, "history": {}, "import_facts": {}, "achievements": {}, "interview": {"tallest": 512},
    "offlimits": {"type": ("Type anything a draft might say", "Wrote the motion planner for SkyLift 900")},
    "skills": {}, "blocked": {}, "gaps": {}, "coverage": {}, "masters": {"tallest": 595}, "generic": {}, "ai_usage": {},
    "roles": {"tallest": 600}, "where": {}, "companies": {},
    "tools": {"tallest": 560},
    "workspace": {"from": "Copies on this computer"},
}

# Where a picture of the section ends: under its last row, or under the last row that fits whole.
END = """([top, tallest, margin]) => {
  const parts = [...document.querySelectorAll(".profile-stage *")].filter((e) => !e.closest(".profile-foot, .profile-where")
    && (!e.children.length || e.matches("button, input, textarea, select, p, li")) && e.getClientRects().length)
    .map((e) => e.getBoundingClientRect()).filter((r) => r.height && r.bottom > top);
  const fits = (y) => !parts.some((r) => r.top < y && r.bottom > y);
  const ends = parts.map((r) => r.bottom).filter((y) => y <= top + tallest && fits(y));
  let end = Math.max(...ends);
  for (let more = 0; more < margin && fits(end + 1); more += 1) end += 1;
  return Math.floor(end);
}"""
# Every word in view inside a box of the page, with what's typed in its fields.
WORDS = """([x, y, right, bottom]) => [...document.querySelectorAll("body *")].filter((e) => {
    const r = e.getBoundingClientRect();
    return r.width && r.height && r.left < right && r.right > x && r.top < bottom && r.bottom > y;
  }).map((e) => [...e.childNodes].filter((n) => n.nodeType === 3).map((n) => n.data).join(" ") + " " + (e.value || "")).join("\\n")"""


def private(words: str, key: str) -> list[str]:
    """What of this computer the words would give away."""
    own = {str(ROOT), str(Path.home()), socket.gethostname(), key}
    account = getpass.getuser()
    found = [text for text in own if len(text) > 3 and text.lower() in words.lower()]
    if re.search(rf"\b{re.escape(account)}\b", words, re.I):
        found.append(account)
    return found + re.findall(r"(?:/home/|/Users/|/tmp/|[A-Za-z]:\\)\S*", words)


def save(page: Page, name: str, key: str, clip: tuple[float, float, float, float]) -> None:
    x, y, right, bottom = clip
    found = private(page.evaluate(WORDS, list(clip)), key)
    if found:
        sys.exit(f"{name} would show {', '.join(found)}, so it wasn't saved.")
    raw = page.screenshot(clip={"x": x, "y": y, "width": right - x, "height": bottom - y}, animations="disabled")
    small = Image.open(io.BytesIO(raw)).convert("RGB").quantize(COLORS, kmeans=3, dither=Image.Dither.NONE)
    small.save(OUT / f"{name}.png", optimize=True)
    print(f"{name}.png: {small.width} x {small.height}, {(OUT / f'{name}.png').stat().st_size // 1024} KB")


def section(page: Page, name: str, key: str) -> None:
    how = SECTIONS[name]
    page.set_viewport_size({"width": 1400, "height": 4000})
    page.evaluate("(name) => { location.hash = `#profile/${name}`; }", name)
    page.wait_for_timeout(1500)
    if "type" in how:
        page.get_by_placeholder(how["type"][0]).fill(how["type"][1])
        page.wait_for_timeout(1500)
    page.evaluate("document.activeElement.blur()")
    box = page.locator(".profile-stage").bounding_box()
    top = box["y"]
    if "from" in how:
        card = page.locator(".profile-stage .panel", has=page.get_by_text(how["from"], exact=True)).last
        top = card.bounding_box()["y"] - 4
    end = page.evaluate(END, [top, how.get("tallest", TALLEST), MARGIN])
    # One pixel in from each side leaves out the frame, which the cut would leave open at the foot.
    save(page, f"profile-{name.replace('_', '-')}", key, (box["x"] + 1, top + 1, box["x"] + box["width"] - 1, end))


def hub(page: Page, name: str, key: str) -> None:
    page.set_viewport_size({"width": 1400, "height": 2000})
    page.evaluate("location.hash = '#profile'")
    page.wait_for_timeout(1500)
    box = page.locator("#view-profile").bounding_box()
    save(page, name, key, (224, 58, 1400, round(box["y"] + box["height"] + 18)))


def dashboard(page: Page, name: str, key: str) -> None:
    page.set_viewport_size({"width": 1400, "height": 648})
    page.evaluate("location.hash = '#todo'")
    page.wait_for_timeout(1500)
    save(page, name, key, (0, 0, 1400, 648))


def job_panel(page: Page, name: str, key: str) -> None:
    page.set_viewport_size({"width": 1920, "height": 1080})
    page.evaluate("location.hash = '#pipeline'")
    page.wait_for_timeout(1000)
    page.locator("button.card", has_text="Contoso Machines").first.click()
    page.wait_for_timeout(1500)
    page.evaluate("document.activeElement.blur()")
    save(page, name, key, (0, 0, 1920, 1080))


# Every picture, with the theme it's in and what takes it.
PICTURES = {"dashboard": ("dark", dashboard), "job-panel": ("light", job_panel), "profile": ("light", hub)}
PICTURES |= {f"profile-{name.replace('_', '-')}": ("light", lambda page, _, key, name=name: section(page, name, key)) for name in SECTIONS}


def main() -> None:
    parser = argparse.ArgumentParser(description="Take the pictures in docs/screenshots/ again, from the demo.")
    parser.add_argument("names", nargs="*", metavar="name", help=f"only these: {', '.join(PICTURES)}")
    parser.add_argument("--port", type=int, default=8789, help="the port to run the demo on (8789)")
    args = parser.parse_args()
    unknown = set(args.names) - set(PICTURES)
    if unknown:
        parser.error(f"no picture is called {', '.join(sorted(unknown))}")
    demo = subprocess.Popen([sys.executable, "-u", str(ROOT / "tools" / "pyrite.py"), "demo", "--no-browser", "--port", str(args.port)],
                            stdout=subprocess.PIPE, text=True, encoding="utf-8")
    try:
        url = next((m.group() for line in demo.stdout if (m := re.search(r"http://\S+\?key=\S+", line))), None)
        if not url:
            sys.exit("The demo didn't start.")
        with sync_playwright() as p:
            browser = p.chromium.launch()
            for name in args.names or PICTURES:
                theme, take = PICTURES[name]
                page = browser.new_page(color_scheme=theme, reduced_motion="reduce", locale="en-US")
                page.goto(url)
                page.wait_for_timeout(1000)
                take(page, name, url.split("key=")[1])
                page.close()
            browser.close()
    finally:
        demo.terminate()
        demo.wait()


if __name__ == "__main__":
    main()
