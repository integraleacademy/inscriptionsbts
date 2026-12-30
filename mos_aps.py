"""Sessions APS proposées aux candidats du BTS MOS de la rentrée 2027."""
from dataclasses import dataclass
from datetime import date

PRICE = "950 €"


@dataclass(frozen=True)
class ApsSession:
    key: str
    period: str
    kickoff: str
    remote: str
    onsite: str
    exam: str
    calendar_id: str

    @property
    def label(self):
        return f"{self.period} à Puget-sur-Argens"

    @property
    def pdf_url(self):
        return f"https://integraleacademy.com/api/calendriers/{self.calendar_id}"

    @property
    def late(self):
        return self.key >= "2027-09-01"


SESSIONS = (
    ApsSession("2027-07-05", "Du 5 juillet au 10 août 2027", "5 juillet",
               "Du 5 au 16 juillet", "Du 19 juillet au 10 août", "11 août 2027",
               "cmtofltd4000qr9292ku29hox"),
    ApsSession("2027-09-20", "Du 20 septembre au 25 octobre 2027", "20 septembre",
               "Du 20 au 30 septembre", "Du 1er au 25 octobre", "26 octobre 2027",
               "cmtofltd6000sr929836x2pjg"),
)


def available_sessions(year, today):
    return tuple(s for s in SESSIONS if year == 2027 and date.fromisoformat(s.key) >= today)


def find_session(label):
    """Les anciens dossiers peuvent contenir un texte libre ou attendre une date."""
    return next((s for s in SESSIONS if s.label == label), None)
