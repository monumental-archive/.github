"""What the belt's own cargo builds are given, in one place (#3399).

A belt command that starts cargo to build adds `NO_DEBUG` to the
child's environment, over whatever the caller's environment or the
repository's profile says: nobody debugs what the gate builds, and the
debugging information was a third of the build and most of the cache.
The coverage report is the same without it. A failing test keeps its
message, the panic's file and line, and every function name of its
backtrace; it loses the file and line under each frame.

`none` and not `line-tables-only`, which keeps those lines in a
`target` more than twice the size. Both of cargo's profiles are named:
`dev` builds the libraries, the binaries and what clippy checks, and
`test` the test programs.

Never the belt's `[env]`, which would reach a developer's own `cargo
build` in a clone. cargo-fuzz adds debugging information of its own,
whatever the profile says, so the fuzz builds are not given this. A
command that only reads (`cargo metadata`, `cargo fetch`) is not either.

Imported, never run; stdlib only.
"""

NO_DEBUG = {
    "CARGO_PROFILE_DEV_DEBUG": "none",
    "CARGO_PROFILE_TEST_DEBUG": "none",
}
