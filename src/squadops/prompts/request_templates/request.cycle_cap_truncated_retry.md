---
template_id: request.cycle_cap_truncated_retry
version: "3"
required_variables:
  - completion_cap
  - completion_tokens
  - cut_block
  - keep_reasoning_short
  - retry_cap
optional_variables: []
---
### Your previous response was cut off

It used {{completion_tokens}} tokens, the whole {{completion_cap}}-token output budget, and the
budget ran out while it was writing this block:

{{cut_block}}

That block ended mid-way, so it was not kept. This time the budget is {{retry_cap}} tokens. Write
the answer again with every block closed, and {{keep_reasoning_short}}
