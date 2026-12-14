"""Test downloads without making network requests or using any collection images."""
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock

import nsk_downloader as nsk
from desktop import exercise_pdf


class DownloadTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.parent = Path(tmp.name)
        self.cache = self.parent / "test-cache"
        exercise_pdf(self.parent)
        self.bytes = [(self.parent / f"{i:04}.jpg").read_bytes() for i in (1, 2)]
        self.client = nsk.NSK("852560", threading.Event())
        self.addCleanup(self.client.close)
        self.client.http.get = Mock(side_effect=AssertionError("network not expected"))
        self.info = []
        canvases = []
        for i, index in enumerate(("987", "23"), 1):
            url = nsk.SITE + "admin/api.php?storage=iiif.i&pi=" + index
            service = nsk.SITE + "admin/api.php?storage=iiif.s&pi=" + index + "&rq="
            self.info.append((url, service))
            body = {"@id": url, "service": {"@id": service}, "width": "100", "height": "100"}
            canvases.append({"images": [{"resource": body}]})
        self.record = nsk.parse_manifest("852560", {"sequences": [{"canvases": canvases}]})
        self.client.fetch = Mock(side_effect=self.serve)

    def serve(self, url, kind="json", expected=None):
        for i, (image, service) in enumerate(self.info):
            if url == service + "/info.json":
                return {"@id": image, "width": 241+i, "height": 320}
            if url == image + "/full/full/0/default.jpg":
                self.assertEqual(kind, "jpeg")
                self.assertEqual(expected, (241+i, 320))
                nsk.verify_jpeg(self.bytes[i], expected)
                return self.bytes[i]
        self.fail(f"Unexpected URL {url}")

    def save(self, **kw):
        return nsk.download(self.client, self.record, self.parent, cache=self.cache, **kw)

    def test_images_then_pdf(self):
        folder = self.save()
        self.assertEqual(folder, self.parent / "852560")
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["0001.jpg", "0002.jpg"])
        self.assertEqual([p.read_bytes() for p in sorted(folder.glob("*.jpg"))], self.bytes)
        self.client.fetch.reset_mock()
        pdf = self.save(pdf=True)
        self.client.fetch.assert_not_called()
        self.assertEqual(pdf, folder / "852560.pdf")
        with nsk.pikepdf.Pdf.open(pdf) as doc:
            self.assertEqual([list(p.images.values())[0].read_raw_bytes() for p in doc.pages], self.bytes)

    def test_pdf_only(self):
        pdf = self.save(pdf=True)
        self.assertEqual(list(pdf.parent.iterdir()), [pdf])

    def test_both_and_conflict(self):
        pdf = self.save(pdf=True, keep=True)
        self.assertEqual(len(list(pdf.parent.iterdir())), 3)
        with self.assertRaises(nsk.DownloadError):
            self.save(pdf=True)
        jpg = pdf.parent / "0001.jpg"
        jpg.write_bytes(b"edited")
        with self.assertRaises(nsk.DownloadError):
            self.save()
        self.assertEqual(jpg.read_bytes(), b"edited")

    def test_cancel_before_second_scan(self):
        def progress(done, total, msg):
            if done:
                self.client.stop.set()
        with self.assertRaises(nsk.Cancelled):
            self.save(pdf=True, keep=True, progress=progress)
        self.assertEqual([f.name for f in (self.parent / "852560").iterdir()], ["0001.jpg"])

    def test_reject_small_or_truncated_image(self):
        with self.assertRaises(nsk.DownloadError):
            nsk.verify_jpeg(self.bytes[0], (1000, 1000))
        with self.assertRaises(nsk.DownloadError):
            nsk.verify_jpeg(self.bytes[0][:-40], (241, 320))

    def test_input_validation(self):
        self.assertEqual(nsk.source_id(nsk.SITE + "?pr=i&id=852560"), "852560")
        with self.assertRaises(ValueError):
            nsk.source_id("https://example.com/?id=852560")
        with self.assertRaises(nsk.DownloadError):
            nsk.nsk_url("https://example.com/image.jpg")


if __name__ == "__main__":
    unittest.main()
