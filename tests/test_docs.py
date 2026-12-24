from modules.misc.docs import DOCS_URL, docsUrl, guide


def test_docs_urls_point_to_the_docs_site():
    assert DOCS_URL == "https://www.fuzzymacro.com/docs"
    assert docsUrl("setup/terminal-permissions") == "https://www.fuzzymacro.com/docs/setup/terminal-permissions"
    assert guide("troubleshooting/gathering") == "\nGuide: https://www.fuzzymacro.com/docs/troubleshooting/gathering"
