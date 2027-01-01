* Test(pypsa-gui): The sign-in, tenancy and unclaimed-import tests use their own database files, so a worker thread left over from an earlier test can no longer roll back their rows.
