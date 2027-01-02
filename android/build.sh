#!/bin/sh
# Builds the app with the Android SDK tools alone: no Gradle, no dependencies. Output: android/out/conti-unsigned.apk
# To sign it: KEYSTORE=file KEYSTORE_PASSWORD=... sh android/build.sh  ->  android/out/conti.apk
set -eu
cd "$(dirname "$0")"
TOOLS=$(ls -d "$ANDROID_HOME"/build-tools/3[4-9]* | sort -V | tail -1)
JAR=$(ls "$ANDROID_HOME"/platforms/android-3[4-9]/android.jar | sort -V | tail -1)

make() {  # manifest, resources (may be empty), sources, output
    rm -rf out/tmp && mkdir -p out/tmp/gen out/tmp/classes
    if [ -n "$2" ]; then "$TOOLS/aapt2" compile --dir "$2" -o out/tmp/res.zip; RES=out/tmp/res.zip; else RES=; fi
    "$TOOLS/aapt2" link -I "$JAR" --manifest "$1" --java out/tmp/gen --auto-add-overlay -o out/tmp/app.apk $RES
    javac -Xlint:-options -source 11 -target 11 -classpath "$JAR" -d out/tmp/classes $(find "$3" out/tmp/gen -name '*.java')
    "$TOOLS/d8" --release --min-api 29 --lib "$JAR" --output out/tmp $(find out/tmp/classes -name '*.class')
    (cd out/tmp && zip -q app.apk classes.dex)
    "$TOOLS/zipalign" -f 4 out/tmp/app.apk "$4"
    rm -rf out/tmp
}

mkdir -p out
make AndroidManifest.xml res src out/conti-unsigned.apk
if [ "${1:-}" = test ]; then
    # a later version, to try the update
    sed 's/versionCode="[0-9]*"/versionCode="99999"/; s/versionName="[0-9.]*"/versionName="9.9.9"/' AndroidManifest.xml > out/newer.xml
    make out/newer.xml res src out/newer-unsigned.apk
    make test/faketailscale/AndroidManifest.xml "" test/faketailscale out/faketailscale-unsigned.apk
fi
if [ -n "${KEYSTORE:-}" ]; then
    "$TOOLS/apksigner" sign --ks "$KEYSTORE" --ks-pass env:KEYSTORE_PASSWORD --out out/conti.apk out/conti-unsigned.apk
fi
ls -l out
