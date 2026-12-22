* Fix(pypsa-gui): The Energy Hub redundancy table loads again. A study whose spare battery has no stated fixed O&M share for its energy part made ``GET /api/results/eh_redundancy`` answer 500; the share is now null (missing). Studies saved before this fix open too.

* Fix(gridspine): A refused PowerFactory DGS or PLEXOS import names only the uploaded file, not the server's temporary folder.
