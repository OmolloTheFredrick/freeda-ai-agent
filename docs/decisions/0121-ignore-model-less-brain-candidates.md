# 0121: ignore brain candidates without a model

- Date: 2026-11-29
- Status: accepted
- Source: incident 012

## Question

What should Freeda do when a brain chain contains a provider entry with no
model in the entry, provider config, or known provider defaults?

## Finding

`brains._expand` previously returned a candidate with an empty model. In code
mode the adapter prefixed that value with its provider, producing invalid
OpenCode references such as `check/`.

## Consequence

Do not put candidates without a resolved model in the runtime chain. Continue
to the next usable candidate. This does not mutate the user's persisted
configuration; it makes malformed entries inert and testable.
