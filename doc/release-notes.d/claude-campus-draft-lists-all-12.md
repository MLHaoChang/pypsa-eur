* Bug(GridSpine): The campus draft leaves out an element that is switched off (`active` False); it was drafted as if in service, so an idle genset raised the fault level. A bus that only switched-off branches reach is left out with everything on it, and a connection point like that is refused by name. A unit switched off after the draft counts as out of service in the campus study.

* Bug(GridSpine): The grid import of a campus counts every Line, Transformer and Link at the connection point, and the loads, generation and storage on that bus. When any Link was there, only the Links counted. No template's import changes.

* Feat(GridSpine): The campus draft lists each element it does not read: Transformers, shunts, Stores, and a Link's extra ports on an electrical bus with their largest MW. It also checks that units, import and losses balance in every hour, and otherwise names the worst hour and its MW. Without a solve it says that the balance was not checked.
