"""The API process is intentionally unavailable during project initialisation."""

import pytest

from app.main import main


def test_api_entry_point_is_not_implemented_yet() -> None:
    with pytest.raises(NotImplementedError, match="not implemented yet"):
        main()
