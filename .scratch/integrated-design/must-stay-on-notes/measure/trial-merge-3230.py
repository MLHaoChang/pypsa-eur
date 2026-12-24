import re,sys
def res(P, picks):
    s=open(P).read(); i=[0]
    def f(m):
        c=picks[i[0]]; i[0]+=1
        return m[1] if c=="o" else m[2] if c=="t" else m[1]+m[2] if c=="b" else c
    s=re.sub(r"<<<<<<< HEAD\n(.*?)=======\n(.*?)>>>>>>> \w+\n",f,s,flags=re.S); assert i[0]==len(picks),i
    open(P,"w").write(s); return s
P="services/adequacy/rare_outages.py"
s=res(P,["b","b",'''def _all_certain(inputs, areas, rare) -> tuple:
    for line in rare:
        inputs, areas = _with_certain(inputs, areas, line.place)
    return inputs, areas


def draw_chances(inputs, areas=()):
    """Per period, the chance that one draw holds an outage of each thing that can fail, except a pocket's feeders."""
    for _name, _kind, chain, _place, members in _chains(inputs, areas):
        yield _period_chances(inputs, chain, members)


def _period_chances(inputs, chain, members) -> list[float]:
    """In the counted hours alone, without a run-up."""
    return [
        _touched(inputs, chain, k, 0)
        if not members or any(_serves(u, start, end) for u in members)
        else 0.0
        for k, (_label, start, end) in enumerate(inputs.periods)
    ]


def rare_outages(
    inputs, n_samples: int, *, areas=(), least=MIN_DRAWN
) -> list[RareOutage]:
    """Everything ``n_samples`` draws hold too few outages of: fewer than ``least`` expected in a period."""
''','''        counted = [
            p if 0.0 < n * p < least else 0.0
            for p in _period_chances(inputs, chain, members)
        ]
        if any(counted):
            needed = math.ceil(least / min(p for p in counted if p > 0.0))
''','''        run_of_it, [line] = alone
        ends = _upper_ends(raise_upper_end(run_of_it, rare[i + 1 :], inputs), inputs)
        rare[i] = _at_most(line, ends)
    return rare
'''])
s=s.replace("_joint_chance","joint_chance"); open(P,"w").write(s)
res("tests/test_run_profile_h2_hub.py",["t"])
T="tests/test_adequacy_rare_feeder_states.py"; t=open(T).read(); t=re.sub(r"(?<!the)_joint_chance","joint_chance",t); open(T,"w").write(t)
