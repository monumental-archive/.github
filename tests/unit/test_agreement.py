"""Table tests for `lint:agreement`: belt/agreement.py, in process (#3906).

Each row makes a history, stands in it as a run of the gate does, and calls
the command's `main`; each finding is asserted whole. A pull request's run
sits on GitHub's merge of it, and a merge group's on a squash.
"""

import hashlib
import json
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import agreement, launcher
from belt.skipped import Skip
from tests.support import histories

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

TASK = "lint:agreement"
VALUES = ".github/canon.toml"
RECORD = "CLA-SIGNERS.md"
HOLDER = "holder@example.invalid"
ADA = "ada@example.invalid"
BOB = "12345+bob@users.noreply.github.com"
RENOVATE = "29139614+renovate[bot]@users.noreply.github.com"
RELEASE = "374778159+monumental-archive-release[bot]@users.noreply.github.com"
PROPOSE = "374778355+monumental-archive-propose[bot]@users.noreply.github.com"
TEXT = "I agree.\n"
NEWER = "I agree, and more.\n"
KEYED = 'default-branch = "main"\nagreement = "CLA.md"\n\n[workflows]\n'
TABLE = "# Who has accepted\n\n| Name | Email | Date | SHA-256 |\n|---|---|---|---|\n"
SELF = "  a row is added by the person it names, in their own commit\n"
WHOLE = "  | <name> | <email> | <YYYY-MM-DD> | `SHA-256 of the agreement` |\n"


def row(email: str, text: str = TEXT, name: str = "A Name") -> str:
    """Write the row of a person who accepted a text.

    Returns:
        Its line.

    """
    digest = hashlib.sha256(text.encode()).hexdigest()
    return f"| {name} | <{email}> | 2027-01-01 | `{digest}` |\n"


def record(*rows: str, text: str = TEXT) -> str:
    """Write a record whose first row is the holder's.

    Returns:
        Its text.

    """
    return "".join([TABLE, row(HOLDER, text, "The Holder (holder)"), *rows])


def asked(email: str, text: str = TEXT) -> str:
    """Word what a finding asks an author for.

    Returns:
        Its two detail lines.

    """
    digest = hashlib.sha256(text.encode()).hexdigest()
    return (
        "  its author adds it, in a commit of their own (git commit -s):\n"
        f"  | <name> | <{email}> | <YYYY-MM-DD> | `{digest}` |\n"
    )


def tree(signers: str, text: str = TEXT) -> dict[str, str]:
    """Write the files of a repository under an agreement.

    Returns:
        Each one's text by its path.

    """
    return {VALUES: KEYED, "CLA.md": text, RECORD: signers}


class Repo:
    """A repository the row stands in, and the command run there."""

    def __init__(
        self, root: Path, patch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
    ) -> None:
        """Make it empty."""
        self.history = histories.History(root)
        self.patch = patch
        self.capfd = capfd

    def stand(self, head: str, event: str | None, files: Mapping[str, str]) -> None:
        """Check a commit out, as far as the command reads the disk."""
        self.history.refs({"HEAD": head})
        self.history.track(head)
        if VALUES in files:
            path = self.history.root / VALUES
            path.parent.mkdir(exist_ok=True)
            path.write_text(files[VALUES])
        if event is not None:
            named = self.history.root / ".git" / "event.json"
            named.write_text(json.dumps({event: {"base": {"ref": "main"}}}))
            self.patch.setenv("GITHUB_EVENT_NAME", event)
            self.patch.setenv("GITHUB_EVENT_PATH", str(named))

    def pull(
        self,
        base: Mapping[str, str],
        *changes: tuple[str, Mapping[str, str]],
    ) -> list[str]:
        """Stand on GitHub's merge of a pull request: an author, and a tree, each.

        Returns:
            Each commit's id, cut as a finding names it.

        """
        commits = [
            histories.Commit(files=files, parents=(at,), email=author.encode())
            for at, (author, files) in enumerate(changes)
        ]
        files = changes[-1][1]
        merge = histories.Commit(files=files, parents=(0, len(commits)))
        root, *ids, head = self.history.commit(
            histories.Commit(files=base), *commits, merge
        )
        self.history.refs({"refs/remotes/origin/main": root})
        self.stand(head, "pull_request", files)
        return [sha[:8] for sha in ids]

    def squash(self, files: Mapping[str, str], event: str | None) -> None:
        """Stand on a commit GitHub wrote, by an author no row names."""
        made = histories.Commit(files=files, email=b"web@example.invalid")
        (head,) = self.history.commit(made)
        self.stand(head, event, files)

    def judged(self) -> tuple[int, str, str]:
        """Run the command, ended as the launcher ends it.

        Returns:
            Its status, standard output and standard error.

        """
        status = launcher.ended(lambda: agreement.main([]))
        out, err = self.capfd.readouterr()
        return status, out, err


