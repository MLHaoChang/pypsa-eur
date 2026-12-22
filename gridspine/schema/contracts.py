"""Stage-boundary contracts. Every artifact crossing a gridspine stage
boundary is validated here; stages never import each other's internals."""


class ContractError(ValueError):
    """An artifact violates its stage-boundary contract."""


#: How many characters of a refused value a message quotes.
QUOTED_CHARS = 64


def quoted(value) -> str:
    """``value`` for a refusal's text: its ``repr``, cut to ``QUOTED_CHARS`` characters
    with its type and length when longer, so a hostile value never fills a log."""
    try:
        text = repr(value)
    except (ValueError, RecursionError):  # an int too long to print, or nested too deep
        return f"a {type(value).__name__} that cannot be printed"
    if len(text) <= QUOTED_CHARS + 2:  # a 64-digit hash and its quotes
        return text
    return f"{text[:QUOTED_CHARS]}... ({type(value).__name__}, {len(text)} characters)"
