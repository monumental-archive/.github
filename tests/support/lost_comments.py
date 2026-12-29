"""What the belt says of a workflow whose comments yq does not all read (#3655).

yq drops a comment in some places one can stand, and `workflow_yaml.remarks`
refuses such a file (#3453). A property of a law that reads comments draws
those files too, and holds the law to that refusal on them, and to its own
verdict on every other:

    if why := refusal(workflow):
        assert why in said.err
"""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from tests.support.prop_workflows import Workflow


def refusal(workflow: Workflow) -> str:
    """Say the refusal of a drawn file, asking yq which comments it loses.

    Returns:
        Its words, the file left off; empty where yq reads every comment.

    """
    lost = workflow.lost()
    if not lost:
        return ""
    return f"its comments and yq's differ: {lost} only in the text, [] only in yq's"
