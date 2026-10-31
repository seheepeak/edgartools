"""What this fork adds to the document parser.

Upstream modules reach this code through short hooks, so a rebase onto a new
release meets the hooks rather than the logic. PATCHES.md, at the repository
root, says what each contract is for.
"""

import logging
import re
from itertools import takewhile
from typing import Optional

logger = logging.getLogger(__name__)


# Attribute values wait aside while the preprocessor's cleanups run. The
# cleanups treat the document as text and would rewrite ids, hrefs and styles:
# 'Item1.Business' became 'Item1. Business', and a TOC link no longer reached
# its heading.

# A complete tag, comment or CDATA section. A quoted value may hold '<' or '>'.
_MARKUP = re.compile(r"""<!--.*?-->|<!\[CDATA\[.*?\]\]>|<[/!?]?[a-zA-Z](?:[^<>"']|"[^"]*"|'[^']*')*>""", re.S)
# A value with the whitespace after its '=', quoted or not.
_VALUE = re.compile(r"""(?<==)\s*(?:"[^"]*"|'[^']*'|[^\s"'=<>`]+)""")
# Where a value waits: its index between two private-use characters, which no
# cleanup rewrites.
_HELD = re.compile(r'(\d+)')
_ID_ATTRIBUTE = re.compile(r'\sid\s*=', re.IGNORECASE)


def hold_attribute_values(html: str) -> tuple[str, list[str]]:
    """Replace every attribute value with a placeholder, and return the values."""
    values = []

    def hold(value):
        values.append(value[0])
        return f'{len(values) - 1}'

    def tag(markup):
        markup = markup[0]
        # Comments, CDATA and the doctype hold no attribute values.
        if '=' not in markup or markup.startswith('<!'):
            return markup
        return _VALUE.sub(hold, markup)

    return _MARKUP.sub(tag, html), values


def restore_attribute_values(html: str, values: list[str]) -> str:
    """Put each held value back in its placeholder's place."""
    return _HELD.sub(lambda held: values[int(held[1])], html)


def has_id(markup: str) -> bool:
    """Whether a tag carries an id attribute."""
    return bool(_ID_ATTRIBUTE.search(markup))


# Source positions. With ParserConfig(track_source=True) the builder records
# each node's element ordinal in Document.source_tree, and pattern sections say
# where in that tree they start and end.

def source_position(document, node) -> Optional[int]:
    """The ordinal in document.source_tree where a heading node's block starts.

    None when tracking is off or the node came from no element. Both ends of a
    section use it, so the next Item's label cannot leak into the one before.
    """
    position = node.metadata.get('source_position')
    elements = document._source_elements
    if position is None or not elements:
        return None
    from edgar.documents.strategies.document_builder import DocumentBuilder
    blocks = DocumentBuilder.BLOCK_ELEMENTS | {'td', 'th', 'tr', 'dt', 'dd'}
    candidate = elements[position]
    while candidate.tag not in blocks:
        parent = candidate.getparent()
        if parent is None or parent.tag in {'html', 'body'}:
            break
        # A wrapper that holds visible content before the heading is not where
        # the heading starts: climbing it would move a later inline heading in
        # front of the previous Item (or the cover). Every wrapper climbed so
        # far holds nothing before the heading, so the outermost is the start.
        if (parent.text or '').strip() or any(
            ''.join(sibling.itertext()).strip() or (sibling.tail or '').strip()
            for sibling in candidate.itersiblings(preceding=True)
        ):
            break
        candidate = parent
    # The element list keeps every proxy alive, so the ancestor is found by
    # identity. Ancestors precede in document order.
    while elements[position] is not candidate:
        position -= 1
    return position


def source_span(document, walk, start_pos: int, end_pos: int) -> tuple[Optional[int], Optional[int]]:
    """A pattern section's source bounds, from its start and end nodes in walk."""
    start = source_position(document, walk[start_pos]) if 0 <= start_pos < len(walk) else None
    # An end without a start bounds nothing.
    if start is None:
        return None, None
    if 0 <= end_pos < len(walk):
        return start, source_position(document, walk[end_pos])
    # A section with no end node runs to the end of the source tree.
    return start, len(document._source_elements)


# Pattern detection candidates.

# The words that make a heading after them a pointer to a section rather than
# its start: "Also see <span>Risk factors</span> on page 67".
_REFERENCE_END = re.compile(r'\b(?:see|refer\s+to)\s*$', re.IGNORECASE)

# A row longer than any heading the builder detects (header detection skips
# text over 200 characters) is body text rather than an entry.
_INDEX_ROW_MAX_CHARS = 200
_ITEM_ROW = re.compile(r'^\s*Item\s+\d', re.IGNORECASE)


def follows_reference(node) -> bool:
    """Whether a heading node comes right after "see" or "refer to" in its paragraph."""
    from edgar.documents.nodes import ParagraphNode
    paragraph = node.parent
    if not isinstance(paragraph, ParagraphNode):
        return False
    before = takewhile(lambda sibling: sibling is not node, paragraph.children)
    return bool(_REFERENCE_END.search(' '.join(sibling.text() for sibling in before)))


def lists_items(cell_rows) -> bool:
    """Whether a table lists Items rather than heads one.

    A table of contents, or a 20-F cross-reference table pointing into an annual
    report, names two or more Items and every row is heading-sized. A layout
    table holds one Item, or Items with their text.
    """
    items = 0
    for cells in cell_rows:
        text = ' '.join(t for t in (cell.text().strip() for cell in cells) if t)
        if len(text) > _INDEX_ROW_MAX_CHARS:
            return False
        if _ITEM_ROW.match(text):
            items += 1
    return items >= 2


# Index sections (a 10-K's cross-reference page index) hold lazy page slices
# rather than children under Section.node.

def index_markdown(section) -> str:
    """An index section's page slice rendered as Markdown, or its text."""
    try:
        rendered = section._text_extractor(section.name, format='markdown')
        if rendered:
            return section._clean_boundary_artifacts(rendered)
    except Exception as exc:
        logger.debug("Index markdown render failed for section '%s': %s", section.name, exc)
    return section.text()
