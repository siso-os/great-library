# People Graph

The schema for one graph of people who made things: books, code, talks and papers. **This shelf holds no people.** The sample rows are made up.

## How it keeps two people apart

Two people can share a name. So a match is never a silent merge. Each one is a **claim** with a method, a confidence and its evidence, and it can be
undone. A name alone never proves that two records are one person. Roles sit on the link between a person and a work, not on the person.

## What is here

- [schema/people_schema_v2.sql](schema/people_schema_v2.sql): the schema in use.
- [schema/v3](schema/v3/README.md): the draft that replaces it. Its files are locked by hash together with [its tests](tests/schema_v3).
- [docs/architecture](docs/architecture/people-graph-v3.md): how version 3 was designed.
- The code: [engines/people-graph](../../engines/people-graph/README.md).

Real records stay out until each one is cleared. See [ADR-0001](../../docs/decisions/ADR-0001-great-library-boundary.md).
