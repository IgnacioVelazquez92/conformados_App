package com.conformados.app.data.remote

import com.google.gson.annotations.SerializedName
import okhttp3.MultipartBody
import okhttp3.RequestBody
import retrofit2.http.*

data class EmpresaDto(val slug: String, val name: String)
data class HojaDto(val oid: String, val numero: String, val estado: String)
data class RemitoDto(
    val id: Long, val uid: String, val numero: String, val empresa: String,
    val cliente: String, val direccion: String, val subcliente: String = "",
    val observacion: String = "", val estado: String,
    @SerializedName("tiene_evidencia") val tieneEvidencia: Boolean, val hoja: HojaDto,
)
data class EnvioDto(
    val id: Long, @SerializedName("client_upload_id") val clientUploadId: String,
    val tipo: String, val estado: String, val comentario: String, val motivo: String,
    val fecha: String, val remito: RemitoDto,
)
data class PageDto<T>(val results: List<T>, val next: String? = null)
data class RegistroRequest(@SerializedName("install_id") val installId: String, val secreto: String)
data class RegistroResponse(@SerializedName("install_id") val installId: String)
data class ResolverRequest(val empresa: String, val codigo: String, @SerializedName("hoja_oid") val hojaOid: String? = null)
data class ResolverResponse(val remito: RemitoDto, val origen: String)
data class HojaResponse(val hoja: HojaDto, val remitos: List<RemitoDto>)

interface AppApi {
    @POST("dispositivos/") suspend fun registrar(@Body data: RegistroRequest): RegistroResponse
    @GET("empresas/") suspend fun empresas(): PageDto<EmpresaDto>
    @POST("remitos/resolver/") suspend fun resolver(@Body data: ResolverRequest): ResolverResponse
    @POST("hojas/resolver/") suspend fun hoja(@Body data: ResolverRequest): HojaResponse
    @Multipart @POST("evidencias/")
    suspend fun evidencia(@PartMap data: Map<String, @JvmSuppressWildcards RequestBody>, @Part archivo: MultipartBody.Part): EnvioDto
    @Multipart @POST("no-entregado/")
    suspend fun intento(@PartMap data: Map<String, @JvmSuppressWildcards RequestBody>): EnvioDto
    @GET("envios/") suspend fun envios(@Query("page") page: Int): PageDto<EnvioDto>
}
