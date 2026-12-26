"""The examples in the docstrings give what they say."""

import doctest
import importlib
import pkgutil

import pytest

import lobpack

# Its examples read files that do not exist. This set may only get smaller.
NOT_YET = {'lobpack.frames'}
# Tests, the command line, which runs when it is imported, and compiled libraries
NO_EXAMPLES = ('.tests', '.__main__', '._lib')


def modules_with_examples():
    found = pkgutil.walk_packages(lobpack.__path__, 'lobpack.')
    names = {module.name for module in found} - NOT_YET
    return sorted(n for n in names if not any(part in n for part in NO_EXAMPLES))


@pytest.mark.parametrize('name', modules_with_examples())
def test_the_examples_of(name):
    assert doctest.testmod(importlib.import_module(name)).failed == 0
