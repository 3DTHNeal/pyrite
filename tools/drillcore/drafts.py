"""Drafts kept in other formats, read as text. A report kept in a document tool is exported as a Word document or a PDF
more easily than as Markdown, so a `.docx` or `.pdf` in the drafts folder is a draft like a `.md` one: every command that
reads drafts reads it as the text below, and the line numbers its findings give count that text.

- A Word document is read from its own XML with the standard library: each paragraph a line, a heading written with
  as many #s as its level, a list item with "- " before it, and each table as a Markdown table, so the checks that read
  tables and headings read them as they would in Markdown. Text in a text box or a footnote isn't read.
- A PDF is read with `pdftotext`, as `fetch` reads one, page by page. A PDF has no headings or tables to keep, so the
  checks that read those find less in it than in the same draft as Markdown or a Word document.
- An HTML page, such as one a site builds from its notes, is read as its reader sees it, in the encoding a browser would
  use, and written as Markdown: headings with #s, list items with "- ", tables as Markdown tables, code in backticks or
  a fenced block, and a link as `[its text](its address)`, so its address is judged as one a Markdown draft writes.
  Scripts, styles and what the page hides with an attribute or an inline style are left out, as `fetch` leaves them
  out of a source: data a script draws a chart from is no sentence of the draft. What a style sheet hides is still read.

Nothing in a draft is run, and nothing it links to is opened.
"""
import re
import shutil
import subprocess
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree import ElementTree

from .sourcedb import TextExtractor, decode_bytes, unseen_removed

# What a drafts folder holds that is read as a draft, and what is read as Markdown.
SUFFIXES = (".md", ".docx", ".pdf", ".html", ".htm")
HTML = (".html", ".htm")
MARKDOWN = (".md", ".markdown", ".txt")
# Word's XML namespace, which every element of a document's body is in.
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
# A paragraph style that makes a heading, and its level: Heading1 to Heading9, or Title, which is level 1.
HEADING_STYLE = re.compile(r"(?i)^(?:heading\s?(?P<level>[1-9])|title)$")
LIST_STYLE = re.compile(r"(?i)list")
# A document's body is read whole, so a corrupt or hostile one can't be made to cost more than this to read.
MOST_BYTES = 64 * 1024 * 1024


class Unreadable(ValueError):
    """A draft that can't be read as text, saying why."""


def is_draft(path: Path) -> bool:
    """Whether a file in the drafts folder is a draft: Markdown, a Word document, a PDF or an HTML page, and not the lock file Word
    keeps beside a document it has open (~$name.docx)."""
    return path.is_file() and path.suffix.lower() in SUFFIXES and not path.name.startswith("~$")


def read_draft(path: Path) -> str:
    """A draft's text, as the checks read it. Raises `Unreadable` for a Word document or PDF that can't be read. A
    Markdown draft is read as its reader sees it, without the backslashes that escape punctuation (`unescaped`)."""
    suffix = path.suffix.lower()
    if suffix == ".docx":
        return docx_text(path)
    if suffix == ".pdf":
        return pdf_text(path)
    if suffix in HTML:
        return html_text(path)
    return unescaped(path.read_text(encoding="utf-8-sig"))


# A backslash before punctuation, as a document tool writes R\&D or 10\. when it exports Markdown. An escaped bar is
# kept, since unescaped it would split a table's cell in two, and so is a backslash before anything else, as in a path.
ESCAPED = re.compile(r"\\([!-/:-@\[\]^_`{}~\\])")


# An in-text citation: brackets holding a year, or "n.d.", as author-date citations do. `assay` reads names allowed in
# citations by it, and sets aside the year letters inside it; `overlap` leaves citations out.
CITATION = re.compile(r"\((?:[^()]|\([^()]*\))*?(?:\b(?:1[5-9]|20)\d{2}[a-z]?\b|\bn\.d\.)(?:[^()]|\([^()]*\))*\)")


def unescaped(text: str) -> str:
    """Markdown text with its escaped punctuation written plain: R\\&D is R&D, \\*not\\* is *not*. Lines keep their
    numbers."""
    return ESCAPED.sub(r"\1", text)


def _text(paragraph: ElementTree.Element) -> str:
    """A paragraph's text: its runs' text, tabs and breaks, in order."""
    pieces = []
    for element in paragraph.iter():
        if element.tag == f"{W}t" and element.text:
            pieces.append(element.text)
        elif element.tag == f"{W}tab":
            pieces.append("\t")
        elif element.tag in (f"{W}br", f"{W}cr"):
            pieces.append(" ")
    return "".join(pieces)


