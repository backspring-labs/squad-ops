---
template_id: request.data_analyze_failure
version: "4"
required_variables:
  - prd
optional_variables:
  - failure_evidence
  - contested_section
  - candidate_section
  - suite_section
---
## PRD

{{prd}}
{{failure_evidence}}
{{candidate_section}}
{{contested_section}}
{{suite_section}}
