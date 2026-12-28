"""The phone More screen: three functions with counts, then the utilities."""
from freeda_core.ihsan_personas.ui.surfaces.more import MORE_UTILITIES, render_more, validate_more_html


def test_holds_the_contract():
    html = render_more({"investments": 3, "governance": 1, "my-office": 0})
    assert validate_more_html(html) == []


def test_counts_need_the_ceo_only():
    html = render_more({"investments": 3, "governance": 1, "my-office": 0})
    assert 'data-count="3"' in html and 'data-count="1"' in html and 'data-count="0"' in html


def test_utilities_in_spec_order():
    html = render_more({})
    positions = [html.index(e) for e in MORE_UTILITIES]
    assert positions == sorted(positions)


def test_files_and_documents_opens_sharepoint():
    html = render_more({})
    row_start = html.index('data-entry="Files and documents"')
    assert 'data-external="sharepoint"' in html[row_start:row_start + 80]


def test_function_swatches_carry_the_three_colours():
    html = render_more({})
    assert "#185FA5" in html and "#0F6E56" in html and "#EF9F27" in html


def test_utilities_never_precede_functions():
    html = render_more({})
    assert html.index("Board portal") > html.index('class="more-function"')
