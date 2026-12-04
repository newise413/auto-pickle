"""Test package marker.

It exists so ``from tests.conftest import ...`` resolves the same way on every
OS; without it, pytest's import mode inserts ``tests/`` itself on the path.
"""
