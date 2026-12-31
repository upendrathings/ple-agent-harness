# v3.9 Kaggle Writeup Body Changes

Apply these exact replacements to the live Kaggle writeup body so it matches commit `ec45bd721a0901ee810355bab61fa5e2f4d961b3` (`main`).

## Change 1 — Header Commit SHA

**OLD:**
```markdown
- **Commit SHA (`main`):** `d7f1393d6002d00a649edd4ff40efb42f5ef0fa7`
```

**NEW:**
```markdown
- **Commit SHA (`main`):** `ec45bd721a0901ee810355bab61fa5e2f4d961b3`
```

## Change 2 — Section 5 Commit SHA & v3.9 Sentence

**OLD:**
```markdown
Reproducible from `https://github.com/upendrathings/ple-agent-harness` (commit `d7f1393d6002d00a649edd4ff40efb42f5ef0fa7`):
- **Regression Suite:** `test_v31`–`test_v38` all pass (catching the 130 `IfcBlock/SweptSolid` mismatches on `v3.5` MEP, non-entity items on `v2` DCSM, stub IFCs, `#REF!/#DIV/0!` cells, header-only sheets, native MCP, and parallel reads, with 0 false positives on references and exported artifacts). In `v3.7`, 18/18 fault-injection and live Docker MCP tests (429/500/503, resets, slow-stream timeouts, malformed JSON/args, compaction, tool loops, and 141-tool MCP routing) pass; `v3.8` adds exit-137 OOM diagnostics, 900s stream-idle timeout, deep `thought_signature` preservation, 820k-token proactive compaction, and `/tmp/ple_verify_all.py` contract checks (5/5 tests pass).
```

**NEW:**
```markdown
Reproducible from `https://github.com/upendrathings/ple-agent-harness` (commit `ec45bd721a0901ee810355bab61fa5e2f4d961b3`):
- **Regression Suite:** `test_v31`–`test_v38` all pass (catching the 130 `IfcBlock/SweptSolid` mismatches on `v3.5` MEP, non-entity items on `v2` DCSM, stub IFCs, `#REF!/#DIV/0!` cells, header-only sheets, native MCP, and parallel reads, with 0 false positives on references and exported artifacts). In `v3.7`, 18/18 fault-injection and live Docker MCP tests (429/500/503, resets, slow-stream timeouts, malformed JSON/args, compaction, tool loops, and 141-tool MCP routing) pass; `v3.8` adds OOM diagnostics, long-thinking timeouts, signature preservation, token-based compaction, and contract checks. `v3.9` adds dynamic native MCP projection for >40-tool servers (top-30 relevant tools native, `mcp_bind_tools`, cap 40) and a skeptical reviewer auditing `/tmp/ple_verify_all.py` constraint coverage.
```
