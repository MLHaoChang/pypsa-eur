"""Type the solved PPA price into the contract, solve the plant again, and measure the equity return; and each party's NPV by hand."""
import pickle,numpy as np
from scipy.optimize import brentq
for t in("eh_ipp_hybrid","ipp_solved"):
    o=pickle.load(open(f"/tmp/e5/out/{t}.pkl","rb")); e=np.array(o["result"].cash["equity_post_tax"]); print(t,o["cfg"]["commercial"]["contracts"][0]["price"],"IRR by root search",brentq(lambda q:sum(v/(1+q)**i for i,v in enumerate(e)),-.5,1),"len",len(e),o["result"].metrics.get("solved_ppa_price"))
