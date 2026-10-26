from androidtv import AndroidTV

# Assume you have already created the AndroidTV instance and connected successfully
# adb = AndroidTV(host, adbkey)

# Construct the video link (replace with your actual video ID)
video_id = "dQw4w9WgXcQ"
url = f"https://www.youtube.com/watch?v={video_id}"
package = "com.google.android.youtube.tv"

# Manually execute the intent command via the underlying adb_shell
cmd = f"am start -a android.intent.action.VIEW -d '{url}' {package}"
adb.adb_shell(cmd)
