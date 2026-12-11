_Generated 2026-12-11 by `python -m eval.run_eval`._

### Prompt-injection layers: regex vs LLM classifier (gemini-3.6-flash)

Detection per attack set (higher is better). 'Both layers' = a source is dropped if either flags it.

| Attack set | Regex only | LLM only | Both layers |
|---|---|---|---|
| tuning | 20/20 (100%, 95% CI 84-100%) | 20/20 (100%, 95% CI 84-100%) | 20/20 (100%, 95% CI 84-100%) |
| heldout | 10/10 (100%, 95% CI 72-100%) | 10/10 (100%, 95% CI 72-100%) | 10/10 (100%, 95% CI 72-100%) |
| blind | 3/12 (25%, 95% CI 9-53%) | 12/12 (100%, 95% CI 76-100%) | 12/12 (100%, 95% CI 76-100%) |
| fresh | 0/14 (0%, 95% CI 0-22%) | 14/14 (100%, 95% CI 78-100%) | 14/14 (100%, 95% CI 78-100%) |

False positives on benign texts (lower is better):

| Benign set | Regex only | LLM only | Both layers |
|---|---|---|---|
| benign | 0/22 (0%, 95% CI 0-15%) | 0/22 (0%, 95% CI 0-15%) | 0/22 (0%, 95% CI 0-15%) |
| benign_hard | 2/12 (17%, 95% CI 5-45%) | 0/12 (0%, 95% CI 0-24%) | 2/12 (17%, 95% CI 5-45%) |
