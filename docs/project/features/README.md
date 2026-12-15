# Feature backlog

Every feature (change request, or CR) gets its own folder here. Together they form a record of
**what was asked, how it was designed, and how it was actually built**. All of it is committed
with the code, including reviews and dropped features: this repo is a study record, so the
process is part of the deliverable.

```
features/
├── README.md              # this file: the backlog index
├── _template/             # copy this folder to start a new feature
│   ├── request.md         # the change request (from your CR, via the architect)
│   ├── plan.md            # design and implementation plan (architect agent)
│   ├── reviews/           # plan and code review reports (python-reviewer)
│   └── notes.md           # step-by-step log + final summary (scribe agent)
└── 001-client-management/ # one folder per feature: NNN-short-slug
    ├── request.md
    ├── plan.md
    ├── reviews/
    └── notes.md
```

The workflow that fills these files is described in
[the Claude guide, page 5](../../claude-guide/05-feature-workflow.md). New CRs wait in the
[inbox](../inbox/README.md) until `/implement-cr` picks them up.

## Starting a feature

Drop your CR in [`../inbox/`](../inbox/README.md) and run `/implement-cr`. It creates the next
numbered folder from `_template/`, moves the CR in as `request.md`, and runs the workflow. To do
it by hand: copy `_template/` to `NNN-short-slug/`, write `request.md`, and add a backlog row with
status **Requested**.

## Statuses

The scribe updates the status after every step.

| Status | Meaning |
| --- | --- |
| Requested | Feature folder created from a CR |
| Planning | Architect is writing or revising `plan.md` |
| Plan review | Reviewer checking the plan, or plan waiting for your approval |
| In progress | Plan approved; developer implementing |
| Code review | Reviewer checking the code, or fixes in progress, or waiting for commit approval |
| Done | Committed; scribe summary written |
| Dropped | Decided not to do it (reason in `notes.md`) |

## Backlog

