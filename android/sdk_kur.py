#!/usr/bin/env python3
"""One-time download of the Android platform and build tools for derle.sh.

Google's Android SDK license is shown first; nothing is downloaded unless it
is accepted. Only the two packages the phone app needs are installed, into
~/.local/share/elfare/android-sdk (no Android Studio, no Gradle).
"""
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import xml.etree.ElementTree as ET

REPOSITORY = "https://dl.google.com/android/repository/"
INDEX = REPOSITORY + "repository2-3.xml"
LICENSE = "android-sdk-license"
# SDK package -> folder inside the SDK root, as sdkmanager would place it.
PACKAGES = {"platforms;android-35": "platforms/android-35",
            "build-tools;35.0.0": "build-tools/35.0.0"}
SDK = Path(os.environ.get("ELFARE_ANDROID_SDK") or Path.home()/".local/share/elfare/android-sdk")


@dataclass(frozen=True)
class Archive:
    url: str
    sha1: str
    size: int


def find_archives(xml_text):
    """The linux (or host independent) archive of every package in PACKAGES."""
    found = {}
    for package in ET.fromstring(xml_text).findall("remotePackage"):
        path = package.get("path")
        if path not in PACKAGES:
            continue
        license = package.find("uses-license")
        if license is None or license.get("ref") != LICENSE:
            continue
        for archive in package.findall("archives/archive"):
            if archive.findtext("host-os") not in (None, "linux"):
                continue
            if archive.findtext("host-arch") not in (None, "x64"):
                continue
            complete = archive.find("complete")
            checksum = complete.find("checksum")
            if checksum is None or checksum.get("type") != "sha1":
                continue
            found[path] = Archive(REPOSITORY + complete.findtext("url").strip(),
                                  checksum.text.strip().lower(), int(complete.findtext("size")))
            break
    return found


def license_text(xml_text):
    for license in ET.fromstring(xml_text).findall("license"):
        if license.get("id") == LICENSE:
            return license.text or ""
    return ""


def installed(sdk=SDK):
    return all((sdk/folder/"source.properties").is_file() for folder in PACKAGES.values())


def fetch(url, target, size=0):
    digest = hashlib.sha1()
    done, shown = 0, -1
    with urllib.request.urlopen(url, timeout=60) as response, open(target, "wb") as out:
        while chunk := response.read(1 << 16):
            out.write(chunk)
            digest.update(chunk)
            done += len(chunk)
            if size:
                percent = done*100 // size
                if percent // 10 != shown // 10:
                    print(f"  %{percent}", flush=True)
                    shown = percent
    return digest.hexdigest()


def unpack(zip_file, target):
    """Extract a package zip and move its single top-level folder to target."""
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        # unzip keeps the executable bits of aapt2, d8, zipalign and apksigner.
        subprocess.run(["unzip", "-q", str(zip_file), "-d", tmp], check=True)
        tops = [p for p in Path(tmp).iterdir()]
        if len(tops) != 1 or not tops[0].is_dir():
            raise RuntimeError(f"Beklenmeyen arşiv yapısı: {zip_file.name}")
        if target.exists():
            shutil.rmtree(target)
        tops[0].rename(target)


def ask(question):
    try:
        return input(question).strip().lower() in ("evet", "e")
    except EOFError:
        return False


def main():
    if installed():
        print(f"Android derleme araçları zaten kurulu: {SDK}")
        return 0
    if not shutil.which("unzip"):
        print("unzip bulunamadı. Önce: sudo apt-get install unzip", file=sys.stderr)
        return 1
    print("Google'ın Android paket listesi alınıyor…", flush=True)
    try:
        with urllib.request.urlopen(INDEX, timeout=60) as response:
            xml_text = response.read().decode("utf-8")
    except OSError as e:
        print(f"Liste alınamadı: {e}. İnternet bağlantını kontrol edip yeniden dene.", file=sys.stderr)
        return 1
    archives = find_archives(xml_text)
    missing = [p for p in PACKAGES if p not in archives]
    if missing:
        print(f"Google'ın listesinde bulunamadı: {', '.join(missing)}", file=sys.stderr)
        return 1
    text = license_text(xml_text)
    print("\n" + "="*72 + "\n" + text.strip() + "\n" + "="*72 + "\n")
    total = sum(a.size for a in archives.values()) / 1e6
    print(f"Yukarıdaki Android SDK lisansı, indirilecek iki paket için geçerli "
          f"(platform 35 ve build-tools 35.0.0, toplam yaklaşık {total:.0f} MB).")
    if not ask("Lisansı kabul ediyor musun? (evet/hayır): "):
        print("Kabul edilmedi. Hiçbir şey indirilmedi.")
        return 1
    SDK.mkdir(parents=True, exist_ok=True)
    # The same record sdkmanager keeps, so its tools also see the acceptance.
    (SDK/"licenses").mkdir(exist_ok=True)
    (SDK/"licenses"/LICENSE).write_text("\n" + hashlib.sha1(text.encode()).hexdigest())
    for path, archive in archives.items():
        target = SDK/PACKAGES[path]
        target.parent.mkdir(parents=True, exist_ok=True)
        print(f"İndiriliyor: {path} ({archive.size/1e6:.0f} MB)", flush=True)
        with tempfile.TemporaryDirectory() as tmp:
            zip_file = Path(tmp)/archive.url.rsplit("/", 1)[-1]
            try:
                sha1 = fetch(archive.url, zip_file, archive.size)
            except OSError as e:
                print(f"İndirme başarısız: {e}. Yeniden dene.", file=sys.stderr)
                return 1
            if sha1 != archive.sha1:
                print(f"Dosya bozuk indi ({path}). Yeniden dene.", file=sys.stderr)
                return 1
            unpack(zip_file, target)
    if not installed():
        print("Paketler açıldı ama beklenen dosyalar yok.", file=sys.stderr)
        return 1
    print(f"Android derleme araçları kuruldu: {SDK}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
