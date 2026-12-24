#!/bin/bash
# Membuat dist/LimitDial-Setup.exe dari Linux. Butuh: nsis, gcc-mingw-w64-x86-64, python3.12, pip, unzip.
# Pakai: build/build.sh <folder kerja sementara>
set -euo pipefail
cd "$(dirname "$0")"; SRC=$(cd .. && pwd); WORK=${1:?folder kerja}; PY=3.12.10; QT=6.8.3; VERSION=0.8.3
mkdir -p "$WORK/whl" "$SRC/dist"; ST=$WORK/stage; rm -rf "$ST"; mkdir -p "$ST/app" "$ST/lib"
[ -f "$WORK/python.nupkg" ] || curl -sfL -o "$WORK/python.nupkg" https://api.nuget.org/v3-flatcontainer/python/$PY/python.$PY.nupkg
[ -f "$WORK/PresentMon.exe" ] || curl -sfL -o "$WORK/PresentMon.exe" https://github.com/GameTechDev/PresentMon/releases/download/v2.3.1/PresentMon-2.3.1-x64.exe
echo "364e5d98d4d134bd54dd25c22ed2ca2f4883f8bc3ed6502bee0c151e3436d30c  $WORK/PresentMon.exe" | sha256sum -c --quiet; cp "$WORK/PresentMon.exe" LICENSE-PresentMon.txt "$ST/"
ls "$WORK"/whl/PySide6_Essentials-$QT* >/dev/null 2>&1 || pip download -q --no-deps --only-binary=:all: --platform win_amd64 --python-version 3.12 -d "$WORK/whl" PySide6-Essentials==$QT shiboken6==$QT psutil
rm -rf "$WORK/py"; mkdir "$WORK/py"; unzip -q "$WORK/python.nupkg" 'tools/*' -d "$WORK/py"; T=$WORK/py/tools
cp "$T"/python312.dll "$T"/python3.dll "$T"/vcruntime140*.dll "$ST/"; cp "$T/LICENSE.txt" "$ST/LICENSE-Python.txt" 2>/dev/null || true
cp -r "$T/DLLs" "$ST/DLLs"; cp -r "$T/Lib" "$ST/pylib"
(cd "$ST/pylib"; rm -rf test idlelib tkinter turtledemo ensurepip lib2to3 site-packages venv pydoc_data unittest)
(cd "$ST/DLLs"; rm -f _test*.pyd tcl86t.dll tk86t.dll _tkinter.pyd *.ico *.pdb)
for w in "$WORK"/whl/*.whl; do unzip -qo "$w" -d "$ST/lib"; done
cd "$ST/lib/PySide6"
# hanya Core, Gui, Widgets, Svg; sisanya tidak dipakai
find . -maxdepth 1 -name 'Qt6*.dll' ! -name 'Qt6Core.dll' ! -name 'Qt6Gui.dll' ! -name 'Qt6Widgets.dll' ! -name 'Qt6Svg.dll' -delete
find . -maxdepth 1 -name 'Qt*.pyd' ! -name 'QtCore.pyd' ! -name 'QtGui.pyd' ! -name 'QtWidgets.pyd' ! -name 'QtSvg.pyd' -delete
find . -maxdepth 1 \( -name '*.exe' -o -name '*.pyi' -o -name 'opengl32sw.dll' -o -name 'pyside6qml*' -o -name '*.lib' \) -delete
rm -rf qml translations include typesystems glue scripts metatypes lib resources doc QtAsyncio support/generate_pyi.py
(cd plugins; ls | grep -vE '^(platforms|styles|iconengines|imageformats)$' | xargs rm -rf; find platforms -name '*.dll' ! -name qwindows.dll -delete; find imageformats -name '*.dll' ! -name qico.dll ! -name qsvg.dll -delete)
cd "$SRC"; cp widget.py settings.py history.py layer.py overlay.py fps.py i18n.py "$ST/app/"; cp -r ikon "$ST/app/ikon"
printf 'pylib\nDLLs\nlib\napp\n' > "$ST/python312._pth"
/usr/bin/python3.12 -m compileall -q --invalidation-mode unchecked-hash "$ST/pylib" "$ST/lib" "$ST/app"
cd build; x86_64-w64-mingw32-windres launcher.rc -O coff -o "$WORK/launcher.o"
x86_64-w64-mingw32-gcc -O2 -s -municode -mwindows -static -o "$ST/LimitDial.exe" launcher.c "$WORK/launcher.o"
makensis -V2 -DVERSION=$VERSION -DSTAGE="$ST" -DOUT="$SRC/dist/LimitDial-Setup.exe" -DSIZEKB=$(du -sk "$ST" | cut -f1) installer.nsi
ls -la "$SRC/dist"; du -sh "$ST"
