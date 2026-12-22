import sys; sys.argv=['x']
exec(open('hand.py').read().split("n=app();")[0])
for car in ("H2","battery","PHS"):
    n=build(); n.add("Carrier",car); n.storage_units["carrier"]=car
    print(car, list(W.batteries(n,SolverConfig(discount_rate=.07,inflation_rate=.02,finance={"replacement_rule":"part_lifetimes"}))))
