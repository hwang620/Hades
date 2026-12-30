"""Download pinned trace inputs into the ignored public build tree."""
from hashlib import file_digest
from http.client import IncompleteRead
import os
import subprocess
from pathlib import Path
from shutil import copyfileobj
from tempfile import NamedTemporaryFile
from urllib.request import urlopen
from zipfile import ZipFile, is_zipfile

ROOT = Path("build/sources")
KINETIC = "kinetic_M2_day2.csv"
M2_SHA = "fce3722b8513b63e75a4f9811466cbe01b2d4b9f9f0b8584dd5e3747da1b22a0"
SOLAR = "setupb_merged_2010_11_3_2010_11_24.mat"
RF = "FoRTE-Research/REACT-Artifact"
REV = "4f7bb547fa68b5971617209559aa9fee0adb0a94"
SOURCES = {
    SOLAR: ("1b38a190e3f2e2e214aea93dd9fc5efe66baf45df43880563adea8f5d859c655",
            [f"https://enhants.ee.columbia.edu/images/traces/{SOLAR}"]),
    "rf-obstruction.trace": (
        "6393bc5302634d3fecaf5a858233a8c7cffacd1d146a05391a9ea4518263d44e",
        [f"https://raw.githubusercontent.com/{RF}/{REV}/traces/rf-obstruction.trace",
         f"https://cdn.jsdelivr.net/gh/{RF}@{REV}/traces/rf-obstruction.trace"]),
    "TP001_env1.h5": ("0e20a99436528e5a4e765a6280a78acc00c307ab13e38c67d5eb618f74463584",
                      ["https://dataverse.lib.virginia.edu/api/access/datafile/36359"]),
}


def matches(path, digest):
    with path.open("rb") as src:
        return file_digest(src, "sha256").hexdigest() == digest


def install(stream, target, digest):
    with NamedTemporaryFile(dir=target.parent, delete=False) as out:
        tmp = Path(out.name)
        try:
            copyfileobj(stream, out, 1024 * 1024)
            out.close()
            if not matches(tmp, digest):
                raise ValueError(f"SHA-256 mismatch for {target.name}")
            tmp.replace(target)
        finally:
            tmp.unlink(missing_ok=True)


def kinetic(target):
    # DataPort issues temporary links. Do not print or persist signed URLs.
    local = os.getenv("HADES_M2")
    url = os.getenv("HADES_M2_URL")
    if not local and not url:
        raise SystemExit("Set HADES_M2 to M2.zip or the M2 day 2 CSV from "
                         "https://doi.org/10.15783/C73W29, or HADES_M2_URL to its authorized HTTPS URL.")
    with NamedTemporaryFile(dir=ROOT) as tmp:
        if local:
            path = Path(local)
        else:
            if not url.startswith("https://"):
                raise ValueError("HADES_M2_URL requires HTTPS")
            with urlopen(url, timeout=90) as src:
                copyfileobj(src, tmp)
            tmp.flush()
            path = Path(tmp.name)
        if not is_zipfile(path):
            with path.open("rb") as src:
                install(src, target, M2_SHA)
            return
        with ZipFile(path) as archive:
            for entry in archive.infolist():
                if entry.file_size != 78816550:
                    continue
                with archive.open(entry) as src:
                    if file_digest(src, "sha256").hexdigest() == M2_SHA:
                        with archive.open(entry) as data:
                            install(data, target, M2_SHA)
                        return
        raise ValueError("M2 archive does not contain the pinned day 2 recording")


def download(url, path, digest):
    # WSL can use the host network stack with an explicitly selected curl.
    if curl := os.getenv("HADES_CURL"):
        with NamedTemporaryFile(dir=path.parent) as tmp:
            subprocess.run([curl, "-q", "-fsSL", "--retry", "2", "--connect-timeout", "15",
                            "--proto", "=https", url], stdout=tmp, check=True)
            tmp.seek(0)
            install(tmp, path, digest)
    else:
        with urlopen(url, timeout=60) as stream:
            install(stream, path, digest)


def fetch():
    ROOT.mkdir(parents=True, exist_ok=True)
    path = ROOT / KINETIC
    if not path.exists() or not matches(path, M2_SHA):
        kinetic(path)
    for name, (digest, urls) in SOURCES.items():
        path = ROOT / name
        if path.exists() and matches(path, digest):
            continue
        print("Fetching", name, flush=True)
        for attempt in range(3):
            try:
                download(urls[attempt % len(urls)], path, digest)
                break
            except (OSError, ValueError, IncompleteRead, subprocess.CalledProcessError):
                if attempt == 2:
                    raise
    print("Verified four source recordings", flush=True)
    return ROOT
