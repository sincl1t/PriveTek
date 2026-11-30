#!/usr/bin/env bash
# Non-production Android launch check. No credentials, real search or provider calls.
set -euo pipefail
export PATH="$ANDROID_HOME/cmdline-tools/latest/bin:$ANDROID_HOME/platform-tools:$ANDROID_HOME/emulator:$PATH"
out="$PWD/android/evidence"
mkdir -p "$out"
export ANDROID_AVD_HOME="$RUNNER_TEMP/privetek-avd"
mkdir -p "$ANDROID_AVD_HOME"
sdkmanager 'system-images;android-36;google_apis_playstore;x86_64'
echo no | avdmanager create avd --force --name privetek-pilot --package 'system-images;android-36;google_apis_playstore;x86_64' --device pixel_5 --path "$ANDROID_AVD_HOME/privetek-pilot.avd"
printf 'path=%s\n' "$ANDROID_AVD_HOME/privetek-pilot.avd" > "$ANDROID_AVD_HOME/privetek-pilot.ini"
"$ANDROID_HOME/emulator/emulator" -avd privetek-pilot -no-window -no-audio -no-boot-anim -no-snapshot -gpu swiftshader -memory 2048 -cores 2 > "$out/emulator.log" 2>&1 &
trap 'adb emu kill || true' EXIT
timeout 180 adb wait-for-device
for n in $(seq 1 90); do
  if [ "$(adb shell getprop sys.boot_completed | tr -d '\r')" = 1 ]; then break; fi
  sleep 2
done
test "$(adb shell getprop sys.boot_completed | tr -d '\r')" = 1
adb shell input keyevent KEYCODE_WAKEUP
adb shell wm dismiss-keyguard
adb shell settings put system screen_off_timeout 600000
adb shell settings put global window_animation_scale 0
adb shell settings put global transition_animation_scale 0
adb shell settings put global animator_duration_scale 0
adb shell input keyevent 82
adb shell pm list packages com.android.chrome | grep -q com.android.chrome
adb shell am set-debug-app --persistent com.android.chrome
# Only dismiss browser onboarding on the ephemeral emulator, without sign-in/sync.
adb shell 'echo "chrome --disable-fre --no-default-browser-check --no-first-run" > /data/local/tmp/chrome-command-line'
adb install -r android/app/build/outputs/apk/pilot/debug/app-pilot-debug.apk
adb shell am start -W -n ru.privetek.app.pilot/com.google.androidbrowserhelper.trusted.LauncherActivity > "$out/launch.txt"
sleep 12
adb exec-out screencap -p > "$out/android-launch.png"
adb logcat -d -b crash > "$out/crash-log.txt"
adb shell dumpsys activity activities > "$out/activities.txt"
for n in $(seq 1 6); do
  adb shell uiautomator dump /sdcard/privetek-launch.xml || true
  if adb shell test -s /sdcard/privetek-launch.xml; then
    adb pull /sdcard/privetek-launch.xml "$out/launch-ui.xml"
    if grep -Eq 'Ваш цифровой|С возвращением|Email' "$out/launch-ui.xml"; then break; fi
  fi
  sleep 5
done
adb exec-out screencap -p > "$out/android-launch.png"
adb logcat -d -b crash > "$out/crash-log.txt"
adb pull /sdcard/privetek-launch.xml "$out/launch-ui.xml"
if grep -q 'FATAL EXCEPTION' "$out/crash-log.txt"; then exit 1; fi
# Verify visible page rather than declaring success merely because am start returned.
grep -Eq 'Ваш цифровой|С возвращением|Email' "$out/launch-ui.xml"
adb shell am start -W -a android.intent.action.VIEW -d https://test-lk.privetek.ru/demo com.android.chrome > "$out/demo-launch.txt"
sleep 5
adb shell uiautomator dump /sdcard/privetek-demo.xml
adb pull /sdcard/privetek-demo.xml "$out/demo-ui.xml"
# Dismiss the observed optional Chrome notifications promotion without granting permission.
coords=$(python3 - "$out/demo-ui.xml" <<'PROMPT'
import sys,re,xml.etree.ElementTree as E
for node in E.parse(sys.argv[1]).iter('node'):
    if node.get('text') == 'No thanks':
        a,b,c,d=map(int,re.findall(r'\d+',node.get('bounds','')))
        print((a+c)//2,(b+d)//2)
        break
PROMPT
)
if [ -n "$coords" ]; then
  adb shell input tap $coords
  sleep 2
fi
adb shell uiautomator dump /sdcard/privetek-demo.xml
adb pull /sdcard/privetek-demo.xml "$out/demo-ui.xml"
grep -Eq 'Пример краткой сводки|Демонстрация|вымышлен' "$out/demo-ui.xml"
if grep -q 'Chrome notifications make things easier' "$out/demo-ui.xml"; then exit 1; fi
adb exec-out screencap -p > "$out/android-demo.png"
