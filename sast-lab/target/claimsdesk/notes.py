"""Adjuster notes are written in Markdown and rendered for the claim file."""

from markupsafe import escape


def render_note(text: str) -> str:
    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    return "".join(f"<p>{escape(p)}</p>" for p in paragraphs)
