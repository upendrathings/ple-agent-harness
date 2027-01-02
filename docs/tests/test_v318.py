"""Compare both deterministic tools against independent enumeration."""
import asyncio
import itertools
import json
import random
import sys
import tempfile
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import harness as H

rng = random.Random(318)
def box():
    start = [rng.randint(-6,6) for _ in range(3)]
    return start+[x+rng.randint(1,7) for x in start]

def interval():
    return sorted(rng.choices(range(-4,5),k=2))

def shift_case():
    moving = [box() for _ in range(rng.randint(1,4))]
    fixed = [box() for _ in range(rng.randint(0,8))]
    axis = rng.randrange(3)
    gap = rng.randrange(4)
    bounds = interval()
    def clear(d):
        for a in moving:
            moved = [x + d*(i%3 == axis) for i,x in enumerate(a)]
            for b in fixed:
                if max(max(moved[i]-b[i+3], b[i]-moved[i+3]) for i in range(3)) < gap:
                    return False
        return True
    options = [d for d in range(bounds[0],bounds[1]+1) if clear(d)]
    result = H.geometry_plan(dict(mode='shift',moving=moving,fixed=fixed,axis=axis,bounds=bounds,gap=gap))
    assert result['feasible'] == bool(options)
    if options:
        assert result['shift'] == min(options,key=abs)
    return bool(options)

def cover_case():
    windows = [interval() for _ in range(rng.randrange(8))]
    allowed = [interval() for _ in range(rng.randrange(4))]
    legal = [x for x in range(-4,5) if any(l<=x<=r for l,r in allowed)]
    def covers(points):
        return all(any(a<=x<=b for x in points) for a,b in windows)
    n = next((k for k in range(len(legal)+1)
              if any(covers(p) for p in itertools.combinations(legal,k))),None)
    result = H.geometry_plan(dict(mode='cover',windows=windows,allowed=allowed))
    assert result['feasible'] == (n is not None)
    if n is not None:
        hits = result['centers']
        assert set(hits)<=set(legal) and len(hits)==n and covers(hits)
    return n is not None

async def tool_test():
    session = type("S", (), {"instruction":"prepare memo"})()
    tools = H.Tools(session,H.Recon())
    assert H.GEOMETRY not in tools.specs(False)
    session.instruction = "Check IFC4 routing"
    assert all(H.GEOMETRY in tools.specs(r) for r in (True,False))
    async def read(path):
        assert path == "input.json"
        return b'{"mode":"cover","windows":[[0,5],[4,9]],"allowed":[[3,4]]}',{}
    session.read_bytes = read
    answer = await tools.run("geometry_plan",{"problem":"input.json"},True)
    assert json.loads(answer)["centers"]==[4]
    for invalid in ['{}','{"mode":"cover","windows":[[4,1]],"allowed":[]}',
                    '{"mode":"cover","windows":[],"allowed":[[true,7]]}']:
        assert (await tools.run("geometry_plan",{"problem":invalid},False)).startswith("error:")

if __name__ == '__main__':
    asyncio.run(tool_test())
    for f in (shift_case,cover_case):
        ok = sum(f() for _ in range(3000))
        print(f.__name__, "3000 matches against exhaustive search.",ok,"feasible,",3000-ok,"infeasible.")
