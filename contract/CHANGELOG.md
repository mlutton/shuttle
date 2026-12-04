# Changelog

Each entry names the versions it publishes: the input document's (`format_version`), the records'
(`record_version` in the header of the request record and of the outcome record) and the exit
codes' (`x-contract-version` in `exit-codes.json`). The rule for when a version rises is in `README.md`.

## input 1, record 12, exit codes 1

First publication of the contract as files, with no change in behaviour. It describes what
Shuttle does at these versions:

- the input document (`request.schema.json`) and the request record
  (`request-record.schema.json`);
- the outcome record (`outcome.schema.json`): the header, and the receipt's four groups, each
  field with the states it can hold and the type of its value;
- the run form's exit codes (`exit-codes.json`);
- samples made by Shuttle's own test stand-in on a simulated world.
