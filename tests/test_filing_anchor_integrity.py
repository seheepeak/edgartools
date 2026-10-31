"""Filing identifiers survive text cleanup; numbered notes are not SEC Items."""
import pytest
from lxml import html

from edgar.documents import ParserConfig
from edgar.documents.parser import HTMLParser
from edgar.documents.processors.preprocessor import HTMLPreprocessor
from edgar.documents.utils.toc_analyzer import TOCAnalyzer

pytestmark = pytest.mark.fast


def _labels(rows, form='10-K'):
    """The Item label TOC analysis reads off each link in a table of these rows."""
    tree = html.fromstring('<table>' + rows + '</table>')
    return [TOCAnalyzer(form=form)._extract_preceding_item_label(link) for link in tree.xpath('.//a')]


@pytest.mark.parametrize('track', [False, True])
def test_text_normalization_keeps_attribute_values(track):
    markup = ('<html><body><h2 id="Item1.Business" data-value="A  &nbsp; B > C.D">'
              'Item 1.Business</h2><a href="#Item1.Business" name="legacy  A.B">Business</a>'
              '<p>First.Second , third.</p></body></html>')
    before = html.document_fromstring(markup)
    processed = HTMLPreprocessor(ParserConfig(track_source=track)).process(markup)
    after = html.document_fromstring(processed)
    for selector in ('.//h2','.//a'):
        assert before.find(selector).attrib == after.find(selector).attrib
    assert 'First. Second, third.' in after.text_content()


def test_anchor_positions_resolve_in_both_tracking_modes():
    markup = ('<html><body><table>'
              '<tr><td><a href="#Item1.Business">Item 1. Business</a></td></tr>'
              '<tr><td><a href="#Item2.Properties">Item 2. Properties</a></td></tr>'
              '</table><h2 id="Item1.Business">Item 1. Business</h2><p>Operations</p>'
              '<h2 id="Item2.Properties">Item 2. Properties</h2><p>Buildings</p></body></html>')
    normal = HTMLParser(ParserConfig(form='10-K',extract_xbrl=False)).parse(markup)
    tracked = HTMLParser(ParserConfig(form='10-K',extract_xbrl=False,track_source=True)).parse(markup)
    assert set(normal.sections) == set(tracked.sections)
    assert normal.to_markdown() == tracked.to_markdown()
    headings = sorted(element.text_content()
                      for bound in tracked._get_section_extractor().section_boundaries.values()
                      for element in tracked.source_tree.xpath('//*[@id=$anchor]', anchor=bound.anchor_id))
    assert headings == ['Item 1. Business', 'Item 2. Properties']


def test_note_index_heading_applies_after_introductory_rows():
    intro = '<tr><td>Financial overview</td></tr>'*5
    markup = ('<html><body><table>'+intro+'<tr><td>Notes on financial statements</td></tr>'
              '<tr><td>1.</td><td>Accounting policies</td><td><a href="#n1">160</a></td></tr>'
              '<tr><td>3.</td><td>Business combinations</td><td><a href="#n3">182</a></td></tr>'
              '</table><h2 id="n1">1. Accounting policies</h2><h2 id="n3">3. Business combinations</h2></body></html>')
    assert TOCAnalyzer(form='20-F').analyze_toc_structure(markup) == {}


def test_page_footer_number_does_not_label_a_prose_reference():
    assert _labels('<tr><td>2</td><td>Annual report</td>'
                   '<td>See glossary on page <a href="#glossary">375</a></td></tr>', '20-F') == ['']
    # A number column in a real bare-number Item index remains valid.
    assert _labels('<tr><td>1</td><td><a href="#business">Business</a></td></tr>') == ['Item 1']


@pytest.mark.parametrize('prefix,expected', [('Also see ', False), ('Please refer to ', False), ('Item 3. ', True), ('', True)])
def test_inline_heading_keeps_its_reference_context(prefix, expected):
    from edgar.documents.document import Document
    from edgar.documents.extractors.pattern_section_extractor import SectionExtractor
    from edgar.documents.nodes import HeadingNode, ParagraphNode, SectionNode, TextNode
    root = SectionNode()
    paragraph = ParagraphNode()
    root.add_child(paragraph)
    paragraph.add_child(TextNode(content=prefix))
    heading = HeadingNode(content='Risk factors')
    paragraph.add_child(heading)
    paragraph.add_child(TextNode(content=' on page 67 for further information.'))
    document = Document(root=root)
    candidates = SectionExtractor('20-F')._find_section_headers(document)
    assert any(node is heading for node, _, _ in candidates) == expected


def test_linked_notes_entry_does_not_change_the_item_index_scope():
    labels = _labels('<tr><td>Item</td><td>Title</td><td>Page</td></tr>'
                     '<tr><td></td><td><a href="#notes">Notes to Consolidated Financial Statements</a></td></tr>'
                     '<tr><td>10.</td><td><a href="#directors">Directors</a></td></tr>')
    assert labels[-1] == 'Item 10'


