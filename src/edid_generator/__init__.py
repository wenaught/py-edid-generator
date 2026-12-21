"""EDID generator — Python library for generating EDID binary files.

.. py:currentmodule:: edid_generator

Public API
----------

.. autofunction:: build_edid_binary
.. py:data:: __version__
"""

__version__ = "0.1.0"

from edid_generator.encoding import build_edid_binary

__all__ = ["build_edid_binary"]
