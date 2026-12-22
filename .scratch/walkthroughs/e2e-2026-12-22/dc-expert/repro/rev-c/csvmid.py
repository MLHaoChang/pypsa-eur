import pandas as pd
from services.solver.load_smoothing import schedule_csv
f=pd.DataFrame({'load_mw':[1.,2.],'bess_mw':[0.,0.],'poc_mw':[1.,2.]},index=pd.to_datetime(['2030-01-01 00:00','2030-07-01 00:00']))
print(schedule_csv(f))