def _paragraph(paragraph: ElementTree.Element) -> str:
    """A paragraph as a line of Markdown: a heading with its #s, a list item with "- ", anything else as written."""
    text = _text(paragraph).strip()
    if not text:
        return ""
    style = paragraph.find(f"{W}pPr/{W}pStyle")
    name = style.get(f"{W}val", "") if style is not None else ""
    heading = HEADING_STYLE.match(name)
    if heading:
        return "#" * int(heading.group("level") or 1) + " " + text
    if LIST_STYLE.search(name) or paragraph.find(f"{W}pPr/{W}numPr") is not None:
        return "- " + text
    return text


def _table(table: ElementTree.Element) -> list[str]:
    """A table as Markdown rows, its first row the heading and a divider after it. A bar in a cell's text is written
    as a slash, so it can't split the cell."""
    rows = []
    for row in table.findall(f"{W}tr"):
        cells = [" ".join(_text(paragraph).strip() for paragraph in cell.iter(f"{W}p")).strip().replace("|", "/")
                 for cell in row.findall(f"{W}tc")]
        rows.append("| " + " | ".join(cells) + " |")
        if len(rows) == 1:
            rows.append("|" + "---|" * len(cells))
    return rows


def docx_text(path: Path) -> str:
    """A Word document's body as Markdown text: paragraphs, headings, list items and tables, in order, with a blank
    line between blocks."""
    try:
        with zipfile.ZipFile(path) as archive:
            info = archive.getinfo("word/document.xml")
            if info.file_size > MOST_BYTES:
                raise Unreadable(f"{path.name} is too large to read as a draft ({info.file_size:,} bytes of text).")
            # The user's own document, read with expat, which doesn't fetch entities from outside the file.
            root = ElementTree.fromstring(archive.read(info))  # noqa: S314
    except (zipfile.BadZipFile, KeyError, ElementTree.ParseError, OSError) as problem:
        raise Unreadable(f"{path.name} can't be read as a Word document: {problem}") from None
    body = root.find(f"{W}body")
    blocks: list[str] = []
    for element in body if body is not None else []:
        if element.tag == f"{W}p":
            line = _paragraph(element)
            if line:
                blocks.append(line)
        elif element.tag == f"{W}tbl":
            blocks.append("\n".join(_table(element)))
    return "\n\n".join(blocks) + "\n"


# ---------------------------------------------------------------- what in a draft is analysis

# A Markdown heading: its marks, which give its level, and its title.
HEADING = re.compile(r"^ {0,3}(?P<marks>#{1,6})[ \t]+(?P<title>.*?)[ \t]*#*[ \t]*$")
# A heading that opens a draft's reference list. What the list gives is the works cited, as `proof` reads them: its
# years, page ranges, filing numbers and titles are no claims of the draft's own.
REFERENCE_HEADING = re.compile(r"^#+\s*(?:[A-Z]?\d*[.)]?\s*)?(?:References|Bibliography|Works cited|Reference list)\b", re.I)
# A section's number before its title: "2.1 ", "3b-2. ", "A1. ", "B. ".
NUMBERED = re.compile(r"^(?:[A-Z]?\d+[a-z]?(?:[.-]\d+)*|[A-Z])[.)]?\s+")


def _is_record(title: str, records: Sequence[str]) -> bool:
    """Whether a heading's title opens one of the sections named as records: the name as the title starts, in any
    case, with or without the section's number before it, and not the start of a longer word."""
    plain = NUMBERED.sub("", title, count=1)
    return any(re.match(rf"{re.escape(name.strip())}(?!\w)", candidate, re.I) for name in records for candidate in (title, plain))


def set_aside(text: str, records: Sequence[str] = (), references: bool = True) -> str:
    """A draft as the checks that judge what it says read it: its reference list, under a heading such as
    "References", and each section that a heading named in `records` opens, such as a log of prompts quoted word for
    word, left blank. A section runs to the next heading of its level or above. Every line is kept, empty, so the line
    numbers a finding gives are the draft's own. With `references` false, the reference list is kept."""
    lines = text.split("\n")
    level = 0  # The level of the section being set aside, or 0 while none is.
    for at, line in enumerate(lines):
        heading = HEADING.match(line)
        if heading:
            marks = len(heading.group("marks"))
            if level and marks > level:
                lines[at] = ""
                continue
            level = 0
            if (references and REFERENCE_HEADING.match(line.strip())) or _is_record(heading.group("title"), records):
                level = marks
        if level:
            lines[at] = ""
    return "\n".join(lines)


