#!/usr/bin/env python3
"""merge-manifest.py — inject Rescigo permissions and <service> into a
Capacitor-generated AndroidManifest.xml.

Usage:
    merge-manifest.py <target-AndroidManifest.xml> <additions.xml>

The additions file must be a full <manifest> document whose direct
children (uses-permission, queries) are copied at the manifest level
and whose <application>'s children are inserted right before the
closing </application> tag of the target.
"""
import re
import sys
import xml.etree.ElementTree as ET

ANDROID_NS = "http://schemas.android.com/apk/res/android"
ET.register_namespace("android", ANDROID_NS)


def _serialize(el: ET.Element) -> str:
    return ET.tostring(el, encoding="unicode")


def main(target_path: str, additions_path: str) -> None:
    target_src = open(target_path, encoding="utf-8").read()
    additions_tree = ET.parse(additions_path)
    additions_root = additions_tree.getroot()

    # 1) Manifest-level additions (uses-permission, queries) — insert
    # right after the opening <manifest ...> tag.
    manifest_children = [
        child for child in additions_root
        if child.tag not in ("application",)
    ]
    inject_manifest = "\n    ".join(
        _serialize(c).strip() for c in manifest_children)

    m = re.search(r"<manifest[^>]*>", target_src)
    if not m:
        raise SystemExit("target manifest has no <manifest> tag")
    insert_at = m.end()
    target_src = (
        target_src[:insert_at]
        + "\n    " + inject_manifest + "\n"
        + target_src[insert_at:]
    )

    # 2) <application> children (services, receivers) — insert before
    # </application>.
    app_extra = additions_root.find("application")
    if app_extra is not None:
        service_snippets = "\n        ".join(
            _serialize(c).strip() for c in app_extra
        )
        target_src = re.sub(
            r"</application>",
            "        " + service_snippets + "\n    </application>",
            target_src, count=1,
        )

    open(target_path, "w", encoding="utf-8").write(target_src)
    print(f"✔ merged {additions_path} → {target_path}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(__doc__)
        raise SystemExit(1)
    main(sys.argv[1], sys.argv[2])
