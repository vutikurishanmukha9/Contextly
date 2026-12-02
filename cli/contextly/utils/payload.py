import html
import re


_CONTEXT_TAG = re.compile(r"</?\s*context_pack\b[^<>]*>", re.IGNORECASE)


def fuse_context(intelligence: str, pack: str, name: str) -> str:
    """Wrap a pack and escape embedded context delimiters in both layers."""
    def escape_tag(match: re.Match) -> str:
        return html.escape(match.group(), quote=False)

    intelligence = _CONTEXT_TAG.sub(escape_tag, intelligence)
    pack = _CONTEXT_TAG.sub(escape_tag, pack)
    return f'{intelligence}\n\n<context_pack name="{html.escape(name)}">\n\n{pack}\n\n</context_pack>\n'
