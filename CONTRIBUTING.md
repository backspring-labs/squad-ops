# Contributing to SquadOps

## Local Development Setup

SquadOps requires Git 2.40 or later and Python 3.12 with its `venv` module. From a fresh clone:

```bash
git clone https://github.com/backspring-labs/squad-ops.git && cd squad-ops
python3.12 -m venv .venv && source .venv/bin/activate
pip install -e .
pip install -r tests/requirements.txt -c ci-constraints.txt
python scripts/dev/install_lune.py       # into ~/.local/bin
export PATH="$HOME/.local/bin:$PATH"
```

The editable install makes `squadops` importable from the checkout. The constraints file pins the test tools to the
versions used by CI.

Use [the engineering runbook](docs/ops/ENGINEERING_RUNBOOK.md#5-verification-before-a-pull-request-is-opened) for the
required verification commands, integration-service setup, and the current exceptions for optional system tools.

---

## SIP (SquadOps Improvement Proposal) Workflow

SIPs are governance artifacts that define protocols, standards, and improvements for the SquadOps framework. This document describes how to create, submit, and manage SIPs.

### Directory Structure

SIPs are organized in the `sips/` directory:

```
sips/
  registry.yaml          # Canonical registry of all numbered SIPs
  proposed/             # Unnumbered SIPs (drafts, proposals)
  accepted/              # Accepted SIPs (numbered, approved)
  implemented/           # Implemented SIPs (framework matches specification)
  deprecated/           # Deprecated SIPs (superseded or retired)
```

### SIP Lifecycle

SIPs move through four states:

1. **proposed** - Unnumbered, lives in `sips/proposed/`
2. **accepted** - Numbered, approved by maintainer, lives in `sips/accepted/`
3. **implemented** - Framework functionality matches the SIP specification, lives in `sips/implemented/`
4. **deprecated** - Superseded or retired, but preserved for historical reference, lives in `sips/deprecated/`

**File Naming Convention:**
- When a SIP is accepted, the filename is automatically normalized to `SIP-00NN-Word1-Word2-Word3-Word4.md` format
- Only the first 4 words from the title are used in the filename
- Example: "Cycle Data Layout, Project Registry, and CycleDataStore Contract" → `SIP-0047-Cycle-Data-Layout-Project.md`

### Creating a New SIP

#### For Contributors

1. **Create a draft SIP** in `sips/proposed/`:
   ```bash
   # Mint a uid for your SIP, in the project's venv (it needs nothing else installed)
   python scripts/dev/generate_sip_uid.py

   # Create your SIP file from the template (filename can be descriptive, will be normalized to 4 words when accepted)
   cp sips/TEMPLATE.md sips/proposed/SIP-My-Idea.md
   ```

2. **Add required metadata** at the top of your SIP file:
   ```yaml
   ---
   sip_uid: "<uid-from-step-1>"
   sip_number: null
   title: "My Improvement Idea"
   status: "proposed"
   author: "Your Name"
   approver: null
   created_at: "2025-11-27T00:00:00Z"
   updated_at: "2025-11-27T00:00:00Z"
   original_filename: "SIP-My-Idea.md"
   ---
   ```

3. **Write your SIP** following the standard format:
   - Summary
   - Motivation
   - Proposal
   - Implementation details
   - Acceptance criteria

4. **Open a PR** for review

#### For Maintainers

After a SIP is approved:

1. **Set the maintainer flag**:
   ```bash
   export SQUADOPS_MAINTAINER=1
   ```

2. **Update SIP status** (proposed → accepted):
   ```bash
   python3 scripts/maintainer/update_sip_status.py sips/proposed/SIP-My-Idea.md accepted
   ```

   This script will:
   - Assign the next available SIP number
   - Update the SIP file metadata
   - Move the file from `sips/proposed/` to `sips/accepted/`
   - Rename the file to `SIP-00NN-Word1-Word2-Word3-Word4.md` format (maximum 4 words from title)
   - Update `sips/registry.yaml`

3. **Update SIP status** (accepted → implemented, implemented → deprecated):
   ```bash
   # Mark as implemented
   python3 scripts/maintainer/update_sip_status.py sips/accepted/SIP-0046-Title.md implemented
   
   # Mark as deprecated
   python3 scripts/maintainer/update_sip_status.py sips/implemented/SIP-0021-Title.md deprecated
   ```

   This script will:
   - Update the SIP file metadata (status, updated_at)
   - Move the file to the appropriate lifecycle folder
   - Update `sips/registry.yaml` (status, path, updated_at)

### SIP Metadata Requirements

Each SIP must include the following metadata in YAML frontmatter:

- `sip_uid`: Immutable, minted at creation: digits from `scripts/dev/generate_sip_uid.py` (fourteen SIPs of 2025-11 to 2026-01 carry a ULID, which stays)
- `sip_number`: null (for proposals) or integer (for numbered SIPs)
- `title`: Descriptive title
- `status`: "proposed" | "accepted" | "implemented" | "deprecated"
- `author`: Author name
- `approver`: null or maintainer name
- `created_at`: ISO 8601 timestamp
- `updated_at`: ISO 8601 timestamp
- `original_filename`: Original filename for traceability

### SIP Registry

The `sips/registry.yaml` file is the canonical index of all numbered SIPs. It is maintained automatically by maintainer scripts and should not be edited manually.

### Rules

**Contributors may:**
- Create SIP drafts in `sips/proposed/`
- Generate `sip_uid` for new SIPs
- Set `sip_number: null` for proposals
- Open PRs for review

**Contributors may NOT:**
- Assign SIP numbers
- Modify `sips/registry.yaml`
- Move SIPs into `sips/` root directory

**Maintainers may:**
- Update SIP status using `update_sip_status.py` (handles all transitions including number assignment)
- Modify the registry

### Unknown or Uncertain SIPs

If you're unsure about a SIP's status or lifecycle state, it should be placed in `sips/proposed/`. The conservative approach ensures no SIPs are lost or misplaced.

### Additional Resources

- See `sips/registry.yaml` for all numbered SIPs
- Review existing SIPs in `sips/` for examples
