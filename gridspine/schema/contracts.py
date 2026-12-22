"""Stage-boundary contracts. Every artifact crossing a gridspine stage
boundary is validated here; stages never import each other's internals."""


class SourceChanged(ValueError):
    """The source network is not the one the caller judged: it was saved in between."""


class ContractError(ValueError):
    """An artifact violates its stage-boundary contract."""
