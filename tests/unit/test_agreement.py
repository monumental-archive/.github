"""Table tests for `lint:agreement`: belt/agreement.py, in process (#3906).

Each row makes a history, stands in it as a run of the gate does, and calls
the command's `main`; each finding is asserted whole. A pull request's run
sits on GitHub's merge of it, and a merge group's on a squash; each has a
base, and what stands on that base is what the change is held to.
"""

import hashlib
import json
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from belt import agreement, launcher, tracked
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
UNKEYED = 'default-branch = "main"\n\n[workflows]\n'
TAKEN = f"{TASK}: the agreement is taken away, and no one is held to it\n"
TABLE = "# Who has accepted\n\n| Name | Email | Date | SHA-256 |\n|---|---|---|---|\n"
SELF = "  a row is added by the person it names, in their own commit\n"
BEHIND = "  add it, or merge the base branch in where it is there already\n"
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


def retaken(subject: str, change: str, *others: str) -> str:
    """Word the finding for a change to the footing that is not the holder's.

    Returns:
        Its line.

    """
    return (
        f"{TASK}: {subject}: {change}, which is the holder's alone to do: {HOLDER}"
        f" is the holder, and {', '.join(others)} wrote commits of this change\n"
    )


def lost(*rows: str) -> str:
    """Word the finding for rows of the base's that are not there as they were.

    Returns:
        Its lines.

    """
    return (
        f"{TASK}: {RECORD}: a row of the base's is changed or removed, and the"
        " record only grows\n"
        "  put it back as it was; a right one may follow it:\n"
        + "".join(f"  {line}" for line in rows)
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

    def stand(self, head: str, event: str | None, base: str) -> None:
        """Check a commit out, on a run of `event` whose base is `base`."""
        self.history.refs({"HEAD": head, "refs/remotes/origin/main": base})
        if event is None:
            return
        queued = {
            "base_sha": base,
            "head_sha": head,
            "head_ref": "refs/heads/gh-readonly-queue/main/pr-1-" + base,
        }
        happened = {
            "pull_request": {"base": {"ref": "main"}},
            "merge_group": queued,
        }
        named = self.history.root / ".git" / "event.json"
        named.write_text(json.dumps(happened))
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
        self.stand(head, "pull_request", root)
        return [sha[:8] for sha in ids]

    def squash(
        self,
        files: Mapping[str, str],
        event: str | None,
        base: Mapping[str, str] | None = None,
    ) -> None:
        """Stand on a commit GitHub wrote, by an author no row names.

        `base` is what it landed on, the same tree where none is given.
        """
        root, head = self.history.commit(
            histories.Commit(files=files if base is None else base),
            histories.Commit(files=files, parents=(0,), email=b"web@example.invalid"),
        )
        self.stand(head, event, root)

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
    repo.stand(merge, "pull_request", squash)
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
    repo.stand(merge, "pull_request", main)
    assert repo.judged() == held(3, 2)


def test_a_row_mended_by_its_person_is_held(repo: Repo) -> None:
    """A line that was no row yet is added by whoever completes it."""
    short = tree(record(f"| Ada | <{ADA}> |\n"))
    repo.pull(tree(record()), (ADA, short), (ADA, tree(record(row(ADA)))))
    assert repo.judged() == held(2, 2)


def accepting_again() -> dict[str, str]:
    """Write the tree of a holder who changed the agreement.

    Returns:
        Its files: a row of theirs for the new text, below the others.

    """
    return tree(record(row(ADA), row(HOLDER, NEWER)), NEWER)


def test_the_holder_changes_the_agreement(repo: Repo) -> None:
    """And accepts the new text like anyone else, by a row below."""
    repo.pull(tree(record(row(ADA))), (HOLDER, accepting_again()))
    assert repo.judged() == held(3, 1)


def test_a_holder_who_changes_the_agreement_accepts_it_again(repo: Repo) -> None:
    """The first row names the earlier text, and is not enough."""
    (sha,) = repo.pull(tree(record()), (HOLDER, tree(record(), NEWER)))
    said = f"the row of {HOLDER}, the author of {sha}, accepts another text of CLA.md"
    assert repo.judged() == (
        1,
        "",
        f"{TASK}: {RECORD}: {said}\n{asked(HOLDER, NEWER)}",
    )


@pytest.mark.parametrize("other", [ADA, RENOVATE])
def test_a_changed_agreement_is_the_holders_alone(other: str, repo: Repo) -> None:
    """Every commit is theirs, whoever made the change, automation's among them."""
    newer = accepting_again()
    repo.pull(tree(record(row(ADA))), (HOLDER, newer), (other, newer))
    assert repo.judged() == (1, "", retaken("CLA.md", "is changed", other))


def test_a_changed_agreement_lands_by_the_queue(repo: Repo) -> None:
    """Its run can ask no author who changed it, and the pull request's did."""
    repo.squash(accepting_again(), "merge_group", tree(record(row(ADA))))
    assert repo.judged() == (0, f"{TASK}: 3 row(s) of {RECORD} are whole\n", "")


def test_an_agreement_removed_is_the_holders_to_remove(repo: Repo) -> None:
    """The key still names it, and the finding is for who took it away."""
    base = tree(record(row(ADA)))
    repo.pull(base, (ADA, {VALUES: KEYED, RECORD: base[RECORD]}))
    assert repo.judged() == (1, "", retaken("CLA.md", "is removed", ADA))


def test_the_key_is_the_holders_to_move(repo: Repo) -> None:
    """To another file, the one it named as it was."""
    base = tree(record(row(ADA)))
    moved = {**base, VALUES: KEYED.replace("CLA.md", "B.md"), "B.md": TEXT}
    change = "names B.md in place of the agreement CLA.md"
    repo.pull(base, (ADA, moved))
    assert repo.judged() == (1, "", retaken(VALUES, change, ADA))


def test_a_key_the_holder_moves_is_followed(repo: Repo) -> None:
    """The authors are held to the file it names now."""
    base = tree(record())
    moved = {
        VALUES: KEYED.replace("CLA.md", "B.md"),
        "B.md": NEWER,
        RECORD: record(row(HOLDER, NEWER)),
    }
    repo.pull(base, (HOLDER, moved))
    assert repo.judged() == held(2, 1)


UNSET = "no longer names the agreement CLA.md"


def test_a_key_unset_by_another_is_red(repo: Repo) -> None:
    """The lint does not skip for a key the pull request took away."""
    base = tree(record(row(ADA), row(BOB)))
    unset = {**base, VALUES: UNKEYED}
    repo.pull(base, (ADA, unset), (BOB, unset), (ADA, unset))
    assert repo.judged() == (1, "", retaken(VALUES, UNSET, BOB, ADA))


@pytest.mark.parametrize("left", [{VALUES: UNKEYED}, {}], ids=["key", "values file"])
def test_a_key_unset_with_its_files_is_red(left: dict[str, str], repo: Repo) -> None:
    """Both changes are named."""
    repo.pull(tree(record(row(ADA))), (ADA, left))
    said = retaken(VALUES, UNSET, ADA) + retaken("CLA.md", "is removed", ADA)
    assert repo.judged() == (1, "", said)


@pytest.mark.parametrize(
    "left", [[], ["CLA.md", RECORD]], ids=["with its files", "alone"]
)
@pytest.mark.parametrize("event", ["pull_request", "merge_group"])
def test_a_key_the_holder_unsets_is_green(
    event: str, left: list[str], repo: Repo
) -> None:
    """And on the queue's run of it, where no author can be asked."""
    base = tree(record(row(ADA)))
    unset = {VALUES: UNKEYED, **{name: base[name] for name in left}}
    if event == "pull_request":
        repo.pull(base, (HOLDER, unset))
    else:
        repo.squash(unset, event, base)
    assert repo.judged() == (0, TAKEN, "")


def test_a_holder_replaced_is_red(repo: Repo) -> None:
    """Nobody writes themself in over the first row."""
    usurped = tree(TABLE + row(ADA, name="Ada (holder)"))
    repo.pull(tree(record()), (ADA, usurped))
    first = row(HOLDER, name="The Holder (holder)")
    assert repo.judged() == (1, "", lost(first))


@pytest.mark.parametrize("author", [ADA, HOLDER])
def test_a_row_removed_is_red(author: str, repo: Repo) -> None:
    """Whoever removes it, and every one is named."""
    base = tree(record(row(ADA), row(BOB)))
    repo.pull(base, (author, tree(record())))
    assert repo.judged() == (1, "", lost(row(ADA), row(BOB)))


@pytest.mark.parametrize("author", [ADA, BOB, HOLDER])
def test_a_row_changed_is_red(author: str, repo: Repo) -> None:
    """Its own person is no exception."""
    renamed = tree(record(row(ADA, name="Another"), row(BOB)))
    repo.pull(tree(record(row(ADA), row(BOB))), (author, renamed))
    assert repo.judged() == (1, "", lost(row(ADA)))


def test_a_row_removed_is_red_in_the_queue(repo: Repo) -> None:
    """The rule asks no author."""
    repo.squash(tree(record()), "merge_group", tree(record(row(ADA))))
    assert repo.judged() == (1, "", lost(row(ADA)))


def test_a_record_removed_is_red(repo: Repo) -> None:
    """While the key stands, every row of it is gone."""
    base = tree(record())
    repo.pull(base, (HOLDER, {VALUES: KEYED, "CLA.md": TEXT}))
    assert repo.judged() == (1, "", lost(row(HOLDER, name="The Holder (holder)")))


@pytest.mark.parametrize("event", ["pull_request", "merge_group"])
def test_the_first_row_stays_the_first(event: str, repo: Repo) -> None:
    """A row goes below the others, never above the holder's."""
    first = row(HOLDER, name="The Holder (holder)")
    above, base = tree(TABLE + row(ADA) + first), tree(record())
    if event == "pull_request":
        repo.pull(base, (ADA, above))
    else:
        repo.squash(above, event, base)
    said = (
        f"{TASK}: {RECORD}: the base's first row is no longer the first\n"
        f"  add a row below the others:\n  {first}"
    )
    assert repo.judged() == (1, "", said)


def test_an_agreement_is_taken_up_by_its_holder(repo: Repo) -> None:
    """The base has no footing, so the head's names the holder."""
    repo.pull({}, (HOLDER, tree(record())))
    assert repo.judged() == held(1, 1)


def test_an_agreement_is_taken_up_for_no_one_else(repo: Repo) -> None:
    """The first row is added by the person it names."""
    (sha,) = repo.pull({VALUES: UNKEYED}, (ADA, tree(record(row(ADA)))))
    said = f"{sha} adds the row of {HOLDER}, and its author is {ADA}"
    assert repo.judged() == (1, "", f"{TASK}: {RECORD}: {said}\n{SELF}")


def test_a_first_row_older_than_the_key_is_red(repo: Repo) -> None:
    """It was written while nothing held who wrote it."""
    signed = tree(record())
    repo.pull({**signed, VALUES: UNKEYED}, (HOLDER, signed))
    said = "its first row was there before the agreement was named"
    how = "  the holder adds it, in a commit of this pull request\n"
    assert repo.judged() == (1, "", f"{TASK}: {RECORD}: {said}\n{how}")


def test_a_base_that_names_no_holder_has_no_footing(repo: Repo) -> None:
    """A key with no record is taken up like none at all."""
    signed = tree(record())
    repo.pull({VALUES: KEYED, "CLA.md": "Draft.\n"}, (HOLDER, signed))
    assert repo.judged() == held(1, 1)


def test_a_branch_cut_before_the_agreement_is_told_to_merge(repo: Repo) -> None:
    """The merge has the files, and the head its author is judged at does not."""
    files = tree(record())
    _, main, _, merge = repo.history.commit(
        histories.Commit(),
        histories.Commit(files=files, parents=(0,)),
        histories.Commit(parents=(0,), email=ADA.encode()),
        histories.Commit(files=files, parents=(1, 2)),
    )
    repo.stand(merge, "pull_request", main)
    said = "names the agreement CLA.md, which is not in the change's head"
    assert repo.judged() == (1, "", f"{TASK}: {VALUES}: {said}\n{BEHIND}")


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
    repo.stand(merge, "pull_request", main)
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
    repo.squash(tree(record(f"{line}\n", row(BOB))), "merge_group", {})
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


def test_a_record_out_of_form_is_judged_no_further(repo: Repo) -> None:
    """Its rows say nothing yet of who accepted: the line alone is named."""
    repo.pull({}, (ADA, tree(record("| Ada |\n"))))
    said = "line 6 is not a row of four whole fields: | Ada |"
    assert repo.judged() == (1, "", f"{TASK}: {RECORD}: {said}\n{WHOLE}")


def unheld(repo: Repo, signers: str) -> None:
    """Assert that a record is red for its holder alone, its author unjudged."""
    repo.pull({}, (BOB, tree(signers)))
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
    assert repo.judged() == (1, "", f"{TASK}: {said}\n{BEHIND}")


def test_an_agreement_is_read_by_any_name(repo: Repo) -> None:
    """One that starts with a dash is no option of git's, and a tab ends no name."""
    files = {
        VALUES: KEYED.replace("CLA.md", "-r\\tCLA.md"),
        "-r\tCLA.md": TEXT,
        RECORD: record(),
    }
    repo.squash(files, "push")
    assert repo.judged() == (0, f"{TASK}: 1 row(s) of {RECORD} are whole\n", "")


@pytest.mark.usefixtures("repo")
def test_a_commit_git_does_not_hold_is_named() -> None:
    """Never read as one that lacks the file."""
    absent = "f" * 40
    with pytest.raises(
        tracked.GitUnanswerableError,
        match=rf"^git could not find CLA\.md at {absent} \(exit 128\): fatal: ",
    ):
        agreement.held(absent, "CLA.md")


def test_a_file_git_cannot_read_is_named(repo: Repo) -> None:
    """The commit lists it, and its content is gone from the repository."""
    repo.squash(tree(record()), "push")
    blob = repo.history.git("rev-parse", "HEAD:CLA.md").decode().strip()
    (repo.history.store / "objects" / blob[:2] / blob[2:]).unlink()
    with pytest.raises(
        tracked.GitUnanswerableError,
        match=r"^git could not read CLA\.md at HEAD \(exit 128\): fatal: ",
    ):
        agreement.held("HEAD", "CLA.md")


def test_a_directory_is_no_agreement(repo: Repo) -> None:
    """The key names a file."""
    files = tree(record())
    del files["CLA.md"]
    repo.squash({**files, "CLA.md/en.md": TEXT}, "push")
    said = "names the agreement CLA.md, which is not in the change's head"
    assert repo.judged() == (1, "", f"{TASK}: {VALUES}: {said}\n{BEHIND}")


@pytest.mark.parametrize("files", [{}, {VALUES: UNKEYED}], ids=["no file", "no key"])
@pytest.mark.parametrize("event", ["pull_request", "merge_group", None])
def test_a_repository_on_the_sign_off_alone_is_skipped(
    event: str | None, files: dict[str, str], repo: Repo
) -> None:
    """The command says it has nothing to run."""
    repo.squash(files, event)
    if event == "pull_request":
        repo.pull(files, (ADA, files))
    said = f"{TASK}: no agreement named in {VALUES}, skipped\n"
    assert repo.judged() == (0, said, "")


def test_a_repository_with_no_commit_is_skipped(repo: Repo) -> None:
    """There is nothing to read a footing from."""
    assert repo.judged() == (0, f"{TASK}: no commit yet, skipped\n", "")


@pytest.mark.parametrize(
    ("values", "said"),
    [
        ("agreement = 1\n", "agreement is not a string"),
        ("agreement = \n", "Invalid value (at line 1, column 13)"),
    ],
)
def test_a_key_that_names_no_path_is_refused(
    values: str, said: str, repo: Repo
) -> None:
    """By the values file's name."""
    repo.squash({VALUES: values}, "push")
    assert repo.judged() == (1, "", f"{TASK}: {VALUES}: {said}\n")
