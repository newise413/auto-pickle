"""Exception types shared across auto-pickle."""

from __future__ import annotations


class BridgeError(Exception):
    """Base class for every error the bridge raises on purpose."""


class JobValidationError(BridgeError):
    """The job JSON is malformed, incomplete, or asks for something not allowed.

    Validation failures are reported back through ``dispatch/done`` like any other
    result, because the person waiting on the job needs to see why it was refused.
    """


class HandlerError(BridgeError):
    """The job was valid but could not be carried out locally.

    Typical causes: the ``claude`` binary is not installed, a script path is
    missing, or a required tool was not found on ``PATH``.
    """


class LockError(BridgeError):
    """Another worker already holds the local lock file."""


class GitError(BridgeError):
    """A git command failed in a way that matters to the caller."""
