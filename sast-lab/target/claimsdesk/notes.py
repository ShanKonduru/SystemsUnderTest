"""Adjuster notes are written in Markdown and rendered for the claim file."""

from markupsafe import escape


def _paragraphs(text: str) -> list[str]:
    return [p.strip() for p in text.split("\n\n") if p.strip()]


def render_note(text: str) -> str:
    return "".join(_render_block(p) for p in _paragraphs(text))


def _render_block(block: str) -> str:
    if block.startswith("# "):
        return f"<h3>{escape(block[2:])}</h3>"
    return f"<p>{escape(block)}</p>"
