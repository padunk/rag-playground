# 09: Eval — RAGAS "Score this run"

**What to build:** On demand, the user scores a Run's quality without any golden answers. They click "Score this run"; the backend computes reference-free RAGAS metrics using the user's own LLM as judge, and the scores attach to that immutable Run so they show up in history and in two-up compare. Scoring is off by default because it costs extra calls on the user's key.

**Blocked by:** 07

**Status:** done

- [x] Reference-free RAGAS metrics — faithfulness, context relevance, answer relevance — computed for a Run from its query + retrieved context + answer (D5, D15).
- [x] Judge is the same BYO provider the run used (D15, D9); no scoring happens unless the user explicitly triggers it (default off) (D15).
- [x] Scores are written onto the existing immutable Run and surface in run history + two-up compare (D12).
- [x] UI "Score this run" action with cost-aware copy (extra LLM calls on the user's key) and clear in-progress / failure states.
- [x] pytest covers metric computation and attachment to a Run using a stubbed judge.
