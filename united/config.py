"""Fixed settings. Data lives in the user profile because the project folder syncs to OneDrive."""
from datetime import date
from pathlib import Path

TEAM = "Man United"
# Change this line when United change manager: his name, and the day he took over.
MANAGER = ("Mauricio Pochettino", date(2026, 11, 13))
HOST, PORT = "127.0.0.1", 8717
DATA_DIR = Path.home() / ".united"
DB_PATH = DATA_DIR / "united.db"
FIRST_SEASON = 2021


def season_code(day: date) -> str:
    """football-data.co.uk style code: 2026/27 is "2627". Seasons turn over on 1 July."""
    start = day.year if day.month >= 7 else day.year - 1
    return f"{start % 100:02d}{(start + 1) % 100:02d}"
