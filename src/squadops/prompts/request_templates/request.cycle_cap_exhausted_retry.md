---
template_id: request.cycle_cap_exhausted_retry
version: "2"
required_variables:
  - completion_cap
  - completion_tokens
  - retry_cap
optional_variables: []
---
### Your previous response was empty

It used {{completion_tokens}} tokens, the whole {{completion_cap}}-token output budget, on
reasoning and wrote nothing, so none of it could be used. This time the budget is {{retry_cap}}
tokens. Put the output first — the files, or the answer the task asks for — and keep any
reasoning short.
