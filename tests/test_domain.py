from datetime import date

import pytest

from united.config import season_code
from united.domain import UnknownTeam, canonical


def test_names_agree():
    assert canonical("fpl", "Man Utd") == canonical("espn", "Manchester United") == "Man United"
    assert canonical("fpl", "Spurs") == canonical("espn", "Tottenham Hotspur") == "Tottenham"


def test_unknown_team_is_an_error():
    with pytest.raises(UnknownTeam, match="Real Madrid"):
        canonical("fpl", "Real Madrid")


def test_season_code():
    assert season_code(date(2026, 12, 28)) == "2627"
    assert season_code(date(2027, 5, 30)) == "2627"
    assert season_code(date(2027, 7, 1)) == "2728"
