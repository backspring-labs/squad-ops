---
template_id: request.proposal_item_sentences
version: "1"
required_variables:
  - opening
  - sentence_lines
optional_variables: []
---
**The item's sentences.** The expected results only this item serves say, word for word:

{{sentence_lines}}

Your request reads each of them: a criterion whose test fails where the sentence is false quotes it
after {{opening}} in its `observable`. A sentence no check can read is declared in `gaps` instead,
quoted in the gap's `effect`. One marked as read already needs neither. A request that leaves a
sentence out is returned with its words.
