"""The belt's Python that runs on the pytest environment (#2229).

What a test or a property imports from the belt (the typed `fixture`
and `given`) and the properties runner with its plugin: each imports
pytest or Hypothesis, which only the venv holds. Everything else in
the package runs on the belt's bare interpreter, which has nothing
installed, so `lint:python-types` checks this package on the venv's
interpreter and the rest on `python3`, by its path
(belt/python_populations.py).
"""