@pytest.fixture
def repo(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    as_task: Callable[[str], None],
) -> Repo:
    """Make a repository, and stand in it on no event.

    Returns:
        The repository.

    """
    root = Path(str(tmp_path)) / "repo"
    root.mkdir()
    monkeypatch.chdir(root)
    for name in ("GITHUB_EVENT_NAME", "GITHUB_EVENT_PATH"):
        monkeypatch.delenv(name, raising=False)
    as_task(TASK)
    return Repo(root, monkeypatch, capfd)


def held(rows: int, commits: int) -> tuple[int, str, str]:
    """Word a green pull request.

    Returns:
        What the command ends with and says.

    """
    said = f"{rows} row(s) of {RECORD} are whole, and hold the author of each of"
    return 0, f"{TASK}: {said} {commits} commit(s)\n", ""


def test_an_author_with_no_row_is_named(repo: Repo) -> None:
    """Every commit of theirs is, newest first, and the row they owe."""
    base = tree(record())
    first, second = repo.pull(base, (ADA, base), (ADA, base))
    said = f"has no row for {ADA}, the author of {second} {first}"
    assert repo.judged() == (1, "", f"{TASK}: {RECORD}: {said}\n{asked(ADA)}")


def test_each_author_is_judged(repo: Repo) -> None:
    """One who accepted does not stand for the one who did not."""
    base = tree(record(row(ADA)))
    _, second = repo.pull(base, (ADA, base), (BOB, base))
    said = f"has no row for {BOB}, the author of {second}"
    assert repo.judged() == (1, "", f"{TASK}: {RECORD}: {said}\n{asked(BOB)}")


def test_a_row_its_person_adds_is_held(repo: Repo) -> None:
    """After the commits it covers, in the same pull request."""
    base = tree(record())
    repo.pull(base, (BOB, base), (BOB, tree(record(row(BOB)))))
    assert repo.judged() == held(2, 2)


def test_a_row_added_for_another_is_red(repo: Repo) -> None:
    """The one who adds it and the one it names are both in the finding."""
    signed = tree(record(row(ADA), row(BOB)))
    _, sha = repo.pull(tree(record()), (ADA, tree(record(row(ADA)))), (ADA, signed))
    said = f"{sha} adds the row of {BOB}, and its author is {ADA}"
    assert repo.judged() == (1, "", f"{TASK}: {RECORD}: {said}\n{SELF}")


def test_a_row_changed_is_a_row_added(repo: Repo) -> None:
    """Another person's name is theirs to write."""
    renamed = tree(record(row(ADA, name="Another"), row(BOB)))
    (sha,) = repo.pull(tree(record(row(ADA), row(BOB))), (BOB, renamed))
    said = f"{sha} adds the row of {ADA}, and its author is {BOB}"
    assert repo.judged() == (1, "", f"{TASK}: {RECORD}: {said}\n{SELF}")


def test_a_row_of_an_earlier_text_is_red(repo: Repo) -> None:
    """The agreement changed after it was accepted, so it asks again."""
    base = tree(record(row(ADA), text=NEWER), NEWER)
    (sha,) = repo.pull(base, (ADA, base))
    said = f"the row of {ADA}, the author of {sha}, accepts another text of CLA.md"
    assert repo.judged() == (1, "", f"{TASK}: {RECORD}: {said}\n{asked(ADA, NEWER)}")


def test_a_second_row_accepts_the_changed_text(repo: Repo) -> None:
    """The earlier one may stay beside it."""
    base = tree(record(row(ADA), text=NEWER), NEWER)
    again = record(row(ADA), row(ADA, NEWER), text=NEWER)
    repo.pull(base, (ADA, tree(again, NEWER)))
    assert repo.judged() == held(3, 1)


@pytest.mark.parametrize("bot", [RENOVATE, RELEASE, PROPOSE])
def test_automation_needs_no_row(bot: str, repo: Repo) -> None:
    """Renovate's commit, the release's, and a proposal's."""
    base = tree(record())
    repo.pull(base, (bot, base))
    assert repo.judged() == held(1, 1)


def test_automation_adds_no_ones_row(repo: Repo) -> None:
    """It needs no row, and that lets no one add a row in its name."""
    (sha,) = repo.pull(tree(record()), (RENOVATE, tree(record(row(ADA)))))
    said = f"{sha} adds the row of {ADA}, and its author is {RENOVATE}"
    assert repo.judged() == (1, "", f"{TASK}: {RECORD}: {said}\n{SELF}")


def test_another_bot_is_an_author(repo: Repo) -> None:
    """Only the automation the canon names is excused."""
    bot = "1+writer[bot]@users.noreply.github.com"
    base = tree(record())
    (sha,) = repo.pull(base, (bot, base))
    said = f"has no row for {bot}, the author of {sha}"
    assert repo.judged() == (1, "", f"{TASK}: {RECORD}: {said}\n{asked(bot)}")


