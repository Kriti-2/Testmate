"""Application entry point.

Phase 1 only creates the project layout. This module does not start an API
server, connect to a database, or call a language model.
"""


def main() -> None:
    """Reject an early server start until the API exists."""
    raise NotImplementedError(
        "The TestMate API is not implemented yet. "
        "Phase 1 only prepares the project structure and toolchain."
    )


if __name__ == "__main__":
    main()
