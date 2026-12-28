* The datasets `scigrid_gas` and `copernicus_land_cover` are downloaded from data.pypsa.org by default instead of zenodo.org. The files are the same, but both are downloaded once more (21 MB and 1.7 GB). To keep the original address, set `source: primary` for the dataset under `data:`.

* Fix: The data.pypsa.org address of `copernicus_land_cover` v3.0.1 in `data/versions.csv` names the file, not only its folder.
