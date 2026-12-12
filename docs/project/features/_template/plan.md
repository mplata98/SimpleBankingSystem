# Plan for CR-NNN: <Feature title>

> Written by: architect agent. Status: **Draft** → **Reviewed** → **Approved** (only the owner approves).
> Request: [request.md](request.md)

## Understanding

<The request restated in the architect's words, so misunderstandings surface early.>

## Open questions

<Questions the request leaves open, each with the architect's suggested default. Empty if none.>

## Design

<How the change fits [architecture.md](../../architecture.md): which layer (domain / repository
/ service / API), new or changed classes, functions and endpoints, with signatures.>

## Changes by file

| File | Change |
| --- | --- |
| `src/banking/...` | <new / modified: what> |
| `tests/...` | <tests to add> |
| `docs/...` | <docs to update> |

## Implementation steps

1. <Small, ordered step. Each step starts with the test that proves it.>
2. ...

## Test plan

| Acceptance criterion | Test(s) |
| --- | --- |
| <criterion from request.md> | `test_<action>_<condition>_<result>` in `tests/test_x.py` |

## Standards that apply

<Which guide sections matter most here, e.g. [06 §2 properties](../../../python-guide/06-pythonic-practices.md),
[08 §5 locks](../../../python-guide/08-async.md).>

## Reasoning: why this approach

<The architect's thinking, written for a reader who wasn't there: the key design choices, the
trade-offs, and why this design fits the requirements, the architecture and the Python
standards. Call out where Python differs from how you'd do it in Java.>

## Alternatives considered

| Alternative | Pros | Cons | Why not chosen |
| --- | --- | --- | --- |
| <other design> | | | |

## Risks

<What could go wrong, and how the plan or the tests guard against it.>

## Revision history

| Revision | Reason | Changes |
| --- | --- | --- |
| 1 | Initial plan | |
