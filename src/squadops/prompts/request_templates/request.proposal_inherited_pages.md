---
template_id: request.proposal_inherited_pages
version: "2"
required_variables:
  - page_lines
optional_variables:
  - incomplete_section
---
**Pages other Campaigns added to this product.** This list is context: it says what the product
already holds. It adds nothing to what this increment must do, and no criterion to your proposal.
What the increment is for is still the objective, with the backlog item or requirements you are
given.

Each page is listed with the test ids it carried when it was accepted, its anchor first. Acceptance
doesn't open these pages by itself, so a criterion on one of them names an `anchor`: the one its
view renders, which is the first id listed unless your change renames it. Each of these ids is
taken, so a page you add names none of them:
{{page_lines}}

{{incomplete_section}}
