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
TOOLS_NS   = "http://schemas.android.com/tools"
ET.register_namespace("android", ANDROID_NS)
ET.register_namespace("tools",   TOOLS_NS)


def _serialize(el: ET.Element) -> str:
    """Emit a single element as XML. Iter 213c — strip the redundant
    `xmlns:android="…"` / `xmlns:tools="…"` that ElementTree tacks on
    to every serialised child (the manifest root already declares
    them). AGP's stricter manifest merger has been known to reject
    the duplicate on some elements."""
    xml = ET.tostring(el, encoding="unicode")
    xml = xml.replace(f' xmlns:android="{ANDROID_NS}"', "")
    xml = xml.replace(f' xmlns:tools="{TOOLS_NS}"',     "")
    return xml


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
    # </application>. Activities with tools:node="merge" are merged
    # into the existing activity block by android:name instead of
    # duplicated.
    app_extra = additions_root.find("application")
    if app_extra is not None:
        tools_ns = "http://schemas.android.com/tools"
        merge_activities: list[ET.Element] = []
        regular_children: list[ET.Element] = []
        for c in app_extra:
            node_op = c.get(f"{{{tools_ns}}}node")
            if c.tag == "activity" and node_op == "merge":
                merge_activities.append(c)
            else:
                regular_children.append(c)

        # 2a) merge activity intent-filters into the existing block.
        for act in merge_activities:
            name = act.get(f"{{{ANDROID_NS}}}name")
            if not name:
                continue
            # Ensure `tools` namespace is declared on the target manifest
            # so xmlns:tools="…" doesn't need to be re-added inline.
            if 'xmlns:tools' not in target_src:
                target_src = target_src.replace(
                    'xmlns:android="http://schemas.android.com/apk/res/android"',
                    'xmlns:android="http://schemas.android.com/apk/res/android"'
                    ' xmlns:tools="http://schemas.android.com/tools"',
                    1,
                )
            filters_xml = "\n            ".join(
                _serialize(child).strip() for child in act
            )
            # Look for the target <activity … android:name="…MainActivity">
            # closing tag and inject before it.
            # Match the activity block: opening tag with our name, up
            # to its </activity>. Inject filters right before </activity>.
            simple_name = name.rsplit(".", 1)[-1]
            pattern = re.compile(
                r'(<activity\b[^>]*android:name="(?:[^"]*\.)?'
                + re.escape(simple_name)
                + r'"[^>]*>)(.*?)</activity>',
                re.DOTALL,
            )
            m2 = pattern.search(target_src)
            if not m2:
                # Fall back to appending as-is if we can't locate it.
                regular_children.append(act)
                continue
            existing_body = m2.group(2)
            new_body = existing_body.rstrip() + \
                "\n            " + filters_xml + "\n        "
            target_src = target_src[:m2.start()] + \
                m2.group(1) + new_body + "</activity>" + \
                target_src[m2.end():]

        if regular_children:
            service_snippets = "\n        ".join(
                _serialize(c).strip() for c in regular_children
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