def pdf_text(path: Path) -> str:
    """A PDF's text, read with pdftotext page by page, the pages a blank line apart."""
    program = shutil.which("pdftotext")
    if not program:
        raise Unreadable(f"{path.name} is a PDF, and reading one needs pdftotext (from Poppler) on the path.")
    try:
        done = subprocess.run([program, "-layout", "-enc", "UTF-8", str(path), "-"], capture_output=True, timeout=180, check=True)
    except (OSError, subprocess.SubprocessError) as problem:
        raise Unreadable(f"{path.name} can't be read as a PDF: {problem}") from None
    leaves = [leaf.rstrip() for leaf in done.stdout.decode("utf-8", "replace").split("\f")]
    return "\n\n".join(leaf for leaf in leaves if leaf.strip()) + "\n"


def html_text(path: Path) -> str:
    """An HTML page's text as Markdown, as `HtmlDraft` writes it."""
    body = path.read_bytes()[:MOST_BYTES]
    reader = HtmlDraft()
    reader.feed(decode_bytes(body, ""))
    reader.close()
    return unseen_removed(reader.markdown())


@dataclass
class _Table:
    """A table being read: the rows written so far, each a list of cells, each a list of text pieces; the row being
    read, and the cell being read."""
    rows: list[list[list[str]]] = field(default_factory=list)
    row: list[list[str]] | None = None
    cell: list[str] | None = None


