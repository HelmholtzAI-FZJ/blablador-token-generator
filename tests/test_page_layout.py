from pathlib import Path

import pytest

TEMPLATES = Path(__file__).resolve().parent.parent / "app" / "templates"


@pytest.mark.parametrize("name", ["login_local", "error", "course_join", "key_request"])
def test_centered_pages_stack_documentation_link_below_card(name):
    css = (TEMPLATES / f"{name}.html").read_text()
    body = css[css.index("body {"):]
    body = body[:body.index("}")]
    assert "display: flex;" in body
    assert "flex-direction: column;" in body
