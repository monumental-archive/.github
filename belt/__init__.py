"""The belt's Python, one package (#2177).

Every module is reached by its qualified name (`from belt import
decoded`), and every command through the one launcher beside this file:

    "${ORG_PYTHON:?${ORG_PYTHON_UNSET}}" -I "${ORG_CANON_DIR:?}/belt" \
        <command> [<argument>…]

Where the package sits, and the delivered files it reads, are
belt/tree.py's.
"""
