# Changelog

All notable changes to SquadOps are recorded here. Format loosely follows
[Keep a Changelog](https://keepachangelog.com/); versions follow semver.

## [Unreleased]

### Added
- **One script plants faults, to show that a test catches a bug** (#3881). `scripts/dev/plant_faults.py` reuses a few copies of
  the checkout, removes them when it ends, and removes what a killed run left once nothing uses it.