def test_a_row_a_squash_left_is_trusted(repo: Repo) -> None:
    """The base's last commit added it, under an address that is not theirs."""
    files = tree(record(row(ADA)))
    _, squash, _, merge = repo.history.commit(
        histories.Commit(files=tree(record()), email=HOLDER.encode()),
        histories.Commit(files=files, parents=(0,), email=b"web@example.invalid"),
        histories.Commit(files=files, parents=(1,), email=ADA.encode()),
        histories.Commit(files=files, parents=(1, 2)),
    )
    repo.history.refs({"refs/remotes/origin/main": squash})
    repo.stand(merge, "pull_request", files)
    assert repo.judged() == held(2, 1)


def test_rows_a_merge_of_main_brings_are_no_ones(repo: Repo) -> None:
    """A merge commit adds a row only where none of its parents holds it."""
    theirs, ours = tree(record(row(BOB))), tree(record(row(ADA)))
    both = tree(record(row(BOB), row(ADA)))
    author = ADA.encode()
    _, main, *_, merge = repo.history.commit(
        histories.Commit(files=tree(record())),
        histories.Commit(files=theirs, parents=(0,)),
        histories.Commit(files=ours, parents=(0,), email=author),
        histories.Commit(files=both, parents=(2, 1), email=author),
        histories.Commit(files=both, parents=(1, 3)),
    )
    repo.history.refs({"refs/remotes/origin/main": main})
    repo.stand(merge, "pull_request", both)
    assert repo.judged() == held(3, 2)


def test_a_row_mended_by_its_person_is_held(repo: Repo) -> None:
    """A line that was no row yet is added by whoever completes it."""
    short = tree(record(f"| Ada | <{ADA}> |\n"))
    repo.pull(tree(record()), (ADA, short), (ADA, tree(record(row(ADA)))))
    assert repo.judged() == held(2, 2)


def test_the_holder_changes_the_agreement(repo: Repo) -> None:
    """And accepts it again in the same pull request."""
    newer = tree(record(text=NEWER), NEWER)
    repo.pull(tree(record()), (HOLDER, newer))
    assert repo.judged() == held(1, 1)


def test_a_changed_agreement_is_the_holders_alone(repo: Repo) -> None:
    """Anyone else's commit beside the change is red, whoever made it."""
    signed = tree(record(row(ADA, NEWER), text=NEWER), NEWER)
    newer = tree(record(text=NEWER), NEWER)
    repo.pull(tree(record()), (HOLDER, newer), (ADA, signed))
    said = (
        "changed by a pull request that is not its holder's alone:"
        f" {HOLDER} is the holder, and {ADA} wrote commits of it"
    )
    assert repo.judged() == (1, "", f"{TASK}: CLA.md: {said}\n")


def test_the_holder_is_the_bases(repo: Repo) -> None:
    """A pull request that names itself the holder is not, and both are named."""
    usurped = TABLE + row(ADA, NEWER, "Ada (holder)") + row(BOB, NEWER)
    first = tree(TABLE + row(ADA, NEWER, "Ada (holder)"), NEWER)
    repo.pull(tree(record()), (ADA, first), (BOB, tree(usurped, NEWER)))
    said = (
        "changed by a pull request that is not its holder's alone:"
        f" {HOLDER} is the holder, and {BOB}, {ADA} wrote commits of it"
    )
    assert repo.judged() == (1, "", f"{TASK}: CLA.md: {said}\n")


def test_an_agreement_is_taken_up_by_its_holder(repo: Repo) -> None:
    """The base has no record, so the head's names the holder."""
    repo.pull({}, (HOLDER, tree(record())))
    assert repo.judged() == held(1, 1)


def test_an_agreement_is_taken_up_by_no_one_else(repo: Repo) -> None:
    """The one the head's record names is who may bring it."""
    signed = tree(record(row(ADA)))
    repo.pull({}, (HOLDER, tree(record())), (ADA, signed))
    status, _, err = repo.judged()
    assert (status, err.count("\n")) == (1, 1)
    assert err.endswith(f"{HOLDER} is the holder, and {ADA} wrote commits of it\n")


def test_an_agreement_the_base_changed_is_not_the_pull_requests(repo: Repo) -> None:
    """The branch has the earlier text, and its author accepted that one."""
    old = tree(record(row(ADA)))
    newer = tree(record(row(ADA), text=NEWER), NEWER)
    _, main, _, merge = repo.history.commit(
        histories.Commit(files=old),
        histories.Commit(files=newer, parents=(0,)),
        histories.Commit(files=old, parents=(0,), email=ADA.encode()),
        histories.Commit(files=newer, parents=(1, 2)),
    )
    repo.history.refs({"refs/remotes/origin/main": main})
    repo.stand(merge, "pull_request", newer)
    assert repo.judged() == held(2, 1)


