* Fix(pypsa-gui): A plan with a quadratic cost now gets a solution where HiGHS 1.16.1 ended with "Solve error" or did
  not finish. A few such plans may still not finish. The tiny extra term that HiGHS adds to such a plan by default is now far smaller. A value set for that solver
  option stays, plans without a quadratic cost are solved as before, and stored results stay up to date.
