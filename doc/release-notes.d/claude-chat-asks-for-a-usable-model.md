* Fix(pypsa-gui): The chat asks you to choose when the chosen model profile can't be used.

* Fix(pypsa-gui): Until this version, a model profile with the protocol “Anthropic-compatible” and an address of its own sent its key and its conversations to Anthropic instead of that address; if you have such a profile, replace its key with its provider.
