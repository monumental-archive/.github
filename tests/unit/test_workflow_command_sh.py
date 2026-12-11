"""The reader of the law over the shell's workflow commands (#1660).

The law itself, read from every tracked script, workflow step and task
body in the canon, and the rows for `mise/workflow-command.sh` under
bash, are tests/repo/test_workflow_command_sh.py's; its two rules are
stated there. Here each rule's reader meets the shapes it must refuse
and the ones it must let through.
"""

from tests.support.workflow_command_sh import PRINTS, grouped, rule_one, rule_two


def test_rule_one_sees_each_shape() -> None:
    """Expanding commands are refused; literal ones are not."""
    red = [
        'echo "::error::${x}"',
        'echo "::notice::$x resolves"',
        'echo "::warning::`date`"',
        "jq -r '.[] | \"::notice::\\(.doc)\"'",
        "printf '::error::%s\\n' \"$x\"",
        'print(f"::error::{path}")',
        'echo "::add-mask::${token}"',
        'echo "::set-output name=x::${v}"',
    ]
    green = [
        'echo "::error::stele is not on the runner"',
        '[[ -n ${ASSET} ]] || { echo "::error::no bundle" && exit 1; }',
        'echo "std::vec::Vec ${x}"',
        'org_error "${x}"',
        'print("::error::a literal")',
    ]
    for line in red:
        assert rule_one(line)
    for line in green:
        assert not rule_one(line)


def test_rule_two_allows_only_percent_q_for_outside_text() -> None:
    """An expansion reaches the log as a `%q` argument, or not at all."""
    red = [
        'echo "  ref: ${REF}"',
        'echo "${REF} resolves"',
        "printf '  ref: %s\\n' \"${REF}\"",
        'printf "  ref: ${REF}\\n"',
        'printf \'  %q and %s\\n\' "${a}" "${b}"',
        "printf '%q\\n' \"${x}\"",
        "printf '  %q\\n' \"${x}\"",
        "printf '::%q\\n' \"${x}\"",
        "printf '::error::x %q\\n' \"${x}\"",
        "printf '::error::ok\\n%q\\n' \"${x}\"",
        "printf '::error::ok\\n  ref: %s\\n' \"${x}\"",
        '[[ -n ${x} ]] || echo "${x}"',
        'echo "${refusals}" >&2',
    ]
    green = [
        "printf '  ref: %q\\n' \"${REF}\"",
        "printf '::error::pgrx legs were skipped\\n  planned: %q\\n' \"${M}\"",
        "[[ ${rc} -eq 0 ]] || printf '::error::red\\n  exit: %q\\n' \"${rc}\"",
        'printf \'  job %q: %q\\n\' "${name}" "${result}" >&2',
        'echo "  a literal"',
        'echo "${x}" >> "${GITHUB_OUTPUT}"',
        'echo "${x}" | jq .',
        'flags=$(printf " -A %s" "${lint}")',
        "printf '100%% done\\n'",
    ]
    for line in red:
        assert rule_two(line)
    for line in green:
        assert not rule_two(line)


def test_a_group_written_to_a_file_is_not_the_log() -> None:
    """`{ echo "X=${x}"; } >> "${GITHUB_ENV}"` writes a file."""
    unit = [
        (1, "{"),
        (2, '  echo "SA_WORK=${work}"'),
        (3, '} >> "${GITHUB_ENV}"'),
        (4, 'echo "${x}"'),
    ]
    assert grouped(unit) == {2}


def test_clippy_lint_names_are_no_command() -> None:
    """`clippy::all` holds `::` and a name, but opens nothing."""
    assert PRINTS.search('" -D clippy::all -D clippy::pedantic"') is None
    assert PRINTS.search('echo "::error::x"') is not None


def test_rule_two_reads_only_units_that_print_a_command() -> None:
    """A step that prints no command may echo its text as it likes."""
    unit = [(1, 'echo "${x}"')]
    assert not any(PRINTS.search(ln) for _, ln in unit)
    unit = [(1, 'echo "${x}"'), (2, 'echo "::error::literal"')]
    assert any(PRINTS.search(ln) for _, ln in unit)
