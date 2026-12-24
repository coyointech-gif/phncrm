#!/usr/bin/env python3
"""patch-gradle.py — surgical Gradle patcher used by apply-native.sh.

Applies these idempotent edits to a Capacitor-generated `android/`:

  root build.gradle
    • add kotlin-gradle-plugin classpath                 (if missing)

  app/build.gradle
    • apply plugin: 'kotlin-android'                    (if missing)
    • dependencies { implementation 'com.squareup.okhttp3:okhttp:4.12.0' }
    • dependencies { implementation 'androidx.core:core-ktx:1.13.1' }

We do this in Python rather than sed because Capacitor-6 gradle files
mix single- and double-quoted strings, tabs and spaces, and the
different `dependencies { ... }` blocks — brittle for regex-only tools.
"""
import re
import sys
from pathlib import Path


def patch_root_gradle(path: Path) -> None:
    src = path.read_text(encoding="utf-8")
    if "kotlin-gradle-plugin" in src:
        print("  · root gradle already has kotlin-gradle-plugin — skip")
        return
    # Insert classpath inside the dependencies { … } block that contains
    # 'com.android.tools.build:gradle'. Handles single- and double-quotes.
    m = re.search(
        r"(dependencies\s*\{[^}]*?classpath\s*['\"]com\.android\.tools\.build:gradle[^}]*?)(\n\s*\})",
        src, flags=re.DOTALL,
    )
    if not m:
        print("  ! root gradle has no android-gradle-plugin classpath — "
              "aborting Kotlin patch (unusual layout)")
        return
    inject = "\n        classpath \"org.jetbrains.kotlin:kotlin-gradle-plugin:1.9.24\""
    src = src[:m.end(1)] + inject + src[m.end(1):]
    path.write_text(src, encoding="utf-8")
    print("  ✔ root gradle patched (Kotlin classpath added)")


def patch_app_gradle(path: Path, app_pkg: str) -> None:
    src = path.read_text(encoding="utf-8")
    original = src
    import os

    # applicationId  &  namespace
    src = re.sub(
        r'applicationId\s+["\'][^"\']+["\']',
        f'applicationId "{app_pkg}"', src,
    )
    src = re.sub(
        r'namespace\s+["\'][^"\']+["\']',
        f'namespace "{app_pkg}"', src,
    )

    # ── Version override from env (release CI sets these) ────────
    vc = os.environ.get("RESCIGO_VERSION_CODE")
    vn = os.environ.get("RESCIGO_VERSION_NAME")
    if vc:
        src = re.sub(r'versionCode\s+\d+', f'versionCode {int(vc)}', src)
    if vn:
        src = re.sub(r'versionName\s+["\'][^"\']+["\']',
                        f'versionName "{vn}"', src)

    # apply kotlin-android plugin (top of file, once)
    if "kotlin-android" not in src:
        # Prefer "plugins { … }" block if present, else prepend legacy apply.
        m = re.search(r"plugins\s*\{([^}]*)\}", src)
        if m:
            src = src[:m.start(1)] + m.group(1) \
                    + "    id 'kotlin-android'\n    " + src[m.end(1):]
        else:
            src = "apply plugin: 'kotlin-android'\n" + src

    # Add missing implementations into the LAST dependencies { … } block.
    def _add_dep(source: str, coord: str) -> str:
        if coord in source:
            return source
        # Find last dependencies { ... } block.
        matches = list(re.finditer(r"dependencies\s*\{", source))
        if not matches:
            return source
        start = matches[-1].end()
        # Locate matching closing brace.
        depth = 1
        i = start
        while i < len(source) and depth > 0:
            ch = source[i]
            if ch == "{": depth += 1
            elif ch == "}": depth -= 1
            i += 1
        close = i - 1
        insertion = f"\n    implementation '{coord}'"
        return source[:close] + insertion + "\n" + source[close:]

    src = _add_dep(src, "com.squareup.okhttp3:okhttp:4.12.0")
    src = _add_dep(src, "androidx.core:core-ktx:1.13.1")
    src = _add_dep(src, "org.jetbrains.kotlinx:kotlinx-coroutines-android:1.7.3")

    # ── Release signing — injected only when the keystore env vars
    # are all set (CI release job). Debug builds keep the default
    # Capacitor debug signing so `assembleDebug` still works locally.
    ks_path = os.environ.get("RESCIGO_KEYSTORE_PATH")
    ks_pw   = os.environ.get("RESCIGO_KEYSTORE_PASSWORD")
    ks_ali  = os.environ.get("RESCIGO_KEY_ALIAS")
    ks_kpw  = os.environ.get("RESCIGO_KEY_PASSWORD")
    if ks_path and ks_pw and ks_ali and ks_kpw and "rescigoRelease" not in src:
        signing_block = f"""
    signingConfigs {{
        rescigoRelease {{
            storeFile     file("{ks_path}")
            storePassword "{ks_pw}"
            keyAlias      "{ks_ali}"
            keyPassword   "{ks_kpw}"
        }}
    }}
"""
        # Insert signingConfigs at the top of android { … }
        m = re.search(r"android\s*\{", src)
        if m:
            src = src[:m.end()] + signing_block + src[m.end():]
        # Point release buildType at the signing config
        src = re.sub(
            r"(buildTypes\s*\{\s*release\s*\{)",
            r"\1\n            signingConfig signingConfigs.rescigoRelease",
            src, count=1,
        )
        # If there's no release block at all, add a minimal one.
        if "release {" not in src:
            src = re.sub(
                r"(buildTypes\s*\{)",
                r"""\1
        release {
            signingConfig signingConfigs.rescigoRelease
            minifyEnabled false
        }""",
                src, count=1,
            )

    if src != original:
        path.write_text(src, encoding="utf-8")
        print("  ✔ app gradle patched (namespace + kotlin + deps)")
    else:
        print("  · app gradle already fully patched — skip")


def patch_variables(path: Path) -> None:
    """Rescigo Phone v2 (default phone app / InCallService) needs Android 8+; staff phones are Android 10+."""
    if not path.exists():
        return
    src = path.read_text(encoding="utf-8")
    new = re.sub(r"minSdkVersion\s*=\s*\d+", "minSdkVersion = 26", src)
    if new != src:
        path.write_text(new, encoding="utf-8")
        print("  ✔ variables.gradle minSdkVersion = 26")


def patch_lint(path: Path) -> None:
    src = path.read_text(encoding="utf-8")
    if "rescigoLint" in src:
        return
    m = re.search(r"android\s*\{", src)
    if m:
        src = src[:m.end()] + "\n    lint { // rescigoLint\n        checkReleaseBuilds false\n        abortOnError false\n    }\n" + src[m.end():]
        path.write_text(src, encoding="utf-8")
        print("  ✔ app gradle lint relaxed for release")


def main() -> None:
    if len(sys.argv) != 3:
        print("usage: patch-gradle.py <android-dir> <app.pkg.id>")
        raise SystemExit(1)
    android = Path(sys.argv[1])
    app_pkg = sys.argv[2]
    patch_root_gradle(android / "build.gradle")
    patch_app_gradle(android / "app" / "build.gradle", app_pkg)
    patch_variables(android / "variables.gradle")
    patch_lint(android / "app" / "build.gradle")


if __name__ == "__main__":
    main()
