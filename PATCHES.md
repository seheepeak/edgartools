# Local edgartools integration

This fork supplies the section-source APIs and parsing fixes consumed by Max.
The consumer selects this repository through `tool.uv.sources`. The package
version is 6.1.0; installation is non-editable.

Code the fork adds lives in `edgar/documents/local_patches.py`. Upstream modules
call it from short hooks, so a rebase meets the hooks rather than the logic.

## Markdown rendering

The renderer is upstream's. Headerless tables follow upstream (GH #1484): when
a table has two or more non-empty rows, the first non-empty row becomes the
header above a GFM delimiter row. A table with only one non-empty row, such as
a page footer, stays a plain pipe row with no delimiter, which GFM does not read
as a table. A table cell joins its internal lines so a literal line break cannot
turn one cell into several Markdown rows. Cell text is retained rather than
truncated.

Max folds long lines itself, one line at a time. The renderer's `wrap_width`
fills a whole paragraph, which joins its `<br>` line breaks and any heading the
builder placed inside it, so Max leaves it off.

A remaining renderer limitation is that mixed child nodes may join a table or
heading to the preceding paragraph. A consumer must preserve the rendered text
when projecting section headings onto it.

## Section identity and rendering

On forms with unique Item numbers, TOC attribution uses the schema's canonical
Part when an earlier Part heading is stale. This applies with source tracking
both enabled and disabled. Form 10-Q retains Part-specific Item identities.

Page-index sections render their lazy HTML page slice, retaining table structure.
An exception or empty Markdown result falls back to `Section.text()`, as on the
TOC rendering path. Index sections can legitimately have no DOM coordinates.

## Source coordinates

`ParserConfig(track_source=True)` retains the parser's processed DOM. Tracking is
opt-in; every empty tag with an id survives preprocessing in that mode, linked or
not, because TOC detection reads `metadata.original_html` and can name any id
there as a section's anchor (PPL's Item 8 anchor has no link pointing at it, and
keeping only link targets loses the cover and navigation of 4 of 71 sectioned
fixtures). Kept inside running text, such a tag can split a word or a paragraph
that the default mode keeps whole: 10 of 71 sectioned fixtures render
differently, each by a space or a paragraph break. The exact input, including
authoring-tool comments, remains in `metadata.original_html`.

Builder nodes carry element ordinals. Pattern sections expose `source_start` and
`source_end` in the retained DOM's coordinate system; both use the same heading
normalization. Inline headings stay within their own block or cell and cannot
climb into a wrapper holding earlier visible text. A heading wrapped in inline
elements that hold nothing before it starts at the outermost of them, so that
wrapper belongs to its own Item. A section without `source_start` has no `source_end`;
an end node with no position leaves `source_end` unset. The retained DOM is the
tree as the build leaves it (table processing writes a line break into each
`<br>` tail inside a cell); section extraction must not change it or its
indexes.

`source_end` is part of the consumed span API: Max uses it, together with the next
Item's start and TOC anchors, to bound eligible navigation targets. Max projects
those targets onto its existing Markdown rather than re-rendering Item slices.
Source positions also bound cover extraction. Generic `start_offset`/`end_offset`
fields belong to individual detectors and are not DOM ordinals.

The tracking contract is section identity and honest source coordinates, not an
identical node count: preserving empty anchors can add nodes. A tracked document
holds the lxml tree and cannot be pickled. A missing source API is an explicit
installation error in Max.

## Consumer integration

Max's staging, chunk naming and report policies are documented in its
`CLAUDE.md`. They are not part of this fork's parsing API.

## Anchor integrity and numbered-index rejection

Attribute values wait aside, as placeholders, while the preprocessor's cleanups
run, and the cleanups otherwise run as upstream's. Ids, hrefs and styles reach
the parser as written, punctuation, whitespace and entities included, in both
source-tracking modes. A placeholder is the value's index between U+E000 and
U+E001, private-use characters no filing measured holds (0 of 612, 2026-11-14).

Bare-number TOC rows respect a preceding Notes-on/to-financial-statements header,
even after introductory rows. A label row heads the numbering only until the
table lists its first Item; a later Notes or Exhibits row is one of the Item
entries. Linked Notes entries remain ordinary navigation
entries rather than changing the index scope. Only labels at or before the
number column affect its interpretation; Notes/Exhibits in a later title column
do not. A later Item column resets the index scope. Page
footer numbers next to prose references do not become Items. Pattern detection
also excludes inline heading fragments immediately preceded by "see" or "refer
to" in the same paragraph; the text remains in the document. The filter reads
the paragraph the builder made, and pattern extraction re-parents nodes into
sections, so it holds on a document's first pattern extraction. That is the only
one the default pipeline runs; with cross-validation enabled, the second one
does not apply it.

The table fallback (Strategy 4) takes no Item from an index. A table that lists
two or more Items and whose every row is heading-sized (at most the 200
characters header detection allows a heading) is a table of contents or a 20-F
cross-reference table, and heads none of them; a layout table that holds one
Item, or Items with their text, still heads its first. Upstream took the first
Item row of any table, so BP's 20-F, whose only Item heading is 16J, got its
cross-reference table as Item 1. Measured 2026-11-14 over 414 filings (the
fixtures and Max's EDGAR cache): the fallback took 84 fewer table rows, four
20-Fs (SAP, HDFC Bank, Shell, BP) lost Items that were index rows, and no filing
gained an Item.

The rule misreads an asset-backed issuer's 10-K. Such a filer may omit most
Items under General Instruction J and list them in one table per Part, titles
only. That table is the omitted Items' text, not an index, but it has an
index's shape, so the Item it used to start is lost: upstream's fixture
`tests/fixtures/parity_gate/10-K/0001193125-21-101193.html` loses Items 1, 5
and 10, and upstream's slow tests in `tests/meta` fail on that filing. The rule
stays as it is: on 2026-11-14 no filing Max had staged from EDGAR mentioned
General Instruction J.

## Installation and checks

After a fork edit, reinstall in the consumer:

```bash
cd ~/workspace/max
uv sync --reinstall-package edgartools
```

A plain `uv sync` can reuse a cached wheel. Focused offline source tests are in
`tests/test_section_source_positions.py`, `tests/documents/test_toc_agents.py`,
`tests/test_filing_anchor_integrity.py`, and the
`TestMakeSectionKeyValidity`/`TestTenQUnaffected` classes in
`tests/issues/regression/test_issue_836_spurious_part_iv_items.py`.

Consumer checks are in Max's `tests/test_edgar.py` and
`tests/test_edgar_partition.py`, plus the final correctness gates in
`tests/test_edgar_closure.py`. Its fixture audit is:

```bash
cd ~/workspace/max
uv run scripts/edgar_audit.py --fixtures ~/workspace/edgartools/tests/fixtures/html
```

For an upstream update, rebase the fork, inspect changes to these interfaces,
reinstall it in Max, and run the renderer and consumer checks before use.
