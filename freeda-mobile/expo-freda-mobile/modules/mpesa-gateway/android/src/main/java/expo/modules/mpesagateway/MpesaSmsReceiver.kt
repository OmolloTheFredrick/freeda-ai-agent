package expo.modules.mpesagateway

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.provider.Telephony
import android.util.Log
import java.net.HttpURLConnection
import java.net.InetAddress
import java.net.URL
import javax.crypto.Mac
import javax.crypto.spec.SecretKeySpec
import org.json.JSONObject

class MpesaSmsReceiver : BroadcastReceiver() {
  override fun onReceive(context: Context, intent: Intent) {
    if (intent.action != Telephony.Sms.Intents.SMS_RECEIVED_ACTION) return
    val preferences = context.getSharedPreferences("freeda_mpesa_gateway", Context.MODE_PRIVATE)
    if (!preferences.getBoolean("enabled", false)) return

    val endpoint = preferences.getString("endpoint", "").orEmpty().trimEnd('/')
    val token = preferences.getString("token", "").orEmpty()
    if (token.length < 24 || endpoint.isBlank()) return

    for (message in Telephony.Sms.Intents.getMessagesFromIntent(intent)) {
      val body = message.messageBody.orEmpty()
      val sender = message.originatingAddress.orEmpty()
      if (!sender.contains(Regex("MPESA|SAFARICOM", RegexOption.IGNORE_CASE))) continue
      if (!body.contains(Regex("\\bM-?PESA\\b", RegexOption.IGNORE_CASE))) continue

      val pending = goAsync()
      Thread {
        try {
          val target = URL("$endpoint/api/mpesa/sms")
          val host = InetAddress.getByName(target.host)
          if (!(host.isSiteLocalAddress || host.isLoopbackAddress || host.isLinkLocalAddress)) {
            Log.w(TAG, "Refusing to send matching SMS outside the local network")
            return@Thread
          }

          val payload = JSONObject()
            .put("sender", sender)
            .put("body", body)
            .put("received_at_ms", message.timestampMillis)
            .toString()
            .toByteArray(Charsets.UTF_8)
          val timestamp = (System.currentTimeMillis() / 1000).toString()
          val mac = Mac.getInstance("HmacSHA256")
          mac.init(SecretKeySpec(token.toByteArray(Charsets.UTF_8), "HmacSHA256"))
          val signedPayload = timestamp.toByteArray(Charsets.US_ASCII) + byteArrayOf('.'.code.toByte()) + payload
          val signature = mac.doFinal(signedPayload).joinToString("") {
            "%02x".format(it.toInt() and 0xff)
          }

          val connection = target.openConnection() as HttpURLConnection
          connection.requestMethod = "POST"
          connection.connectTimeout = 5000
          connection.readTimeout = 5000
          connection.doOutput = true
          connection.setRequestProperty("Content-Type", "application/json")
          connection.setRequestProperty("X-Freeda-Timestamp", timestamp)
          connection.setRequestProperty("X-Freeda-Signature", signature)
          connection.outputStream.use { it.write(payload) }
          val responseCode = connection.responseCode
          if (responseCode !in 200..299) Log.w(TAG, "Freeda returned HTTP $responseCode")
          connection.disconnect()
        } catch (error: Exception) {
          Log.w(TAG, "Could not forward matching M-PESA SMS", error)
        } finally {
          pending.finish()
        }
      }.start()
    }
  }

  companion object {
    private const val TAG = "FreedaMpesa"
  }
}