class HtmlDraft(TextExtractor):
    """A page read as `fetch` reads a source, what it hides and its scripts left out, and written as Markdown, so a
    draft's checks read its headings, lists, tables, code and links as they read a Markdown draft's. Runs of blanks in
    the page's text are one space, as a browser shows them, except in a `pre` block.

    A browser shows a page whose optional end tags are left out (`</td>`, `</tr>`, `</p>`, even `</a>`) in full, so
    each is closed where the next one opens or its table, block or page ends. A cell keeps everything in it, paragraphs
    and lists too, on its row, and a table inside a cell is read into that cell. The text of an SVG drawing and an
    image's description are what a reader sees, so they're read. Every address a page can send a reader to or load
    is written where the checks judge it: a link's after its text, outside any code span, and a frame's, a form's, an
    image map's, a base address and a refresh's, each on its own, shown or not."""
    HEADINGS = {f"h{level}": level for level in range(1, 7)}
    SKIP = TextExtractor.SKIP - {"svg"}
    BLOCK = TextExtractor.BLOCK | {"text", "figcaption", "caption", "header", "footer", "nav", "main", "aside", "dl"}
    # The attributes that hold an address a page sends a reader to, or loads, other than a link's own.
    ADDRESSES = {"base": "href", "area": "href", "form": "action", "iframe": "src", "frame": "src", "embed": "src",
                 "object": "data"}
    REFRESH = re.compile(r"url\s*=\s*['\"]?([^'\";]+)", re.I)

    def __init__(self) -> None:
        super().__init__()
        self.blocks: list[str] = []      # finished lines, with a blank line between blocks
        self.line: list[str] = []        # the line being read
        # Each table open, the innermost last: its rows written so far, the row being read and the cell being read.
        self.tables: list[_Table] = []
        self.pre = 0
        self.code = 0
        self.link: str | None = None     # the address of the link open, whose text is being read

    def _shown(self) -> bool:
        return not self.skipping and not self.hiding

    def _in_cell(self) -> bool:
        return bool(self.tables) and self.tables[-1].cell is not None

    def _put(self, text: str) -> None:
        cell = self.tables[-1].cell if self.tables else None
        (cell if cell is not None else self.line).append(text)

    def _flush(self, blank: bool = True) -> None:
        self._close_link()
        text = " ".join("".join(self.line).split()) if not self.pre else "".join(self.line)
        self.line = []
        if text.strip():
            self.blocks.append(text.strip() if not self.pre else text)
        if blank and self.blocks and self.blocks[-1] != "":
            self.blocks.append("")

    def _close_link(self) -> None:
        """Ends the link open, writing its address after its text. In a code span the span is closed around it, so
        the address stands outside the backticks, where the checks judge it."""
        if self.link is None:
            return
        address, self.link = self.link, None
        self._put(f"`]({address})`" if self.code else f"]({address})")

    def _end_cell(self) -> None:
        table = self.tables[-1] if self.tables else None
        if table is not None and table.cell is not None:
            table.row = [*(table.row or []), table.cell]
            table.cell = None

    def _end_row(self) -> None:
        self._end_cell()
        table = self.tables[-1] if self.tables else None
        if table is not None and table.row is not None:
            table.rows.append(table.row)
            table.row = None

    def _end_table(self) -> None:
        """Closes the innermost table: written out as Markdown rows, or into the cell of the table around it."""
        self._close_link()
        self._end_row()
        rows = self.tables.pop().rows
        texts = [[" ".join("".join(cell).split()).replace("|", "/") for cell in row] for row in rows if row]
        if self.tables:
            self._put(" " + " ".join(text for row in texts for text in row) + " ")
            return
        self._flush()
        for at, row in enumerate(texts):
            self.blocks.append("| " + " | ".join(row) + " |")
            if at == 0:
                self.blocks.append("|" + "---|" * len(row))
        self.blocks.append("")

    def _addresses(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        given = dict(attrs)
        found = given.get(self.ADDRESSES[tag]) if tag in self.ADDRESSES else None
        if tag == "meta" and (given.get("http-equiv") or "").lower() == "refresh":
            refresh = self.REFRESH.search(given.get("content") or "")
            found = refresh.group(1).strip() if refresh else None
        if found and found.strip() and not found.startswith("#"):
            self.blocks += ["" if self.blocks and self.blocks[-1] != "" else "", found.strip(), ""]

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        shown_before = self._shown()
        self._addresses(tag, attrs)
        super().handle_starttag(tag, attrs)
        self.out.clear()
        if not shown_before or not self._shown():
            return
        in_cell = self._in_cell()
        if tag == "table":
            if not in_cell:
                self._flush()
            self.tables.append(_Table())
        elif tag == "tr" and self.tables:
            self._end_row()
            self.tables[-1].row = []
        elif tag in ("td", "th") and self.tables:
            self._end_cell()
            table = self.tables[-1]
            table.row = table.row if table.row is not None else []
            table.cell = []
        elif tag == "a":
            self._close_link()
            href = (dict(attrs).get("href") or "").strip()
            if href and not href.startswith("#"):
                self.link = href
                self._put("[")
        elif tag == "img":
            given = dict(attrs)
            if (alt := (given.get("alt") or "").strip()):
                self._put(f" ![{alt}]({(given.get('src') or '').strip()}) ")
        elif tag == "code" and not self.pre:
            self.code += 1
            self._put("`")
        elif in_cell and (tag in self.BLOCK or tag in self.HEADINGS):
            self._put(" ")
        elif tag in self.HEADINGS:
            self._flush()
            self.line.append("#" * self.HEADINGS[tag] + " ")
        elif tag == "li":
            self._flush(blank=False)
            self.line.append("- ")
        elif tag == "pre":
            self._flush()
            self.blocks.append("```")
            self.pre += 1
        elif tag == "br":
            self._put(" ")
        elif tag in self.BLOCK:
            self._flush()

    def handle_endtag(self, tag: str) -> None:
        shown = self._shown()
        super().handle_endtag(tag)
        self.out.clear()
        if not shown:
            return
        if tag == "a":
            self._close_link()
        elif tag == "table" and self.tables:
            self._end_table()
        elif tag == "tr" and self.tables:
            self._end_row()
        elif tag in ("td", "th") and self.tables:
            self._end_cell()
        elif tag == "code" and self.code:
            self.code -= 1
            self._put("`")
        elif self._in_cell():
            if tag in self.BLOCK or tag in self.HEADINGS:
                self._put(" ")
        elif tag == "pre" and self.pre:
            self.pre -= 1
            self._close_link()
            text = "".join(self.line).strip("\n")
            self.line = []
            self.blocks += [*text.split("\n"), "```", ""]
        elif tag in self.HEADINGS or tag in self.BLOCK:
            self._flush(blank=tag != "li")

    def handle_data(self, data: str) -> None:
        if self.in_title or not self._shown():
            return
        self._put(data if self.pre else data.replace("\n", " "))

    def markdown(self) -> str:
        """What was read, as Markdown: blocks a blank line apart, list items one to a line. A table or link the page
        never closed is closed at its end, as a browser closes it."""
        while self.tables:
            self._end_table()
        self._flush()
        lines: list[str] = []
        for line in self.blocks:
            if line == "" and (not lines or lines[-1] == ""):
                continue
            lines.append(line)
        while lines and lines[-1] == "":
            lines.pop()
        return "\n".join(lines) + "\n" if lines else ""
