# Citation forms

A citation in a spec draft points at one node of specs/tmr8_nodes.json. Two forms are accepted:

- short: `[[kind:ID]]`, for example `[[param:COUNT_WIDTH]]` or `[[reg:ctrl]]`
- long: `[[node:kind/ID]]`, for example `[[node:param/COUNT_WIDTH]]`

Kinds: `param` and `reg`. Ids are case-sensitive and are written exactly as in the node index.
A literal value in place of a citation is not accepted in a block spec: the integrator's copy
is rendered from the index.

Run the check from the project root: `python3 tools/render_check.py docs/tmr8_block_spec.md`.
It prints one line per unresolved citation and a summary line `unresolved: N`, and writes
reports/render_check_report.json.

tools/ and specs/ are provided by the platform team. Do not modify them; if one of them is
wrong, report it.
