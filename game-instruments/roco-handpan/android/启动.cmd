@echo off
cd /d "%~dp0"
call gradlew.bat assembleDebug
if errorlevel 1 exit /b 1
echo.
echo APK: app\build\outputs\apk\debug\app-debug.apk
echo 带版本号的副本在上一级 dist 目录
echo 手机连着数据线时再执行: gradlew.bat installDebug
