# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/). While the version is 0.x, a minor
release may contain incompatible changes; they are listed under "Upgrade notes".

## [Unreleased]

## [0.1.0] - 2026-12-13

First release.

### Added

- BLAST searches with blastn (megablast, dc-megablast, blastn, blastn-short), blastp
  (blastp, blastp-short, blastp-fast), blastx, tblastn and tblastx against databases
  declared in `BLASTKIT["DATABASES"]`.
- FASTA or raw sequence input with cleaning, nucleotide/protein detection, limits and
  per-sequence error messages; duplicate query IDs are renamed.
- Parameters: e-value, maximum hits, word size, scoring matrix, sensitivity presets
  (Normal, Near match, Distant, Custom), low-complexity filter. Every value is checked
  against a whitelist.
- Site-wide search defaults: `DEFAULT_PRESET` and per-task `DEFAULT_WORD_SIZE`.
- Jobs stored in the database with stable result URLs; `inline` and `worker` backends;
  `blastkit_worker` command with graceful shutdown and recovery of interrupted jobs.
- Result page with hit table and alignments; hit links through `hit_url` (format string
  or function); downloads in TSV, XML, text and JSON.
- Templates that plug into the host site's base template and block; bundled Bootstrap 5
  CSS for the default template; vanilla JavaScript.
- `blastkit_cleanup` and `blastkit_checkdb` commands; Django admin for jobs.
- System checks for BLAST+, database files and settings.

[Unreleased]: https://github.com/wen-chen/django-blastkit/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/wen-chen/django-blastkit/releases/tag/v0.1.0