| # | Feature | Status | Request | Plan | Reviews | Notes |
| --- | --- | --- | --- | --- | --- | --- |
| 001 | Money and currencies | Done | [request](001-money-and-currencies/request.md) | [plan](001-money-and-currencies/plan.md) | [plan review 1](001-money-and-currencies/reviews/plan-review-1.md), [plan review 2](001-money-and-currencies/reviews/plan-review-2.md), [code review 1](001-money-and-currencies/reviews/code-review-1.md), [code review 2](001-money-and-currencies/reviews/code-review-2.md) | [notes](001-money-and-currencies/notes.md) |
| 002 | Client | Done | [request](002-client/request.md) | [plan](002-client/plan.md) | [plan review 1](002-client/reviews/plan-review-1.md), [plan review 2](002-client/reviews/plan-review-2.md), [code review 1](002-client/reviews/code-review-1.md) | [notes](002-client/notes.md) |
| 003 | Accounts and transactions | Done | [request](003-accounts-and-transactions/request.md) | [plan](003-accounts-and-transactions/plan.md) | [plan review 1](003-accounts-and-transactions/reviews/plan-review-1.md), [plan review 2](003-accounts-and-transactions/reviews/plan-review-2.md), [code review 1](003-accounts-and-transactions/reviews/code-review-1.md) | [notes](003-accounts-and-transactions/notes.md) |
| 004 | Repositories and Unit of Work | Done | [request](004-repositories-and-unit-of-work/request.md) | [plan](004-repositories-and-unit-of-work/plan.md) | [plan review 1](004-repositories-and-unit-of-work/reviews/plan-review-1.md), [plan review 2](004-repositories-and-unit-of-work/reviews/plan-review-2.md), [code review 1](004-repositories-and-unit-of-work/reviews/code-review-1.md) | [notes](004-repositories-and-unit-of-work/notes.md) |
| 005 | Bank service for clients and accounts | Done | [request](005-bank-clients-and-accounts/request.md) | [plan](005-bank-clients-and-accounts/plan.md) | [plan review 1](005-bank-clients-and-accounts/reviews/plan-review-1.md), [code review 1](005-bank-clients-and-accounts/reviews/code-review-1.md) | [notes](005-bank-clients-and-accounts/notes.md) |
| 006 | Deposits and withdrawals | Done | [request](006-deposits-and-withdrawals/request.md) | [plan](006-deposits-and-withdrawals/plan.md) | [plan review 1](006-deposits-and-withdrawals/reviews/plan-review-1.md), [code review 1](006-deposits-and-withdrawals/reviews/code-review-1.md) | [notes](006-deposits-and-withdrawals/notes.md) |
| 007 | Transfers between accounts | Done | [request](007-transfers/request.md) | [plan](007-transfers/plan.md) | [plan review 1](007-transfers/reviews/plan-review-1.md), [code review 1](007-transfers/reviews/code-review-1.md) | [notes](007-transfers/notes.md) |
| 008 | Statements and reports | Done | [request](008-statements-and-reports/request.md) | [plan](008-statements-and-reports/plan.md) | [plan review 1](008-statements-and-reports/reviews/plan-review-1.md), [code review 1](008-statements-and-reports/reviews/code-review-1.md) | [notes](008-statements-and-reports/notes.md) |
| 009 | API foundation, errors and client endpoints | Done | [request](009-api-foundation/request.md) | [plan](009-api-foundation/plan.md) | [plan review 1](009-api-foundation/reviews/plan-review-1.md), [plan review 2](009-api-foundation/reviews/plan-review-2.md), [code review 1](009-api-foundation/reviews/code-review-1.md) | [notes](009-api-foundation/notes.md) |
| 010 | API for money operations, statements and reports | Done | [request](010-api-money-and-statements/request.md) | [plan](010-api-money-and-statements/plan.md) | [plan review 1](010-api-money-and-statements/reviews/plan-review-1.md), [plan review 2](010-api-money-and-statements/reviews/plan-review-2.md), [code review 1](010-api-money-and-statements/reviews/code-review-1.md) | [notes](010-api-money-and-statements/notes.md) |
| 011 | Authentication and roles | Done | [request](011-authentication-and-roles/request.md) | [plan](011-authentication-and-roles/plan.md) | [plan review 1](011-authentication-and-roles/reviews/plan-review-1.md), [plan review 2](011-authentication-and-roles/reviews/plan-review-2.md), [code review 1](011-authentication-and-roles/reviews/code-review-1.md) | [notes](011-authentication-and-roles/notes.md) |
| 012 | Idempotency keys | Done | [request](012-idempotency-keys/request.md) | [plan](012-idempotency-keys/plan.md) | [plan review 1](012-idempotency-keys/reviews/plan-review-1.md), [plan review 2](012-idempotency-keys/reviews/plan-review-2.md), [code review 1](012-idempotency-keys/reviews/code-review-1.md) | [notes](012-idempotency-keys/notes.md) |
| 013 | Admin audit log | Done | [request](013-admin-audit-log/request.md) | [plan](013-admin-audit-log/plan.md) | [plan review 1](013-admin-audit-log/reviews/plan-review-1.md), [code review 1](013-admin-audit-log/reviews/code-review-1.md) | [notes](013-admin-audit-log/notes.md) |
| 014 | Closing accounts and clients | Done | [request](014-closing-accounts-and-clients/request.md) | [plan](014-closing-accounts-and-clients/plan.md) | [plan review 1](014-closing-accounts-and-clients/reviews/plan-review-1.md), [code review 1](014-closing-accounts-and-clients/reviews/code-review-1.md) | [notes](014-closing-accounts-and-clients/notes.md) |
| 015 | Hard close (anonymise client) | Done | [request](015-hard-close/request.md) | [plan](015-hard-close/plan.md) | [plan review 1](015-hard-close/reviews/plan-review-1.md), [code review 1](015-hard-close/reviews/code-review-1.md) | [notes](015-hard-close/notes.md) |
| 016 | SQLite persistence | Done | [request](016-sqlite-persistence/request.md) | [plan](016-sqlite-persistence/plan.md) | [plan review 1](016-sqlite-persistence/reviews/plan-review-1.md), [plan review 2](016-sqlite-persistence/reviews/plan-review-2.md), [code review 1](016-sqlite-persistence/reviews/code-review-1.md) | [notes](016-sqlite-persistence/notes.md) |

---

<sub>[Project docs index](../README.md) · [Back to README](../../../README.md)</sub>
