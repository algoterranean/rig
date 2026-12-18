#!/bin/sh
# Build Rig.app for this Mac, unsigned but for an ad-hoc signature, into
# dist/ (doc/DISTRIBUTION.md 13, a first step towards stage P1).
#
#   sh packaging/macos/build-app.sh
#
# The app is Electron's own shell with Rig's frontend in it, and a Python
# environment of its own in Contents/Resources/.venv that holds the engine.
# That environment is made from a free-threaded Python 3.15 on this machine
# (RIG_BUILD_PYTHON, by default `python3.15t`), and needs it to stay where
# it is: the app does not yet bring its own runtime, as P2 of the design
# says that it will.  The optional grammars' bindings (tree-sitter) are
# copied from the checkout's .venv, if it has them.  The agents Claude and
# Codex, their adapters and the vendors' programs, are installed into that
# environment by `npm ci` from packaging/agents, so the build needs npm and
# the network.
set -eu

root=$(cd "$(dirname "$0")/../.." && pwd)
out="$root/dist"
app="$out/Rig.app"
res="$app/Contents/Resources"
python="${RIG_BUILD_PYTHON:-python3.15t}"

say() { printf 'build-app: %s\n' "$*"; }

command -v "$python" >/dev/null 2>&1 || { say "no $python: set RIG_BUILD_PYTHON to a free-threaded Python 3.15"; exit 1; }
"$python" -c 'import sys, sysconfig; sys.exit(0 if sys.version_info >= (3, 15) and sysconfig.get_config_var("Py_GIL_DISABLED") else 1)' \
  || { say "$python is not a free-threaded Python 3.15 or newer"; exit 1; }
shell="$root/frontend/node_modules/electron/dist/Electron.app"
[ -d "$shell" ] || { say "no Electron in frontend/node_modules: run npm ci in frontend/"; exit 1; }
command -v npm >/dev/null 2>&1 || { say "no npm, which installs the adapters"; exit 1; }

version=$(sed -n 's/^version = "\(.*\)"$/\1/p' "$root/pyproject.toml" | head -n 1)
commit=$(git -C "$root" rev-parse --short HEAD 2>/dev/null || echo unknown)

say "the frontend"
(cd "$root/frontend" && npm run --silent build >/dev/null 2>&1)

say "the shell"
rm -rf "$app"
mkdir -p "$out"
cp -R "$shell" "$app"
rm -f "$res/default_app.asar"
# Electron's own notices, which the About window shows (FRONTEND 8.5).
cp "$root/frontend/node_modules/electron/dist/LICENSE" "$root/frontend/node_modules/electron/dist/LICENSES.chromium.html" "$res/"
mkdir -p "$res/app"
cp -R "$root/frontend/out" "$res/app/out"
cat >"$res/app/package.json" <<EOF
{
  "name": "rig",
  "productName": "Rig",
  "version": "$version",
  "main": "out/main.cjs"
}
EOF

say "the engine, with $python"
# With copies, not links: a signed bundle may not link to a file outside it.
"$python" -m venv --copies "$res/.venv"
site=$("$res/.venv/bin/python" -c 'import sysconfig; print(sysconfig.get_path("purelib"))')
# The engine is pure Python with no dependencies: its package is copied, and
# the commit that it was built from is written down, as a wheel's build does.
tar -C "$root" --exclude '__pycache__' -cf - rig | tar -C "$site" -xf -
printf '%s\n' "$commit" >"$site/rig/_commit.txt"
mkdir -p "$site/rig-$version.dist-info"
printf 'Metadata-Version: 2.4\nName: rig\nVersion: %s\n' "$version" >"$site/rig-$version.dist-info/METADATA"
printf 'Wheel-Version: 1.0\nGenerator: packaging/macos/build-app.sh\nRoot-Is-Purelib: true\nTag: py3-none-any\n' \
  >"$site/rig-$version.dist-info/WHEEL"
printf '[console_scripts]\nrig = rig.__main__:main\n' >"$site/rig-$version.dist-info/entry_points.txt"
: >"$site/rig-$version.dist-info/RECORD"
# The licences, where a wheel puts them, for the About window (rig/about.py).
mkdir -p "$site/rig-$version.dist-info/licenses/rig/themes"
cp "$root/LICENSE" "$site/rig-$version.dist-info/licenses/LICENSE"
cp -R "$root/rig/themes/licences" "$site/rig-$version.dist-info/licenses/rig/themes/licences"
# The bindings of the optional grammars, if the checkout has them.
dev="$root/.venv/bin/python"
if [ -x "$dev" ]; then
  from=$("$dev" -c 'import sysconfig; print(sysconfig.get_path("purelib"))')
  for found in "$from"/tree_sitter*; do
    [ -e "$found" ] && cp -R "$found" "$site/"
  done
