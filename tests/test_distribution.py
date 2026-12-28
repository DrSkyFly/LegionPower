"""Cross-check published filenames, project links and documentation screenshots."""
from pathlib import Path
import re
import struct
import unittest
from legion_power import __version__

ROOT = Path(__file__).resolve().parents[1]
APP = re.search(r"^Version: (\S+)", (ROOT / "packaging/app.control").read_text(), re.M)[1]
MODULE = re.search(r"^Version: (\S+)", (ROOT / "packaging/driver.control").read_text(), re.M)[1]


class DistributionTest(unittest.TestCase):
    def test_local_links_and_images(self):
        for doc in [*ROOT.glob("*.md"), *ROOT.glob("docs/*.md")]:
            for target in re.findall(r"\]\(([^ )]+)\)", doc.read_text()):
                if target.startswith(("https://", "#")):
                    continue
                path = (doc.parent / target.split("#")[0]).resolve()
                self.assertTrue(path.is_relative_to(ROOT) and path.is_file(), (doc.name, target))
                if path.suffix == ".png":
                    lang = "en" if doc.name.endswith(".en.md") else "ru"
                    self.assertTrue(path.stem.endswith("-" + lang), (doc.name, path.name))

    def test_release_links_and_metadata(self):
        self.assertEqual(__version__, APP)
        downloads = {f"legion-power_{APP}_all.deb", f"legion-power-{APP}-1.noarch.rpm",
                     f"legion-power-{APP}-1-any.pkg.tar.zst", f"legion-power-{APP}.tar.xz",
                     f"legion-power-extra-dkms_{MODULE}_all.deb",
                     f"legion-power-extra-dkms-{MODULE}-1.noarch.rpm",
                     f"legion-power-extra-dkms-{MODULE}-1-any.pkg.tar.zst", "SHA256SUMS"}
        for path in (ROOT / "README.md", ROOT / "README.en.md"):
            links = set(re.findall(r"releases/download/v" + re.escape(APP) + r"/([^)]+)", path.read_text()))
            self.assertEqual(links, downloads)
        self.assertIn(f"pkgver={APP}\n", (ROOT / "packaging/PKGBUILD.in").read_text())
        self.assertRegex((ROOT / "packaging/legion-power.spec").read_text(), r"Version:\s+" + re.escape(APP))
        self.assertIn(f'PACKAGE_VERSION="{MODULE}"', (ROOT / "driver/dkms.conf").read_text())
        self.assertIn(f"pkgver={MODULE}\n", (ROOT / "packaging/PKGBUILD.dkms.in").read_text())
        self.assertRegex((ROOT / "packaging/legion-power-extra-dkms.spec").read_text(),
                         r"Version:\s+" + re.escape(MODULE))
        self.assertIn(f'MODULE_VERSION("{MODULE}")', (ROOT / "driver/legion_power_extra.c").read_text())
        for path in ("packaging/PKGBUILD.in", "packaging/legion-power.spec", "driver/legion_power_extra.c",
                     "packaging/PKGBUILD.dkms.in", "packaging/legion-power-extra-dkms.spec"):
            self.assertIn("GPL-2.0-only", (ROOT / path).read_text())

    def test_screenshots_no_text_or_exif_metadata(self):
        images = list((ROOT / "docs").rglob("*.png"))
        self.assertEqual({p.name for p in images},
                         {f"{kind}-{lang}.png" for kind in ("custom", "monitor", "watts") for lang in ("ru", "en")})
        for path in images:
            data = path.read_bytes()
            self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
            pos = 8
            while pos < len(data):
                size, kind = struct.unpack_from(">I4s", data, pos)
                self.assertNotIn(kind, (b"tEXt", b"iTXt", b"zTXt", b"eXIf"), path.name)
                pos += size + 12
            self.assertEqual(pos, len(data))
