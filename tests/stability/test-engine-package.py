#!/usr/bin/env python3
"""Reject corrupt/misidentified engine archives and strip redirect credentials."""
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import plistlib
import re
import shutil
import tempfile
import subprocess
import unittest
from unittest.mock import patch
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("engine_package", ROOT / "tools/release/prepare-prebuilt-gecko.py")
engine = importlib.util.module_from_spec(spec)
spec.loader.exec_module(engine)

class EnginePackageTests(unittest.TestCase):
    def test_020_error_headers_match_pinned_generator_and_bridge_symbols(self):
        headers = ROOT / "tools/prebuilt-gecko-headers-020"
        generator = headers / "source/ErrorList.py"
        namespace = {}
        exec(compile(generator.read_text(), str(generator), "exec"), namespace)
        generated = io.StringIO()
        namespace["error_list_h"](generated)
        self.assertEqual((headers / "ErrorList.h").read_text(), generated.getvalue())
        self.assertIn('#include "ErrorList.h"', (headers / "nsError.h").read_text())
        self.assertTrue((headers / "mozilla/Likely.h").is_file())
        bridge = (ROOT / "browser/GeckoView/Support/WebRequestErrorBridge.mm").read_text()
        names = re.findall(r"case (NS_ERROR_\w+):", bridge)
        self.assertEqual(len(names), 27)
        for name in names:
            self.assertIn(name, namespace["errors"])

    def test_019_error_headers_match_pinned_generator_and_bridge_symbols(self):
        headers = ROOT / "tools/prebuilt-gecko-headers-019"
        generator = headers / "source/ErrorList.py"
        namespace = {}
        exec(compile(generator.read_text(), str(generator), "exec"), namespace)
        generated = io.StringIO()
        namespace["error_list_h"](generated)
        self.assertEqual((headers / "ErrorList.h").read_text(), generated.getvalue())
        self.assertIn('#include "ErrorList.h"', (headers / "nsError.h").read_text())
        self.assertTrue((headers / "mozilla/Likely.h").is_file())
        bridge = (ROOT / "browser/GeckoView/Support/WebRequestErrorBridge.mm").read_text()
        names = re.findall(r"case (NS_ERROR_\w+):", bridge)
        self.assertEqual(len(names), 27)
        for name in names:
            self.assertIn(name, namespace["errors"])

    def test_020_releases_select_matching_engine_and_reject_each_other(self):
        for release, expected_version, commit in [
            ("020", "0.20.0", engine.RELEASE_020_COMMIT),
            ("0201", "0.20.1", engine.RELEASE_0201_COMMIT),
        ]:
            other_version, other_build = (
                ("0.20.1", engine.RELEASE_0201_COMMIT[:7]) if release == "020"
                else ("0.20.0", engine.RELEASE_020_COMMIT[:7])
            )
            for version, build in [
                (expected_version, commit[:7]),
                (other_version, other_build),
                (expected_version, other_build),
            ]:
                with self.subTest(release=release, version=version, build=build):
                    self.check_020_package(release, expected_version, commit, version, build)

    def test_0221_requires_both_metal_angle_libraries(self):
        commit = engine.RELEASE_0221_COMMIT
        for missing in [None, "libEGL.dylib", "libGLESv2.dylib"]:
            with self.subTest(missing=missing):
                self.check_020_package(
                    "0221", "0.22.1", commit, "0.22.1", commit[:7],
                    engine_tag="FIREFOX_160_0_RELEASE", gecko_version="160.0",
                    extra_libraries={"libEGL.dylib", "libGLESv2.dylib"}, missing=missing,
                )

    def test_0233_requires_both_metal_angle_libraries(self):
        commit = engine.RELEASE_0233_COMMIT
        for missing in [None, "libEGL.dylib", "libGLESv2.dylib"]:
            with self.subTest(missing=missing):
                self.check_020_package(
                    "0233", "0.23.3", commit, "0.23.3", commit[:7],
                    engine_tag="FIREFOX_161_0_RELEASE", gecko_version="161.0",
                    extra_libraries={"libEGL.dylib", "libGLESv2.dylib"}, missing=missing,
                )

    def test_0251_requires_both_metal_angle_libraries(self):
        commit = engine.RELEASE_0251_COMMIT
        for missing in [None, "libEGL.dylib", "libGLESv2.dylib"]:
            with self.subTest(missing=missing):
                self.check_020_package(
                    "0251", "0.25.1", commit, "0.25.1", commit[:7],
                    engine_tag="FIREFOX_162_0_RELEASE", gecko_version="162.0",
                    extra_libraries={"libEGL.dylib", "libGLESv2.dylib"}, missing=missing,
                )

    def check_020_package(self, release, expected_version, commit, version, build, *,
                          engine_tag="FIREFOX_159_0_RELEASE", gecko_version="159.0",
                          extra_libraries=frozenset(), missing=None):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "engine").mkdir()
            (root / "engine/release.txt").write_text(f"{engine_tag}\n")
            shutil.copytree(ROOT / "tools/prebuilt-gecko-headers-020", root / "tools/prebuilt-gecko-headers-020")
            if release == "0251":
                shutil.copytree(ROOT / "tools/prebuilt-gecko-headers-0251", root / "tools/prebuilt-gecko-headers-0251")
            package = root / "release.tipa"
            with zipfile.ZipFile(package, "w") as archive:
                archive.writestr(engine.PREFIX + "Info.plist", plistlib.dumps({
                    "CFBundleShortVersionString": version, "CFBundleVersion": build,
                }))
                for library in (engine.LIBRARIES | extra_libraries) - {missing}:
                    archive.writestr(engine.PREFIX + "Frameworks/" + library, b"fixture")
                for resource in ["chrome.manifest", "chrome/test", "components/test", "defaults/test", "res/test", "default-theme/manifest.json"]:
                    archive.writestr(engine.RUNTIME + resource, b"fixture")
            digest = hashlib.sha256(package.read_bytes()).hexdigest()
            with patch.object(engine, "ROOT", root), patch.object(engine, f"RELEASE_{release}_SHA256", digest), patch.object(engine, "verify_engine_sources") as verify, patch("sys.argv", ["prepare", f"--release-{release}", "--package", str(package)]):
                if (version, build) != (expected_version, commit[:7]):
                    with self.assertRaisesRegex(RuntimeError, "version/build mismatch"):
                        engine.main()
                    return
                if missing is not None:
                    with self.assertRaisesRegex(RuntimeError, re.escape(missing)):
                        engine.main()
                    return
                engine.main()
                verify.assert_called_once_with(commit, False)
            dist = root / "engine/firefox/obj-aarch64-apple-ios/dist"
            self.assertEqual((dist / "include/mozilla-config.h").read_text(), f'#define MOZILLA_VERSION "{gecko_version}"\n')
            for library in extra_libraries:
                self.assertEqual((dist / "bin" / library).read_bytes(), b"fixture")
            bridge = (dist / "include/GeckoView/GeckoViewSwiftSupport.h").read_text()
            if release == "0251":
                self.assertIn("GeckoViewFetch(", bridge)
                self.assertIn("KillContentProcesses(", (dist / "include/GeckoView/IOSBootstrap.h").read_text())
                self.assertIn("NS_BASE_STREAM_INCOMPLETE", (dist / "include/ErrorList.h").read_text())
            self.assertIn("@protocol GeckoViewKeyCommandDelegate", bridge)
            self.assertIn("errorPageURI", bridge)
            self.assertIn("reloadWithHttpsOnlyExceptionForPageURI:", bridge)
            for header in ["nsError.h", "ErrorList.h", "mozilla/Likely.h"]:
                self.assertTrue((dist / "include" / header).is_file(), header)

    def test_019_selects_matching_engine_headers_and_rejects_other_builds(self):
        for version, build in [("0.19.0", "24a99b7"), ("0.18.0", "860bb6f"), ("0.19.0", "incorrect")]:
            with self.subTest(version=version, build=build), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / "engine").mkdir()
                (root / "engine/release.txt").write_text("FIREFOX_158_0_1_RELEASE\n")
                shutil.copytree(ROOT / "tools/prebuilt-gecko-headers-019", root / "tools/prebuilt-gecko-headers-019")
                package = root / "release.tipa"
                with zipfile.ZipFile(package, "w") as archive:
                    archive.writestr(engine.PREFIX + "Info.plist", plistlib.dumps({
                        "CFBundleShortVersionString": version, "CFBundleVersion": build,
                    }))
                    for library in engine.LIBRARIES:
                        archive.writestr(engine.PREFIX + "Frameworks/" + library, b"fixture")
                    for resource in ["chrome.manifest", "chrome/test", "components/test", "defaults/test", "res/test", "default-theme/manifest.json"]:
                        archive.writestr(engine.RUNTIME + resource, b"fixture")
                digest = hashlib.sha256(package.read_bytes()).hexdigest()
                with patch.object(engine, "ROOT", root), patch.object(engine, "RELEASE_019_SHA256", digest), patch.object(engine, "verify_engine_sources") as verify, patch("sys.argv", ["prepare", "--release-019", "--package", str(package)]):
                    if (version, build) != ("0.19.0", "24a99b7"):
                        with self.assertRaisesRegex(RuntimeError, "version/build mismatch"):
                            engine.main()
                        continue
                    engine.main()
                    verify.assert_called_once_with(engine.RELEASE_019_COMMIT, False)
                dist = root / "engine/firefox/obj-aarch64-apple-ios/dist"
                self.assertEqual((dist / "include/mozilla-config.h").read_text(), '#define MOZILLA_VERSION "158.0.1"\n')
                bridge = (dist / "include/GeckoView/GeckoViewSwiftSupport.h").read_text()
                self.assertIn("@protocol GeckoViewKeyCommandDelegate", bridge)
                self.assertIn("errorPageURI", bridge)
                self.assertIn("reloadWithHttpsOnlyExceptionForPageURI:", bridge)
                for header in ["nsError.h", "ErrorList.h", "mozilla/Likely.h"]:
                    self.assertTrue((dist / "include" / header).is_file(), header)

    def test_018_selects_matching_engine_headers_and_rejects_other_builds(self):
        for version, build in [("0.18.0", "860bb6f"), ("0.17.1", "c4b79f7"), ("0.18.0", "incorrect")]:
            with self.subTest(version=version, build=build), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / "engine").mkdir()
                (root / "engine/release.txt").write_text("FIREFOX_158_0_RELEASE\n")
                shutil.copytree(ROOT / "tools/prebuilt-gecko-headers-018", root / "tools/prebuilt-gecko-headers-018")
                package = root / "release.tipa"
                with zipfile.ZipFile(package, "w") as archive:
                    archive.writestr(engine.PREFIX + "Info.plist", plistlib.dumps({
                        "CFBundleShortVersionString": version, "CFBundleVersion": build,
                    }))
                    for library in engine.LIBRARIES:
                        archive.writestr(engine.PREFIX + "Frameworks/" + library, b"fixture")
                    for resource in ["chrome.manifest", "chrome/test", "components/test", "defaults/test", "res/test", "default-theme/manifest.json"]:
                        archive.writestr(engine.RUNTIME + resource, b"fixture")
                digest = hashlib.sha256(package.read_bytes()).hexdigest()
                with patch.object(engine, "ROOT", root), patch.object(engine, "RELEASE_018_SHA256", digest), patch.object(engine, "verify_engine_sources") as verify, patch("sys.argv", ["prepare", "--release-018", "--package", str(package)]):
                    if (version, build) != ("0.18.0", "860bb6f"):
                        with self.assertRaisesRegex(RuntimeError, "version/build mismatch"):
                            engine.main()
                        continue
                    engine.main()
                    verify.assert_called_once_with(engine.RELEASE_018_COMMIT, False)
                dist = root / "engine/firefox/obj-aarch64-apple-ios/dist"
                self.assertEqual((dist / "include/mozilla-config.h").read_text(), '#define MOZILLA_VERSION "158.0"\n')
                bridge = (dist / "include/GeckoView/GeckoViewSwiftSupport.h").read_text()
                self.assertIn("@protocol GeckoViewKeyCommandDelegate", bridge)
                self.assertIn("setKeyCommandDelegate:", bridge)

    def test_compile_check_allows_only_editor_implementation_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            subprocess.run(["git", "init", "-q", tmp], check=True)
            native = root / "patches/widget/uikit/GeckoEditableSupport.mm.patch"
            header = native.with_name("GeckoEditableSupport.h.patch")
            native.parent.mkdir(parents=True)
            native.write_text("baseline implementation")
            header.write_text("baseline ABI")
            subprocess.run(["git", "add", "."], cwd=root, check=True)
            subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.org", "commit", "-qm", "Baseline"], cwd=root, check=True)
            base = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
            native.write_text("changed implementation")
            with patch.object(engine, "ROOT", root):
                engine.verify_engine_sources(base, compile_check_only=True)
                with self.assertRaisesRegex(RuntimeError, "source/ABI"):
                    engine.verify_engine_sources(base)
                header.write_text("changed ABI")
                with self.assertRaisesRegex(RuntimeError, "source/ABI"):
                    engine.verify_engine_sources(base, compile_check_only=True)

    def test_archive_integrity_and_payload(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "engine.zip"
            with zipfile.ZipFile(archive, "w") as out:
                out.writestr("Reynard-TrollStore.tipa", b"verified engine")
            with patch.object(engine, "KEYBOARD_ARCHIVE_SHA256", hashlib.sha256(archive.read_bytes()).hexdigest()):
                self.assertEqual(engine.keyboard_engine_package(archive).read_bytes(), b"verified engine")
                archive.write_bytes(archive.read_bytes() + b"modified")
                with self.assertRaisesRegex(RuntimeError, "checksum mismatch"):
                    engine.keyboard_engine_package(archive)
            with zipfile.ZipFile(archive, "w") as out:
                out.writestr("../unwanted", b"other file")
            with patch.object(engine, "KEYBOARD_ARCHIVE_SHA256", hashlib.sha256(archive.read_bytes()).hexdigest()):
                with self.assertRaisesRegex(RuntimeError, "Unexpected files"):
                    engine.keyboard_engine_package(archive)

    def test_wrong_build_metadata_stops_before_download(self):
        metadata = {"workflow_run": {"id": engine.KEYBOARD_RUN, "head_sha": "different build"},
                    "expired": False, "name": "Reynard-TrollStore.tipa",
                    "digest": "sha256:" + engine.KEYBOARD_ARCHIVE_SHA256}
        class Opener:
            calls = 0
            def open(self, request, timeout):
                self.calls += 1
                return io.BytesIO(json.dumps(metadata).encode())
        opener = Opener()
        with tempfile.TemporaryDirectory() as tmp, patch.object(engine, "ROOT", Path(tmp)), patch.dict(engine.os.environ, {"GITHUB_TOKEN": "test-value"}), patch.object(engine.urllib.request, "build_opener", return_value=opener):
            with self.assertRaisesRegex(RuntimeError, "provenance mismatch"):
                engine.keyboard_engine_package()
        self.assertEqual(opener.calls, 1)

    def test_download_redirect_strips_token(self):
        request = urllib.request.Request("https://api.github.com/example", headers={"Authorization": "Bearer test-value"})
        redirected = engine.SafeRedirect().redirect_request(request, None, 302, "Found", {}, "https://example.blob.core.windows.net/artifact")
        self.assertIsNone(redirected.get_header("Authorization"))

if __name__ == "__main__":
    unittest.main()
