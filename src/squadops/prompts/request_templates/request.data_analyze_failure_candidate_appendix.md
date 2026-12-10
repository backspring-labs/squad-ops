---
template_id: request.data_analyze_failure_candidate_appendix
version: "1"
required_variables:
  - sources
optional_variables: []
---
## The candidate's source

The operation ran on the candidate tree, and these are the files the change wrote, as that tree
holds them. An operation authors nothing, so the cause of its failed assertion is in these files
or in what they call.

{{sources}}

Find the line that makes the failed assertion come out as the Failure Evidence shows, and name
its file in `implicated_files`. Quote the line in `analysis_summary`, as in:

```json
"analysis_summary": "map.luau line 14 sets `opened = false` after the prompt fires, so the opened assertion reads false.",
"implicated_files": ["src/client/map.luau"]
```

A line in the console's end that these files wrote is evidence too: quote it where it decides the
cause. When the cause is in no file shown here, say which file it is in and why.
