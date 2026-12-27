"""Finish the staging tree and archive it without host metadata."""
import gzip
import json
from pathlib import Path
import shutil
import sys
import tarfile
import zipfile


def package(root, stage, boot, output):
    metadata = root / "unos/installer_data.json"
    json.loads(metadata.read_bytes())
    for path in (metadata, root / "LICENSE", root / "unos/NOTICES.md", root / "unos/boot/COPYING"):
        shutil.copyfile(path, stage / path.name)
    shutil.copytree(root / "unos/licenses", stage / "licenses", dirs_exist_ok=True)
    (stage / "os").mkdir(exist_ok=True)
    name = "esp/m1n1/boot.bin"
    with zipfile.ZipFile(stage / "os/unos-boot.zip", "w") as archive:
        for entry in ("esp/", "esp/m1n1/", name):
            info = zipfile.ZipInfo(entry)
            info.external_attr = (0o40755 if info.is_dir() else 0o100644) << 16
            archive.writestr(info, b"" if info.is_dir() else (boot / entry).read_bytes())

    def normalize(info):
        path = Path(info.name)
        if ("__pycache__" in path.parts or path.name.startswith("._")
                or path.name.endswith((".pyc", ".DS_Store"))):
            return None
        info.mtime = info.uid = info.gid = 0
        info.uname = info.gname = ""
        info.mode = 0o777 if info.issym() else 0o755 if info.isdir() or info.mode & 0o111 else 0o644
        return info

    with output.open("wb") as raw, gzip.GzipFile("", "wb", fileobj=raw, mtime=0) as stream:
        with tarfile.open(fileobj=stream, mode="w|") as archive:
            archive.add(stage, arcname=".", filter=normalize)


if __name__ == "__main__":
    package(Path(__file__).resolve().parents[2], Path.cwd(), *map(Path, sys.argv[1:]))
