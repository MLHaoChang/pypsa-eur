"""The price outlook: one path a year for gas, CO2 and power, joined from three publishers.

Each publisher's values stand once, in its own file beside this one, as published (unit, money
year, label, licence). ``rule.json`` holds what this library adds: the money year of the path, the
conversions, the assumptions and which publisher counts in which years. ``outlook.joined`` reads them and
gives the path in EUR of that money year. Nothing reads the path yet; it changes no result.

A year's ``kind`` says what the value is: ``futures`` and ``projection`` are a publisher's value
converted; ``joined line`` (a straight line between two publishers) and ``own middle`` (the middle
of two publishers) are assumptions of this library and are named so wherever a figure is shown.
A year without a value is absent from the path, never zero.
"""
