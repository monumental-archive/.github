"""A stand-in cargo that answers `metadata` alone, for the rows on crates (#3250).

A row plants it from the `store` and names its document in
PLANT_METADATA; with no document there, the stand-in fails as cargo does
over a tree it cannot read. It fails anything but `metadata`, so a row
that reaches for a build is red.
"""

CARGO = """#!/usr/bin/env bash
[[ ${1:-} == metadata ]] || exit 99
[[ -f ${PLANT_METADATA} ]] || exit 101
cat "${PLANT_METADATA}"
"""
