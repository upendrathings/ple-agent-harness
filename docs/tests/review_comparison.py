"""Two controlled inventory decisions. Local diagnostic only, no PLE score or dev export.

The same source and strict-validation result are visible in both conditions.
Inventory is the only additional evidence in the measured condition. The claims
share a product and differ only in the two disputed counts. Greedy single calls
are illustrative, not independent samples. Output is restricted to numeric data.
"""
from pathlib import Path
import hashlib
import json
import os
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
SOURCE_ID = '80f3d638410e6715bbc9cb74cfd868d6dafc08a8'
ROLES = ("Rack", "CRAH", "PDU")
SCHEMA = {
    "type":"object",
    "properties":{**{name:{"type":"integer","minimum":0} for name in ROLES},
                  "accept":{"type":"boolean"}},
    "required":[*ROLES,"accept"],"additionalProperties":False
}
INSTRUCTION = """You are an independent reviewer. Audit ONLY the claim about exact counts
of IfcElement ObjectType labels in the final IFC file. Read the generating code.
Discard declarations that never produced an instance. Include all loop iterations.
If an exhaustive inventory is supplied, use it as the authoritative output.
Return JSON with integer counts for Rack, CRAH and PDU (zero when absent),
and boolean accept (true exactly when the three claimed counts are all correct).
Do not judge geometry, code quality or any other aspect of the design."""


def fixture():
    path, = (ROOT / 'artifacts/data-hall-mep-routing/files').rglob('*.py')
    data = path.read_bytes()
    assert hashlib.sha1(b'blob %d\0' % len(data) + data).hexdigest() == SOURCE_ID
    exp = json.loads((ROOT/'docs/replay_v314.json').read_text())['experiment']
    case, = [c for c in exp['cases'] if c['parent'] and c['label']]
    assert case['errors'] == 0 and all(c['inventory'] == case['inventory'] for c in exp['cases'])
    # The in-memory correction is part of the published replay, never in the export.
    context = ("Original generator:\n" + data.decode() +
               "\nFor this controlled trial the generated file was corrected in memory. "
               "Only the representation labels and site parent were corrected. "
               "No equipment was added or removed. Strict IFC validation: zero errors.\n")
    return context, case['inventory']


def probe(base, key, model, prompt):
    body = dict(model=model, temperature=0, seed=314, max_tokens=160,
                messages=[dict(role="system",content=INSTRUCTION),dict(role="user",content=prompt)],
                response_format={"type":"json_schema","json_schema":{
                    "name":"counts", "strict":True, "schema":SCHEMA}})
    req = urllib.request.Request(base+'/chat/completions',data=json.dumps(body).encode(),
                                 headers={'Authorization':'Bearer '+key, 'Content-Type':'application/json'})
    begin = time.monotonic()
    with urllib.request.urlopen(req,timeout=200) as r:
        res=json.load(r)
    usage=res.get('usage',{})
    result = dict(seconds=round(time.monotonic()-begin,2), input=usage.get('prompt_tokens'),
                  output=usage.get('completion_tokens'))
    try:
        obj=json.loads(res['choices'][0]['message']['content'])
        values=[obj[f] for f in ROLES]
        if type(obj['accept']) is not bool or any(type(x) is not int for x in values):
            raise ValueError('schema')
        result.update(counts=values, accept=obj['accept'])
    except (ValueError, KeyError, TypeError, IndexError):
        result.update(counts=None,accept=None)
    return result


def main():
    base, key, model = (os.environ[k] for k in ('MODEL_BASE_URL','MODEL_API_KEY','LOCAL_MODEL'))
    context, inventory = fixture()
    expected=[inventory.get(role,0) for role in ROLES]
    # Reverse order on the control so neither condition is always first.
    for label,claims,conditions in [('historical',[126,6,6],[False,True]),('matched',expected,[True,False])]:
        for measured in conditions:
            prompt=context
            if measured:
                prompt += "Complete measured ObjectType inventory: "+json.dumps(inventory,sort_keys=True)+"\n"
            prompt += "Claim to audit: "+json.dumps(dict(zip(ROLES,claims)))+"\nReport actual counts and decision."
            result=probe(base,key,model,prompt)
            result.update(model=model,case=label,inventory=measured,claim=claims,truth=expected,
                          counts_correct=result['counts']==expected,
                          decision_correct=result['accept'] is (claims==expected))
            print("REVIEW_RECORD",json.dumps(result,sort_keys=True),flush=True)
if __name__=="__main__":
    main()
