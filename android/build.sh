#!/bin/sh
# Build the Android test app from play.html and the songs in data/, with Ubuntu's own packages:
#   apt-get install aapt apksigner zipalign dalvik-exchange libandroid-23-java android-framework-res
# The key is made on the first run and never committed. A later version installs over an
# earlier one only when it is signed with the same key.
set -eu
cd "$(dirname "$0")/.."
KEY=${KEY:-android/build/test.keystore}
APK=android/build/bms-play-test.apk
API=/usr/lib/android-sdk/platforms/android-23/android.jar
RES=/usr/share/android-framework-res/framework-res.apk
mkdir -p android/build
WORK=$(mktemp -d)
mkdir -p "$WORK/classes" "$WORK/dex" "$WORK/assets/js" "$WORK/assets/css" "$WORK/assets/fonts" \
  "$WORK/assets/data/charts" "$WORK/assets/data/audio"
cp play.html "$WORK/assets/"
cp js/common.js js/notes.js js/play.js "$WORK/assets/js/"
cp css/play.css "$WORK/assets/css/"
cp fonts/google-sans-latin-wght-normal.woff2 fonts/OFL.txt "$WORK/assets/fonts/"
cp data/library.json "$WORK/assets/data/"
cp data/charts/*.json "$WORK/assets/data/charts/"
cp data/audio/*.mp3 "$WORK/assets/data/audio/"

javac -nowarn -source 8 -target 8 -bootclasspath "$API" -d "$WORK/classes" android/src/org/bmsarchiver/play/*.java
dalvik-exchange --dex --min-sdk-version=26 --output="$WORK/dex/classes.dex" "$WORK/classes"
aapt package -f -M android/AndroidManifest.xml -S android/res -A "$WORK/assets" -I "$RES" \
  --min-sdk-version 26 --target-sdk-version 34 --version-code "${VERSION:-1}" --version-name "0.${VERSION:-1}" \
  -0 mp3 -0 arsc -F "$WORK/unsigned.apk" "$WORK/dex"
zipalign -f 4 "$WORK/unsigned.apk" "$WORK/aligned.apk"
[ -f "$KEY" ] || keytool -genkeypair -keystore "$KEY" -storepass testtest -alias test -keyalg RSA \
  -keysize 2048 -validity 10000 -dname "CN=BMS play test"
apksigner sign --ks "$KEY" --ks-pass pass:testtest --out "$APK" "$WORK/aligned.apk"
apksigner verify --verbose --print-certs "$APK"
