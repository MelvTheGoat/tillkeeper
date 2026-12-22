"""Keep the docs plain and their links working."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
DOCS = sorted(
    [
        ROOT / "README.md",
        ROOT / "llms.txt",
        *(
            ROOT / f"{x}/README.md"
            for x in ("signer", "demo", "playground", "web", "clients/python", "clients/typescript")
        ),
        *(ROOT / "docs").rglob("*.md"),
    ]
)

HYPE = re.compile(
    r"\b(robust|seamless(ly)?|cutting-edge|powerful|best-in-class|world-class|revolutionary"
    r"|game-chang(er|ing)|effortless(ly)?|blazing(ly)?)\b",
    re.IGNORECASE,
)
EMOJI = re.compile("[\U0001f000-\U0001faff\u2600-\u27bf\u2b00-\u2bff\ufe0f]")
LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
HEADING = re.compile(r"^#+ +(.+?) *$", re.MULTILINE)


def anchor(heading: str) -> str:
    """Turn a heading into the link name that GitHub gives it."""
    text = re.sub(r"[^\w\- ]", "", heading.lower())
    return text.replace(" ", "-")


def link_works(doc: Path, link: str) -> bool:
    """Check that a link inside this repo points at a real file and heading."""
    path, _, wanted = link.partition("#")
    target = (doc.parent / path).resolve() if path else doc
    if not target.exists():
        return False
    return not wanted or wanted in map(anchor, HEADING.findall(target.read_text()))


def broken_links(doc: Path) -> list[str]:
    """Return links to files or headings in this repo that do not exist."""
    links = LINK.findall(doc.read_text())
    outside = ("http://", "https://", "mailto:")
    return [link for link in links if not link.startswith(outside) and not link_works(doc, link)]


@pytest.mark.parametrize("doc", DOCS, ids=lambda d: str(d.relative_to(ROOT)))
def test_doc_is_plain_and_links_work(doc: Path) -> None:
    text = doc.read_text()
    hype = [match.group() for match in HYPE.finditer(text)]
    assert hype == []
    assert EMOJI.findall(text) == []
    assert broken_links(doc) == []


def test_the_website_uses_plain_words() -> None:
    pages = [*(ROOT / "web/app").rglob("*.tsx"), *(ROOT / "web/components").rglob("*.tsx")]
    assert len(pages) >= 15
    for page in pages:
        text = page.read_text()
        assert [match.group() for match in HYPE.finditer(text)] == [], page.name
        assert EMOJI.findall(text) == [], page.name


def test_link_check_finds_bad_links(tmp_path: Path) -> None:
    doc = tmp_path / "a.md"
    doc.write_text("# My title\n[ok](#my-title) [ok](a.md) [bad](b.md) [bad](a.md#nope)")
    assert broken_links(doc) == ["b.md", "a.md#nope"]


def test_glossary_is_in_order_and_has_no_repeats() -> None:
    text = (ROOT / "docs/glossary.md").read_text()
    terms = re.findall(r"^\*\*(.+?)\*\*", text, re.MULTILINE)
    assert len(terms) > 1
    assert terms == sorted(set(terms), key=str.lower)


def test_llms_txt_lists_every_page_and_format() -> None:
    text = (ROOT / "llms.txt").read_text()
    pages = {f"docs/{p.name}" for p in (ROOT / "docs").glob("*.md")}
    formats = {f"schemas/{p.name}" for p in (ROOT / "schemas").glob("*.json")}
    assert set(LINK.findall(text)) == pages | formats
