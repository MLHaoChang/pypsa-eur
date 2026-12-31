"""The shared shapes of a project: one module per shape, computed from the network on each read.

A shape module defines ``KIND`` and ``read(source)``; ``services.shapes.source`` finds it by that name. Pages and
the assistant read shapes. No engine imports this package, so no figure can change through it.
"""
