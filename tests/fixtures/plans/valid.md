# Plan: Update the example

## Goal

Make the example predictable.

## Acceptance criteria

- [ ] AC1: The example prints the expected result.
- [ ] AC2: The example exits successfully.

## Out of scope

- Packaging changes.

## Allowed files

example.py
tests/**

## Steps

- [ ] S1: Create the example. (verify: python3 example.py)
- [ ] S2: Add a check. (verify: python3 -m unittest)
- [ ] S3: Verify the output. (verify: test "$(python3 example.py)" = expected)
