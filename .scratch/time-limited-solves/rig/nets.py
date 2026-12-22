# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
import sys, os
sys.path[:0]=[os.environ['B']]; os.chdir(os.environ['B'])
import tests.test_time_limited_solves as t
o=os.environ['S']+'/shots/'
for f,n in (('lp',t._network()),('op',t._flat(uc=True)),('mip',t._many_units())):
    n.buses['x']=10.0; n.buses['y']=50.0; n.export_to_netcdf(o+f+'.nc')
