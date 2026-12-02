# Merge-conflict observer adoption — 2 December 2026

## Scope and ownership

This task adds one read-only observer at
`.github/workflows/merge-conflict-reconcile.yml`, updates its existing policy
test in `tests/tools/test_workflow_policy.py` and records the result here.
The new caller and policy-test path have no overlap with the complete current
26-PR file inventory. The fresh default ref and every inventoried PR head were
rechecked before editing. Existing archival, acquisition, publication and
Conductor lane files retain their owners and status.

Base commit: `a17b5cf537f06fcd5bce977854da40e51a059c81`.
Actual base tree: `78d002bca87b2a45f76ccd66ee40e4f8485d77a6`.

## Immutable shared source

The caller and its source input both select
`815472862ddc38564816363f1d7d98a9a83306dd` in repository-standards.
Its selected implementation source is
`521a9fdce31ffec7995f66caf545c18e4e472024`.
The [reviewed reusable workflow](https://github.com/edithatogo/repository-standards/blob/815472862ddc38564816363f1d7d98a9a83306dd/.github/workflows/reusable-merge-conflict-reconcile.yml)
has Git blob `8f05c4e0f48445c1c45da0027a9f3541a2dd49f2` and SHA-256
`6d88a693cd681cbe03b426679deb68c1b780948c87e8467931eca636a46c90a4`.
The original provider bytes were compared with those identities before review.

The called job has a 12-minute timeout, immutable action references and a
central-source-only checkout with persisted credentials disabled. It reads
metadata and prepares at most two bounded proposals per invocation. The caller
passes no inherited secrets or PR checkout and grants only contents-read and
pull-requests-read permissions. PR events, main pushes, workflow notifications,
manual invocation and a daily fallback wake the serialized observer. Its own
workflow notifications are excluded.

No remote branch write, automatic merge, model execution, scientific admission,
capture, source-rights decision or publication authority is granted.

## Policy compatibility and tests

The former policy required a local checkout or its existing approved composite
action. The source-only reusable caller correctly has neither. A focused RED
run reproduced exactly one failure while the other ten policy tests passed.

The exception now requires the exact reviewed caller SHA-256:
`dd7a3c925314a5f9ad4f33601e1b7963678e1dd56d84819a61847c69418ae530`.
An arbitrary immutable or mutable reusable workflow receives no exception.
Normal local checkouts are recognized from parsed steps, so a checkout comment
cannot impersonate an executed checkout. All existing pin and workflow-specific
policy assertions remain in effect.

Repo-local CPython 3.15.2 ran the focused tests with the seven required packages
selected from the unchanged uv.lock and installed with hash verification:

- `python -m pytest tests/tools/test_workflow_policy.py -q`: 13 passed.
- Twelve changed-source or authority controls reject changed pins, write scopes,
  inherited secrets, local execution, fake checkout text, loop/concurrency changes
  and invalid caller timeout overrides.
- `ruff check tests/tools/test_workflow_policy.py`: passed with Ruff 0.17.2.
- `ruff format --check tests/tools/test_workflow_policy.py`: passed.

This focused environment is not the complete project environment. The canonical
`./scripts/validate.sh` gate and actual hosted checks remain required for the
published candidate. A historical passing base or this policy subset does not
qualify the full archival application.

## Completion and rollback

The local source is prepared for a focused reviewable PR. Merge requires the
selected central qualification and applicable native consumer checks on the
exact published head, followed by receiving-main readback. No hosted execution
or publication is claimed by this receipt.

Rollback removes the new caller and this record and reverts only the scoped
policy-test addition through a reviewed change. Existing acquisition,
publication, scientific and privacy gates remain unchanged.
