#!/bin/sh
# Builds android/ElFareKamera.apk without Gradle: aapt2, javac, d8, zipalign, apksigner.
# Tools: android/.araclar (JDK from Debian packages, SDK platform 35 and build-tools 35.0.0).
set -eu
cd "$(dirname "$(readlink -f "$0")")"
TOOLS="${ELFARE_ANDROID_TOOLS:-$PWD/.araclar}"
SDK="${ELFARE_ANDROID_SDK:-$TOOLS/sdk}"
BUILD_TOOLS="$SDK/build-tools/35.0.0"
PLATFORM="$SDK/platforms/android-35/android.jar"
JAVA_HOME="${JAVA_HOME:-$TOOLS/jdk/usr/lib/jvm/java-21-openjdk-amd64}"
PATH="$JAVA_HOME/bin:$PATH"
export JAVA_HOME PATH
for need in "$BUILD_TOOLS/aapt2" "$BUILD_TOOLS/d8" "$PLATFORM" "$JAVA_HOME/bin/javac"; do
    if [ ! -e "$need" ]; then
        echo "Eksik: $need" >&2
        exit 1
    fi
done

rm -rf build
mkdir -p build/classes build/dex
"$BUILD_TOOLS/aapt2" compile --dir res -o build/res.zip
"$BUILD_TOOLS/aapt2" link -o build/base.apk -I "$PLATFORM" --manifest AndroidManifest.xml \
    --min-sdk-version 24 --target-sdk-version 35 build/res.zip
find src -name '*.java' > build/sources.txt
javac -source 8 -target 8 -bootclasspath "$PLATFORM:$BUILD_TOOLS/core-lambda-stubs.jar" -encoding UTF-8 -Xlint:-options \
    -d build/classes @build/sources.txt
find build/classes -name '*.class' > build/classes.txt
"$BUILD_TOOLS/d8" --release --min-api 24 --lib "$PLATFORM" --output build/dex @build/classes.txt
/usr/bin/python3 - <<'EOF'
import zipfile
with zipfile.ZipFile("build/base.apk", "a", zipfile.ZIP_DEFLATED) as apk:
    apk.write("build/dex/classes.dex", "classes.dex")
EOF
"$BUILD_TOOLS/zipalign" -p -f 4 build/base.apk build/aligned.apk
# A local signing key for this sideloaded app; keep it so updates install over the old app.
if [ ! -f elfare-kamera.keystore ]; then
    keytool -genkeypair -keystore elfare-kamera.keystore -storepass elfare-kamera \
        -keypass elfare-kamera -alias elfare -keyalg RSA -keysize 2048 -validity 10000 \
        -dname "CN=ElFare Kamera" >/dev/null 2>&1
fi
"$BUILD_TOOLS/apksigner" sign --ks elfare-kamera.keystore --ks-pass pass:elfare-kamera \
    --ks-key-alias elfare --out ElFareKamera.apk build/aligned.apk
"$BUILD_TOOLS/apksigner" verify ElFareKamera.apk
echo "$PWD/ElFareKamera.apk"
