package expo.modules.mpesagateway

import android.content.Context
import expo.modules.kotlin.modules.Module
import expo.modules.kotlin.modules.ModuleDefinition

class MpesaGatewayModule : Module() {
  private val preferences
    get() = appContext.reactContext
      ?.getSharedPreferences("freeda_mpesa_gateway", Context.MODE_PRIVATE)
      ?: throw IllegalStateException("Freeda app context is unavailable")

  override fun definition() = ModuleDefinition {
    Name("MpesaGateway")

    AsyncFunction("getConfig") {
      mapOf(
        "endpoint" to preferences.getString("endpoint", "").orEmpty(),
        "token" to preferences.getString("token", "").orEmpty(),
        "enabled" to preferences.getBoolean("enabled", false)
      )
    }

    AsyncFunction("setConfig") { endpoint: String, token: String, enabled: Boolean ->
      preferences.edit()
        .putString("endpoint", endpoint.trim().trimEnd('/'))
        .putString("token", token)
        .putBoolean("enabled", enabled)
        .apply()
      mapOf("saved" to true)
    }
  }
}
