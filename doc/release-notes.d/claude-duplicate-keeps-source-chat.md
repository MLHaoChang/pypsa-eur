* Fix(pypsa-gui): Duplicating a project, or saving it under a new name, no longer takes the chat history out of the original. The original keeps its chat and the new project gets a copy. Before, anyone who could open a shared project, even as a viewer, could remove its chat for everyone this way.

* Fix(pypsa-gui): Overwriting an existing project replaces its whole chat history. Before, part of the overwritten project's chat could stay behind and show up in the new one.

* Fix(pypsa-gui): When the assistant asks to overwrite a saved project, its approval card now says that the project's chat history is replaced too, unless it is the open project.
