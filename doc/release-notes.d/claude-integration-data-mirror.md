* Data: The HERA test cutout is now a dataset of its own, `hera_test_cutout`, and is read from the PyPSA archive by default. Its rule used to name a Zenodo URL.

* CI: The overnight, myopic and scenarios test configs read the SciGRID gas data from the PyPSA archive, because Zenodo refuses the downloads of the Integration jobs. The default configuration is unchanged.
