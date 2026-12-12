# CR inbox

Drop new change requests (CRs) here as Markdown files, one per feature, for example
`client-management.md`. Start from
[`features/_template/request.md`](../features/_template/request.md) if you like, but rough notes
are fine too.

Then run:

```
/implement-cr                                   # pick from the CRs waiting here
/implement-cr docs/project/inbox/<file>.md      # or name one
```

When `/implement-cr` picks up a CR, it **moves** the file into the new feature folder as
`docs/project/features/NNN-slug/request.md`. So this folder only ever holds work that hasn't
started yet; everything in progress or done is in the [feature backlog](../features/README.md).

---

<sub>[Project docs index](../README.md) · [Back to README](../../../README.md)</sub>
