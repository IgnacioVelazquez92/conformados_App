package com.conformados.app.data.remote

import com.conformados.app.core.IdentityStore
import com.google.gson.JsonParser
import okhttp3.OkHttpClient
import retrofit2.HttpException
import retrofit2.Retrofit
import retrofit2.converter.gson.GsonConverterFactory
import java.io.IOException
import java.util.concurrent.TimeUnit

class ApiFactory(private val identity: IdentityStore, private val transport: OkHttpClient = OkHttpClient()) {
    private val services = mutableMapOf<String, AppApi>()
    @Synchronized fun create(base: String): AppApi = services.getOrPut(base) {
        val credentials = identity.credentials(base)
        val http = transport.newBuilder().followRedirects(false).followSslRedirects(false)
            .connectTimeout(15, TimeUnit.SECONDS).readTimeout(75, TimeUnit.SECONDS)
            .addInterceptor { chain ->
                chain.proceed(chain.request().newBuilder()
                    .header("Authorization", "Device ${credentials.installId}:${credentials.secret}").build())
            }.build()
        Retrofit.Builder().baseUrl(base + "api/app/v1/").client(http)
            .addConverterFactory(GsonConverterFactory.create()).build().create(AppApi::class.java)
    }

    suspend fun register(base: String): AppApi {
        val api = create(base)
        val credentials = identity.credentials(base)
        api.registrar(RegistroRequest(credentials.installId, credentials.secret))
        return api
    }
}

data class HojaChoice(val oid: String, val numero: String, val empresa: String = "")
class AppFailure(val userMessage: String, val status: Int = 0, val choices: List<HojaChoice> = emptyList()) : Exception(userMessage)

fun Throwable.asAppFailure(): AppFailure {
    if (this is AppFailure) return this
    if (this is HttpException) {
        val body = runCatching { JsonParser.parseString(response()?.errorBody()?.string() ?: "{}").asJsonObject }.getOrNull()
        val choices = runCatching { body?.getAsJsonArray("hojas")?.map { HojaChoice(it.asJsonObject["oid"].asString, it.asJsonObject["numero"].asString, it.asJsonObject["empresa_nombre"]?.takeIf { n -> !n.isJsonNull }?.asString.orEmpty()) } ?: emptyList() }.getOrDefault(emptyList())
        val message = runCatching { body?.get("detail")?.asString }.getOrNull()
        val fallback = when (code()) {
            401 -> "No se pudo autenticar esta instalacion. Revisa la configuracion."
            404 -> "No se encontro el documento o el backend todavia no tiene la API de la app."
            409 -> "Revisa la hoja o confirma la carga repetida."
            429 -> "Demasiados intentos. Espera un momento antes de reintentar."
            in 500..599 -> "El servidor no esta disponible. Tu foto se conserva para reintentar."
            else -> "Revisa los datos e intenta nuevamente."
        }
        return AppFailure(message ?: fallback, code(), choices)
    }
    return AppFailure(if (this is IOException) "Sin conexion. Revisa internet y volve a intentar." else "No se pudo completar la operacion. Volve a intentar.")
}
