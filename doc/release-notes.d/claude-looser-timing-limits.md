* Test(pypsa-gui): backend tests that guard against waiting on a lock, a gate or a worker now check who still holds it, or wait on the thread, so a busy runner no longer fails them.
