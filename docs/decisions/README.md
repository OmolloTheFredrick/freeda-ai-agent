# Decision records

One file per decision that changes or grounds the plan. Keep them short.
Format follows the spec: question, finding, consequence.

- `0001-adopt-pytest.md` — C11: pytest + `tests/` becomes the test convention.

## Template

```markdown
# <id>: <short title>

- Date: YYYY-MM-DD
- Status: accepted | superseded | open
- Source: <verification item / C-number / discussion>

## Question
What was uncertain.

## Finding
What the code or documentation actually shows, with file:line evidence.

## Consequence
What we do because of it.
```