@pytest.mark.parametrize("event", ["merge_group", "push", None])
def test_no_author_is_judged_off_a_pull_request(event: str | None, repo: Repo) -> None:
    """The squash is GitHub's, by an address no row names."""
    repo.squash(tree(record(row(ADA))), event)
    said = f"{TASK}: 2 row(s) of {RECORD} are whole\n"
    assert repo.judged() == (0, said, "")


@pytest.mark.parametrize(
    "line",
    [
        pytest.param(f"| <{ADA}> | 2027-01-01 | `{'a' * 64}` |", id="no name"),
        pytest.param(f"|  | <{ADA}> | 2027-01-01 | `{'a' * 64}` |", id="empty name"),
        pytest.param(f"| Ada | 2027-01-01 | `{'a' * 64}` |", id="no email"),
        pytest.param(f"| Ada | {ADA} | 2027-01-01 | `{'a' * 64}` |", id="bare email"),
        pytest.param(f"| Ada | <{ADA}> | `{'a' * 64}` |", id="no date"),
        pytest.param(f"| Ada | <{ADA}> | 1 Jan | `{'a' * 64}` |", id="another date"),
        pytest.param(f"| Ada | <{ADA}> | 2027-01-01 |", id="no hash"),
        pytest.param(f"| Ada | <{ADA}> | 2027-01-01 | `{'a' * 40}` |", id="a SHA-1"),
        pytest.param(f"| Ada | <{ADA}> | 2027-01-01 | `{'g' * 64}` |", id="no hex"),
        pytest.param(f"| Ada | <{ADA}> | 2027-01-01 | `{'a' * 64}` | x |", id="five"),
    ],
)
def test_a_line_that_lacks_a_field_is_red(line: str, repo: Repo) -> None:
    """On the queue's run too, by its number and its text."""
    repo.squash(tree(record(f"{line}\n", row(BOB))), "merge_group")
    said = f"line 6 is not a row of four whole fields: {line}"
    assert repo.judged() == (1, "", f"{TASK}: {RECORD}: {said}\n{WHOLE}")


@pytest.mark.parametrize("people", [[], [ADA]], ids=["no row", "no holder"])
def test_a_record_with_no_holder_is_red(people: list[str], repo: Repo) -> None:
    """Nobody else can say who may change the agreement."""
    unheld(repo, TABLE + "".join(row(email) for email in people))


def test_a_holder_that_is_not_the_first_row_is_red(repo: Repo) -> None:
    """The agreement is made with the one the record opens with."""
    unheld(repo, TABLE + row(ADA) + row(HOLDER, name="The Holder (holder)"))


def test_a_second_holder_is_red(repo: Repo) -> None:
    """One person holds it."""
    unheld(repo, record(row(ADA, name="Ada (holder)")))


def unheld(repo: Repo, signers: str) -> None:
    """Assert that a record is red for its holder alone."""
    repo.squash(tree(signers), "push")
    said = "its first row, and no other, is the holder's"
    how = "  end the holder's name in ` (holder)`\n"
    assert repo.judged() == (1, "", f"{TASK}: {RECORD}: {said}\n{how}")


@pytest.mark.parametrize(
    ("gone", "said"),
    [
        (
            "CLA.md",
            f"{VALUES}: names the agreement CLA.md, which is not in the change's head",
        ),
        (RECORD, f"{RECORD}: not in the change's head: it holds who accepted CLA.md"),
    ],
)
def test_a_file_that_is_not_there_is_red(gone: str, said: str, repo: Repo) -> None:
    """The key promises both."""
    files = tree(record())
    del files[gone]
    repo.squash(files, "push")
    assert repo.judged() == (1, "", f"{TASK}: {said}\n")


def test_a_directory_is_no_agreement(repo: Repo) -> None:
    """The key names a file."""
    files = tree(record())
    del files["CLA.md"]
    repo.squash({**files, "CLA.md/en.md": TEXT}, "push")
    said = "names the agreement CLA.md, which is not in the change's head"
    assert repo.judged() == (1, "", f"{TASK}: {VALUES}: {said}\n")


@pytest.mark.parametrize(
    ("files", "why"),
    [
        ({}, f"no {VALUES} tracked"),
        (
            {VALUES: 'default-branch = "main"\n\n[workflows]\n'},
            f"{VALUES} names no agreement",
        ),
    ],
    ids=["no values", "no key"],
)
def test_a_repository_on_the_sign_off_alone_is_skipped(
    files: dict[str, str], why: str, repo: Repo
) -> None:
    """Its first step finds nothing to run, and the command says so."""
    repo.pull(files, (ADA, files))
    assert agreement.named() == Skip(why)
    assert repo.judged() == (0, f"{TASK}: {why}, skipped\n", "")