fi
"$res/.venv/bin/python" -m compileall -q --invalidation-mode unchecked-hash "$site" >/dev/null || true

say "the agents Claude and Codex"
# The versions of packaging/agents/package-lock.json: the adapters, and the
# vendors' own programs `claude` and `codex`, which are optional
# dependencies of which npm installs those for this Mac alone
# (doc/DISTRIBUTION.md 3.3).  The adapters run on the app's Electron as
# Node, through its helper, which has no icon in the Dock.
agents="$res/.venv/share/rig/agents"
mkdir -p "$agents/bin"
cp "$root/packaging/agents/package.json" "$root/packaging/agents/package-lock.json" "$root/packaging/agents/run.mjs" "$agents/"
(cd "$agents" && npm ci --no-audit --no-fund --loglevel=error >/dev/null) \
  || { say "npm ci failed in $agents"; exit 1; }
helper="Frameworks/Electron Helper.app/Contents/MacOS/Electron Helper"
[ -x "$app/Contents/$helper" ] || { say "no $helper in the shell"; exit 1; }
for adapter in claude-agent-acp codex-acp; do
  # From bin/ to Contents/ is six steps up: agents, rig, share, .venv, Resources.
  cat >"$agents/bin/$adapter" <<EOF
#!/bin/sh
# $adapter, as Rig.app brings it, run on the app's Electron as Node.
here=\$(cd "\$(dirname "\$0")" && pwd -P)
ELECTRON_RUN_AS_NODE=1 exec "\$here/../../../../../../$helper" "\$here/../run.mjs" \\
  "\$here/../node_modules/@agentclientprotocol/$adapter/dist/index.js" "\$@"
EOF
done
# The vendors' programs, by their paths under node_modules, which name this
# Mac's processor.
native() {
  found=$(cd "$agents" && ls -d $1 2>/dev/null | head -n 1)
  [ -n "$found" ] && [ -x "$agents/$found" ] || { say "npm installed no $1" >&2; exit 1; }
  printf '%s\n' "$found"
}
claude=$(native 'node_modules/@anthropic-ai/claude-agent-sdk-darwin-*/claude')
codex=$(native 'node_modules/@openai/codex-darwin-*/vendor/*/bin/codex')
# The app's copy of `claude` is updated with the app, and does not update
# itself: an update would install another copy outside the app.
cat >"$agents/bin/claude" <<EOF
#!/bin/sh
# claude, as Rig.app brings it.
here=\$(cd "\$(dirname "\$0")" && pwd -P)
DISABLE_AUTOUPDATER=1 exec "\$here/../$claude" "\$@"
EOF
cat >"$agents/bin/codex" <<EOF
#!/bin/sh
# codex, as Rig.app brings it.
here=\$(cd "\$(dirname "\$0")" && pwd -P)
exec "\$here/../$codex" "\$@"
EOF
chmod +x "$agents/bin/"*

say "the name and the icon"
plist="$app/Contents/Info.plist"
pb() { /usr/libexec/PlistBuddy -c "$1" "$plist"; }
pb "Set :CFBundleName Rig"
pb "Set :CFBundleDisplayName Rig"
pb "Set :CFBundleIdentifier dev.rig.editor"
pb "Set :CFBundleShortVersionString $version"
pb "Set :CFBundleVersion $version"
icons=$(mktemp -d)
mkdir "$icons/Rig.iconset"
for size in 16 32 128 256 512; do
  sips -z "$size" "$size" "$root/frontend/assets/icon.png" --out "$icons/Rig.iconset/icon_${size}x${size}.png" >/dev/null
  double=$((size * 2))
  if [ "$double" -le 512 ]; then
    sips -z "$double" "$double" "$root/frontend/assets/icon.png" --out "$icons/Rig.iconset/icon_${size}x${size}@2x.png" >/dev/null
  fi
done
iconutil -c icns "$icons/Rig.iconset" -o "$res/electron.icns"
rm -rf "$icons"

say "an ad-hoc signature"
codesign --force --deep --sign - "$app" 2>/dev/null || codesign --force --deep --sign - "$app"

say "built $app"
