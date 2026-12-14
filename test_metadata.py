"""Offline regression tests for the English catalogue display."""
import unittest
from nsk_downloader import catalogue_fields, parse_manifest


def metadata(**fields):
    return [{"label": k, "value": v} for k, v in fields.items()]


class CatalogueTest(unittest.TestCase):
    def test_852560(self):
        title = ("15 izabranih melodičnih vježbi op. 47 : za glasovir dvoručno / "
                 "St. [Stephen] Heller ; rev. [Vjekoslav Rosenberg] Ružić.")
        imprint = "Zagreb : St. Kugli, [s. a.]. (Leipzig : C. G. Roeder)"
        fields = [
            ("Autor", "Stephen Heller"), ("Impresum", imprint),
            ("Materijalni opis", "31 str. : note ; 31 cm."),
            ("Način izrade datoteke", "digitalizirana građa"),
            ("Mjesto izdavanja", "Zagreb"), ("Mjesto tiskanja", "Leipzig"),
            ("Format", "application/pdf"), ("Jezik", "hrvatski"),
            ("Vrsta", ["glazbena građa", "tiskane note"]),
            ("Prava", "Javno dobro"), ("Pristup", "Slobodan pristup"),
            ("Zbirka", "Zbirka muzikalija i audiomaterijala NSK"),
            ("Projekt", "Redovni program digitalizacije građe NSK"),
            ("Signatura", "H1-4*-2075"), ("ID izvornika", "990002647760109367"),
            ("NBN.HR", "urn:nbn:hr:238:105001"),
        ]
        record = parse_manifest("852560", {"label": title, "metadata": metadata(**dict(fields))})
        self.assertEqual(len(record.metadata), 15)
        self.assertEqual(record.title, title)
        self.assertEqual(record.author, "Stephen Heller")
        self.assertEqual(dict(record.metadata)["Publication (Impresum)"], imprint)
        expected = [("Language", "Croatian"), ("Type", "musical material • printed music"),
                    ("Rights", "Public domain"), ("Access", "Free access")]
        self.assertEqual(list(record.metadata[6:10]), expected)
        for k, v in expected:
            self.assertIn(f"{k}: {v}", record.details().splitlines())
        self.assertNotIn("digitalizirana građa", record.details())
        self.assertNotIn("Digitization", record.details())
        self.assertIn("Project: Redovni program digitalizacije građe NSK", record.details())

    def test_multiple_terms(self):
        rows = metadata(Jezik=["hrvatski", "njemački", "talijanski", "francuski", "latinski"],
                        Vrsta="glazbena građa • rukopisne note")
        self.assertEqual(list(catalogue_fields(rows)), [
            ("Language", "Croatian • German • Italian • French • Latin"),
            ("Type", "musical material • manuscript music")])

    def test_field_specific_translation(self):
        rows = metadata(Napomena="Javno dobro", Jezik="engleski; portugalski, španjolski",
                        Type="glazbena građa • tiskane note", Rights="JAVNO DOBRO",
                        Pristup="Slobodan pristup", Digitalization="ignored", Digitization="ignored")
        self.assertEqual(list(catalogue_fields(rows)), [
            ("Notes", "Javno dobro"), ("Language", "English; Portuguese, Spanish"),
            ("Type", "musical material • printed music"), ("Rights", "Public domain"),
            ("Access", "Free access")])

    def test_multilingual_manifest(self):
        rows = [{"label": {"hr": ["Vrsta"]}, "value": {"hr": ["poezija"], "en": ["poetry"]}},
                {"label": "Jezik", "value": "češki / slovenski / hrvatski jezik"},
                {"label": "Vrsta", "value": "unlisted term"}]
        self.assertEqual(list(catalogue_fields(rows)), [
            ("Type", "poetry"), ("Language", "Czech / Slovenian / Croatian"),
            ("Type", "unlisted term")])


if __name__ == "__main__":
    unittest.main()
