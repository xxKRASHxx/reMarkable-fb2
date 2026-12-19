#!/bin/bash
# Inside a fresh, offline Linux/arm64 container. The host verifies both inputs.
set -eo pipefail
cd /tmp
export HOME=/tmp SOURCE_DATE_EPOCH=1743415840 TZ=UTC
# This pinned installer prompts only for the installation directory confirmation.
sh /sdk.sh -d /tmp/sdk </dev/null
source /tmp/sdk/environment-setup-cortexa53-crypto-remarkable-linux
set -u
export LC_ALL=C
echo "CXX=$CXX CXXFLAGS=$CXXFLAGS LDFLAGS=$LDFLAGS"
$CXX --version
cmake --version
pkg-config --modversion Qt6Core Qt6Network
test "$(pkg-config --modversion Qt6Core)" = 6.8.2
(cd "$SDKTARGETSYSROOT/usr/lib" && sha256sum libQt6{Core,Network}.so.6.8.2 \
    libstdc++.so.6.0.32 libc.so.6) > /out/runtime.sha256

src=source
if [[ ${1:-} == check-stock-elf ]]; then
    # Scarthgap WORKDIR/B layout only, not a claim about the vendor's recipe.
    # Leave CMake's automatic build-tree runpath and the Release flags intact.
    work=/tmp/yocto/build/tmp/work/cortexa53-crypto-remarkable-linux/qtwebapp/1.8.3
    mkdir -p "$work"
    cd "$work"
    src=git
    $LD --version
    $STRIP --version
fi
mkdir "$src"
tar xzf /source.tar.gz -C "$src" --strip-components=1
cmake -S "$src" -B build -G 'Unix Makefiles' \
    -DCMAKE_TOOLCHAIN_FILE="$OECORE_NATIVE_SYSROOT/usr/share/cmake/OEToolchainConfig.cmake" \
    -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=/usr \
    -DCMAKE_INSTALL_RPATH='$ORIGIN' -DCMAKE_EXPORT_COMPILE_COMMANDS=ON \
    -DWITH_TEMPLATEENGINE=OFF
cmake --build build --parallel 4 --target QtWebAppHttpServer
cp build/compile_commands.json /out/
cp build/QtWebApp/httpserver/CMakeFiles/QtWebAppHttpServer.dir/link.txt /out/
cp build/QtWebApp/httpserver/libQtWebAppHttpServer.so.1.8.3 /out/unstripped.so

# Compile a separate, never executed layout probe against the same headers.
$CXX $CXXFLAGS -DNDEBUG -DQT_NO_DEBUG -fPIC -std=gnu++17 $(pkg-config --cflags Qt6Network) \
    -Ibuild/QtWebApp -I"$src/QtWebApp/httpserver" -x c++ -c -o layout.o \
    -fdump-lang-class=classes - <<'CPP'
#include "httplistener.h"
#include "httprequesthandler.h"
CPP
awk '/^Class qtwebapp::(HttpListener|HttpRequest|HttpRequestHandler|HttpResponse|HttpServerConfig)$/ {
    print; getline; print
}' classes > /out/layout.txt
test "$(wc -l < /out/layout.txt)" -eq 10
cat /out/layout.txt

DESTDIR="$PWD/install" cmake --install build/QtWebApp/httpserver --strip
cp install/usr/lib/libQtWebAppHttpServer.so.1.8.3 /out/

if [[ ${1:-} == test-upload ]]; then
    # Pin the same unmodified Release library as the two-build control.
    lib=install/usr/lib/libQtWebAppHttpServer.so.1.8.3
    echo "2efb97ee72e32b1559e267dbac9c35107993c279c1ba10185791465f59283b3c  $lib" | sha256sum -c -
    $CXX $CXXFLAGS -DNDEBUG -DQT_NO_DEBUG -fPIC -std=gnu++17 -Wall -Wextra \
        -Ibuild/QtWebApp -Isource/QtWebApp/httpserver /test/upload.cpp \
        -Linstall/usr/lib -Lbuild/QtWebApp -lQtWebAppHttpServer -lQtWebAppGlobal \
        -Wl,-rpath-link,/tmp/build/QtWebApp $(pkg-config --cflags --libs Qt6Network) -o /tmp/upload
    export TARGET_LIB="$SDKTARGETSYSROOT/usr/lib" LC_ALL=C.UTF-8
    /usr/local/bin/python3 -I -B /test/exercise.py
    if [[ ${2:-} == browser ]]; then
        exec /usr/local/bin/python3 -I -B /test/exercise.py --browser
    fi
fi
