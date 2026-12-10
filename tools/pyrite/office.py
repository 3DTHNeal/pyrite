"""Where LibreOffice is, to make the PDFs. Its installer on a Mac puts `soffice` inside the app, not on PATH, so the
usual places are looked in after PATH."""
import os
import shutil

PLACES = (
    "/Applications/LibreOffice.app/Contents/MacOS/soffice",
    os.path.expanduser("~/Applications/LibreOffice.app/Contents/MacOS/soffice"),
)


def find_soffice() -> str | None:
    """The soffice to run: the one on PATH, else the Mac app's, else None."""
    found = shutil.which("soffice")
    if found:
        return found
    return next((place for place in PLACES if os.path.isfile(place) and os.access(place, os.X_OK)), None)
