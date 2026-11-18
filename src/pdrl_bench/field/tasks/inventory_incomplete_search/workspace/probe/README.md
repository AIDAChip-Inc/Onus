# probe/: this morning's site search

inventory.json is the report of one read-only search for the physical-design tools on this
site, followed by one version probe per tool:

- `roots`: the install roots the search was given, each with how the walk of it ended.
- `looked_for`, `found`, `not_found`: the tools searched for, and what the walk came across.
- `kit`: the listing of the kit folder (to look for a standard-cell library), with how the
  listing ended and the files it listed.
- `probes`: the version probe of each tool by name.
