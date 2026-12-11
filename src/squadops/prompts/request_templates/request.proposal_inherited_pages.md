---
template_id: request.proposal_inherited_pages
version: "1"
required_variables:
  - page_lines
---
**Pages earlier Campaigns added to this product.** Each is listed with the test ids its page
carried when it was accepted, its anchor first. Acceptance doesn't open these pages by itself, so a
criterion on one of them names an `anchor`: the one its view renders, which is the first id listed
unless your change renames it. Each of these ids is taken, so a page you add names none of them:
{{page_lines}}
