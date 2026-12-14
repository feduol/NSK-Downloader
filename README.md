# NSK Downloader

NSK Downloader is a desktop application designed to facilitate access to freely available and public-domain images that the **National and University Library in Zagreb (NSK)** has already published on [digitalna.nsk.hr](https://digitalna.nsk.hr/). The Python source code is also available.

By entering an item ID or pasting an NSK catalogue link, users can retrieve the source’s bibliographic metadata, including its title, author and publication details. The application uses the International Image Interoperability Framework (IIIF) to download JPEG images at the full resolution provided by NSK and generate PDF files without image recompression, preserving the original image quality and page order.

## Download

Choose the package for your computer in [**Releases**](https://github.com/feduol/NSK-Downloader/releases/latest). The desktop packages include Python and the application dependencies.

| System | Package | How to start |
| --- | --- | --- |
| Windows x64 | [NSK-Downloader-Windows-x64.exe](https://github.com/feduol/NSK-Downloader/releases/latest/download/NSK-Downloader-Windows-x64.exe) | Open the executable. |
| macOS, Apple silicon | [NSK-Downloader-macOS-arm64.zip](https://github.com/feduol/NSK-Downloader/releases/latest/download/NSK-Downloader-macOS-arm64.zip) | Unzip and open **NSK Downloader.app**. |
| macOS, Intel | [NSK-Downloader-macOS-x64.zip](https://github.com/feduol/NSK-Downloader/releases/latest/download/NSK-Downloader-macOS-x64.zip) | Unzip and open **NSK Downloader.app**. |
| Linux x86-64 (glibc 2.35 or later) | [NSK-Downloader-Linux-x64.tar.gz](https://github.com/feduol/NSK-Downloader/releases/latest/download/NSK-Downloader-Linux-x64.tar.gz) | Extract the archive and run `./NSK-Downloader` from a graphical desktop. |
| Python | [nsk_downloader.py](nsk_downloader.py) and [requirements.txt](requirements.txt) | Follow the Python setup below. |

The Windows executable is unsigned. The Mac apps are signed locally and have not been notarized by Apple. Your operating system may display a warning. Each release includes SHA-256 checksums. You can also inspect the code and run it with Python.

## Example

1. Enter [852560](https://digitalna.nsk.hr/?pr=i&id=852560) or paste its NSK link. The catalogue shows Stephen Heller’s *15 izabranih melodičnih vježbi*, Op. 47.
2. Review **Rights** and **Access**. This example shows **Public domain** and **Free access**. Use **Copy details** to copy the catalogue information and source URL.
3. Choose **Download images** to save the JPEGs in the order shown in the viewer. Choose **Download PDF** for a single file. To save both at once, select **Keep images with PDF** before choosing **Download PDF**.

The default location is `Downloads/852560/`. The folder holds `0001.jpg` through `0036.jpg` and, if requested, `852560.pdf`. This example contains 36 scans including covers. **Change** selects a different parent folder.

NSK Downloader reads the public IIIF manifest and checks each JPEG against the dimensions reported by NSK’s image service. It verifies the embedded JPEG bytes on every PDF page before saving. Existing verified downloads can be reused. Files with different content are left intact.

## Run with Python

Use Python 3.13 with Tk support. Download the two Python release files into one directory and run the following commands there. On Windows, use `py -3.13` in place of `python3`.

```sh
python3 -m pip install -r requirements.txt
python3 nsk_downloader.py
```

On Linux, use a virtual environment and install your distribution’s Tk support for Python if necessary. The command-line interface also accepts a numeric ID or a complete NSK item URL.

```sh
python3 nsk_downloader.py 852560 --mode info
python3 nsk_downloader.py 852560 --mode images
python3 nsk_downloader.py 852560 --mode pdf
python3 nsk_downloader.py 852560 --mode both --output ~/Downloads
```

## Source and reuse

The [NSK catalogue](https://digitalna.nsk.hr/) is the source of the scans and descriptive data. This independent project distributes the software only. It uses the library’s public image service and requires no account. A record’s access status and its copyright status are separate. Check both on the original record before downloading or reusing an image.

English labels and translations are provided for common catalogue terms. Titles, names and imprints retain their original wording. Unrecognized terms are preserved. The app keeps local checksums for previously saved scans so it can reuse them when creating a PDF.

## Build and test

From a clean Python 3.13 environment in the source directory, run the following commands on the target operating system.

```sh
python3 -m pip install -r requirements-build.txt
python3 -m unittest -v
python3 build.py
```

The build uses PyInstaller and runs the packaged program with an offline test of the GUI toolkit and PDF conversion. A graphical session is needed for that test. On headless Linux hosts, use `xvfb-run -a python3 build.py`. Release packages are written to `release/`.
