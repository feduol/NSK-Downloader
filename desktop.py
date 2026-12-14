"""Entry point for the packaged app, including its offline smoke check."""
from pathlib import Path
import sys
import tempfile
import threading

from PIL import Image
import nsk_downloader as nsk


def exercise_pdf(folder):
    # Two distinct, synthetic pages make ordering errors visible without using NSK.
    images, hashes = [], []
    for page, color in enumerate(("blue", "orange"), 1):
        path = folder / f"{page:04}.jpg"
        Image.new("RGB", (240 + page, 320), color).save(path, format="JPEG")
        data = path.read_bytes()
        nsk.verify_jpeg(data, (240 + page, 320))
        images.append(path)
        hashes.append(nsk.digest(data))
    record = nsk.Record("1", "PDF test • čćž", (("Author", "Example"),), ())
    target = folder / "test.pdf"
    nsk.write_pdf(record, images, hashes, target, threading.Event())
    with nsk.pikepdf.Pdf.open(target) as pdf:
        if len(pdf.pages) != 2 or str(pdf.docinfo.Title) != record.title:
            raise RuntimeError("Incorrect PDF title or page count")
        for page, source in zip(pdf.pages, images):
            if list(page.images.values())[0].read_raw_bytes() != source.read_bytes():
                raise RuntimeError("JPEG data changed inside the PDF")


def smoke_test():
    import tkinter as tk
    from PIL import ImageTk

    root = tk.Tk()
    root.withdraw()
    try:
        # Exercise the native Tcl/Tk, Pillow bridge and the PDF backend.
        photo = ImageTk.PhotoImage(Image.new("RGB", (16, 16)), master=root)
        if photo.width() != 16:
            raise RuntimeError("Preview failed")
        root.update_idletasks()
        with tempfile.TemporaryDirectory() as tmp:
            exercise_pdf(Path(tmp))
    finally:
        root.destroy()


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        smoke_test()
    else:
        nsk.main()