def test_item_title_with_a_reference_is_not_a_page_footer():
    assert _labels('<tr><td>10.</td>'
                   '<td><a href="#directors">Directors: refer to proxy statement</a></td></tr>') == ['Item 10']


def test_note_column_on_the_first_row_is_not_an_item_number():
    assert _labels('<tr><td>Note</td><td>1</td><td>Basis of presentation</td>'
                   '<td><a href="#note1">11</a></td></tr>', '10-Q') == ['']


@pytest.mark.parametrize('subrow', ['Notes to Consolidated Financial Statements', 'Exhibits'])
@pytest.mark.parametrize('track', [False, True])
def test_unlinked_toc_subrows_preserve_nonstandard_item_titles(subrow, track):
    rows = '<tr><td>Item</td><td>Title</td><td>Page</td></tr>'
    rows += '<tr><td>8</td><td>Financial statements</td><td><a href="#i8">90</a></td></tr>'
    rows += f'<tr><td></td><td>{subrow}</td><td>91</td></tr>'
    rows += ''.join(f'<tr><td>{n}</td><td>Disclosure category {n}</td>'
                    f'<td><a href="#i{n}">{100+n}</a></td></tr>' for n in range(9, 16))
    source = '<html><body><h1>Annual report</h1><table>' + rows + '</table>'
    source += ''.join(f'<h2 id="i{n}">Disclosure category {n}</h2>'
                      f'<p>UNIQUE-DISCLOSURE-{n}. This passage belongs to this section.</p>'
                      for n in range(8, 16))
    source += '</body></html>'
    document = HTMLParser(ParserConfig(form='10-K', extract_xbrl=False, track_source=track)).parse(source)
    items = {section.item: section for section in document.sections.values()}
    assert set(items) == {str(n) for n in range(8, 16)}
    for n in range(8, 16):
        assert f'UNIQUE-DISCLOSURE-{n}' in items[str(n)].text()


def test_numbered_exhibits_title_is_not_an_exhibit_number_column():
    assert _labels('<tr><td>15</td><td>Exhibits</td><td><a href="#item15">150</a></td></tr>') == ['Item 15']


def test_unlinked_notes_row_after_listed_items_keeps_the_later_items():
    rows = ''.join(f'<tr><td>{n}</td><td><a href="#i{n}">Title {n}</a></td><td>{80 + n}</td></tr>'
                   for n in range(1, 9))
    rows += '<tr><td colspan="2">Notes to Consolidated Financial Statements</td><td>91</td></tr>'
    rows += ''.join(f'<tr><td>{n}</td><td><a href="#i{n}">Title {n}</a></td><td>{90 + n}</td></tr>'
                    for n in (9, 10))
    assert _labels(rows) == [f'Item {n}' for n in range(1, 11)]


def test_title_first_exhibits_row_is_an_item_entry():
    rows = ''.join(f'<tr><td>Title {n}</td><td>{n}</td><td><a href="#t{n}">{10 * n}</a></td></tr>'
                   for n in range(1, 15))
    rows += '<tr><td>Exhibits</td><td>15</td><td><a href="#t15">150</a></td></tr>'
    assert _labels(rows) == [f'Item {n}' for n in range(1, 16)]


_CROSS_REFERENCE = ('<table>'
                    '<tr><td>Item 1.</td><td>Identity of Directors, Senior Management and Advisers</td><td>n/a</td></tr>'
                    '<tr><td>Item 2.</td><td>Offer Statistics and Expected Timetable</td><td>n/a</td></tr>'
                    '<tr><td>Item 3.</td><td>Key Information</td><td>14-15, 76</td></tr></table>')
_ONE_ITEM_LAYOUT = '<table><tr><td>ITEM 1A.</td><td>RISK FACTORS</td></tr></table>'
_ITEMS_WITH_TEXT = ('<table><tr><td>Item 2.02</td><td>Results of Operations and Financial Condition.</td></tr>'
                    '<tr><td colspan="2">' + 'On May 1 the company reported its results for the quarter. ' * 5
                    + '</td></tr><tr><td>Item 9.01</td><td>Financial Statements and Exhibits.</td></tr></table>')


@pytest.mark.parametrize('table,form,heading', [
    (_CROSS_REFERENCE, '20-F', None),
    (_ONE_ITEM_LAYOUT, '10-K', 'ITEM 1A. RISK FACTORS'),
    (_ITEMS_WITH_TEXT, '8-K', 'Item 2.02 Results of Operations and Financial Condition.'),
])
def test_a_table_that_lists_items_heads_none_of_them(table, form, heading):
    from edgar.documents.extractors.pattern_section_extractor import SectionExtractor
    from edgar.documents.table_nodes import TableNode
    body = ('<html><body><p>Annual report</p>' + table + '<p>' + 'Text of the report. ' * 20
            + '</p></body></html>')
    document = HTMLParser(ParserConfig(form=form)).parse(body)
    heads = [text for node, text, _ in SectionExtractor(form)._find_section_headers(document)
             if isinstance(node, TableNode)]
    assert heads == ([heading] if heading else [])
