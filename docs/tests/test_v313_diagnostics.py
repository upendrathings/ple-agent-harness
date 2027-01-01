#!/usr/bin/env python3
"""No-model regression: status clipping must not erase a proven hard error."""
import pathlib, sys, asyncio
ROOT=pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
import harness as H

filler='\n'.join('advisory information: '+('x'*120) for _ in range(100))
for line, token in [('HYGIENE: FORMULA ERROR: x.xlsx: #REF!', 'FORMULA ERROR:'), ('/tmp/a.zip  123 bytes  archive: CORRUPT bad', 'CORRUPT '), ('/tmp/a.py  123 bytes  py_compile: FAIL SyntaxError', 'py_compile: FAIL')]:
    raw=filler+'\n'+line+'\n'+filler
    assert token in H.det_error_hits(raw)
    assert token not in H.det_error_hits(H.clip(raw,4000))
    assert token in H.det_error_hits(H._clip_diagnostics(raw,4000))
    assert len(H._clip_diagnostics(raw,4000)) < 4500
assert 'MISSING:' in H._clip_diagnostics(filler+'\nMISSING: output/a.zip\n'+filler,4000)
assert 'no deliverable files found' in H._clip_diagnostics(filler+'\n(no deliverable files found yet)\n'+filler,4000)
assert not H.has_det_error(H._clip_diagnostics(filler+'\nChecked CORRUPT archives: 0\n'+filler,4000))
assert not H.has_det_error('CONTRACT VERIFICATION PASS: /tmp/check.py exited 0\nPLE_CLIPPED_DIAGNOSTICS: ["FORMULA ERROR:"]')

class S:
    workdir='/tmp'
    async def exec(self, cmd, timeout_sec=None):
        return {'output':filler+'\nMISSING: output/a.zip\nHYGIENE: FORMULA ERROR: x.xlsx\n'+filler,'exit_code':0}

async def main():
    text=await H.deliverable_status(S(),H.Recon())
    assert H.has_det_error(text) and 'MISSING:' in text

asyncio.run(main())
print('PASS: hard-error types and missing signals survive clipping; advisory and passing contract text stay non-blocking')
