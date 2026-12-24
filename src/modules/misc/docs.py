DOCS_URL = "https://www.fuzzymacro.com/docs"


def docsUrl(page):
    return f"{DOCS_URL}/{page}"


def guide(page):
    """Line to append to an error message so people land on the fix."""
    return f"\nGuide: {docsUrl(page)}"
