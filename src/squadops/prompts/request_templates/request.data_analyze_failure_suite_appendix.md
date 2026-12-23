---
template_id: request.data_analyze_failure_suite_appendix
version: "1"
required_variables: []
optional_variables: []
---
## Which side is wrong

The failed task wrote tests. The repair goes to one side: the tests' author, who rewrites the
tests, or the developer, who changes the application. The other side stays as it is. So a repair
sent to the wrong side makes the right side match the wrong one.

Decide which side is wrong from the Failure Evidence, and add it to your JSON:

```json
"wrong_side": "<tests, application or undetermined>"
```

- `tests`: the application does what the PRD and the contract ask. A test expects something they
  don't ask for, sets itself up wrongly, or reads the answer wrongly.
- `application`: a test expects what the PRD or the contract asks, and the application doesn't
  do it.
- `undetermined`: the evidence settles neither. Say in `analysis_summary` what would settle it.
