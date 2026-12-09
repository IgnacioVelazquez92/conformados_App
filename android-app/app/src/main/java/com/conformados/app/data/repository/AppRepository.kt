package com.conformados.app.data.repository

import android.content.Context
import android.net.Uri
import com.conformados.app.core.IdentityStore
import com.conformados.app.data.local.EnvioDao
import com.conformados.app.data.local.LocalEnvio
import com.conformados.app.data.remote.*
import com.conformados.app.notification.LocalNotices
import com.conformados.app.worker.UploadWorker
import com.conformados.app.feature.captura.ImageProcessor
import com.google.gson.Gson
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.MultipartBody
import okhttp3.RequestBody.Companion.asRequestBody
import okhttp3.RequestBody.Companion.toRequestBody
import java.io.File
import java.util.UUID

class AppRepository(val context: Context, val identity: IdentityStore, val dao: EnvioDao, private val factory: ApiFactory = ApiFactory(identity)) {
    private val syncLock = Mutex()
    val gson = Gson()

    suspend fun connect(server: String): List<EmpresaDto> = withContext(Dispatchers.IO) {
        val normalized = IdentityStore.normalizeServer(server)
        val companies = factory.register(normalized).empresas().results
        identity.server = normalized
        companies
    }

    suspend fun resolver(codigo: String, hoja: Boolean, hojaOid: String? = null): Any = withContext(Dispatchers.IO) {
        val api = factory.create(identity.server)
        val request = ResolverRequest(identity.empresa, codigo, hojaOid)
        if (hoja) api.hoja(request) else api.resolver(request)
    }

    suspend fun prepareImage(uri: Uri, enhance: Boolean = false): File = ImageProcessor(context).prepare(uri, enhance)

    suspend fun enqueue(remito: RemitoDto, file: File?, comentario: String, duplicate: Boolean, motivo: String = ""): String = withContext(Dispatchers.IO) {
        val id = UUID.randomUUID().toString()
        val target = file?.let {
            val dir = File(context.filesDir, "pendientes").apply { mkdirs() }
            it.copyTo(File(dir, "$id.jpg"))
        }
        try {
            dao.save(LocalEnvio(id, identity.server, remito.empresa, remito.id, gson.toJson(remito),
                if (motivo.isEmpty()) "evidencia" else "no_entregado", target?.absolutePath, comentario, motivo, duplicate))
        } catch (error: Exception) {
            target?.delete()
            throw error
        }
        file?.delete()
        UploadWorker.schedule(context)
        id
    }

    suspend fun upload(item: LocalEnvio): Boolean = syncLock.withLock { withContext(Dispatchers.IO) {
        val row = dao.get(item.uploadId) ?: return@withContext false
        if (row.estado !in listOf("en_cola", "enviando")) return@withContext false
        try {
        dao.save(row.copy(estado = "enviando", error = ""))
        val api = factory.create(row.server)
        val parts = mutableMapOf(
            "empresa" to row.empresa, "remito_id" to row.remitoId.toString(), "client_upload_id" to row.uploadId,
            "canal" to "logistica", "comentario" to row.comentario,
            "permitir_duplicada" to row.permitirDuplicada.toString(), "confirmar_legibilidad" to "true",
        )
        if (row.motivo.isNotEmpty()) parts["motivo"] = row.motivo
        val body = parts.mapValues { it.value.toRequestBody("text/plain".toMediaType()) }
        val result = if (row.tipo == "no_entregado") api.intento(body) else {
            val file = File(row.archivo ?: error("Falta la foto del envio."))
            api.evidencia(body, MultipartBody.Part.createFormData("archivo", "conformado.jpg", file.asRequestBody("image/jpeg".toMediaType())))
        }
        if (result.clientUploadId != row.uploadId || result.remito.id != row.remitoId || result.remito.empresa != row.empresa || result.tipo != row.tipo) {
            throw AppFailure("El servidor no confirmo este envio. La foto se conserva.", 502)
        }
        dao.save(row.copy(estado = result.estado, comentario = result.comentario, serverId = result.id, error = "", archivo = null, lastNotice = noticeKey(result)))
        row.archivo?.let { File(it).delete() }
        false
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (error: Exception) {
            val failure = error.asAppFailure()
            val temporary = failure.status == 0 || failure.status == 429 || failure.status >= 500
            dao.save(row.copy(estado = if (temporary) "en_cola" else "error", error = failure.userMessage))
            temporary
        }
    } }

    suspend fun refresh() = syncLock.withLock { withContext(Dispatchers.IO) {
        val server = identity.server
        if (server.isEmpty()) return@withContext
        val api = factory.create(server)
        var page = 1
        do {
            val result = api.envios(page++)
            for (remote in result.results) {
                val previous = dao.get(remote.clientUploadId)
                val key = noticeKey(remote)
                if (previous != null && previous.lastNotice.isNotEmpty() && previous.lastNotice != key && remote.estado in setOf("validada", "observada", "rechazada")) {
                    LocalNotices(context).show(remote)
                }
                dao.save(LocalEnvio(remote.clientUploadId, server, remote.remito.empresa, remote.remito.id, gson.toJson(remote.remito),
                    remote.tipo, null, remote.comentario, remote.motivo, estado = remote.estado,
                    createdAt = previous?.createdAt ?: remoteDate(remote.fecha), serverId = remote.id, lastNotice = key))
                previous?.archivo?.let { File(it).delete() }
            }
        } while (result.next != null)
    } }

    suspend fun retry(id: String, confirmDuplicate: Boolean = false) = withContext(Dispatchers.IO) {
        dao.get(id)?.let { dao.save(it.copy(estado = "en_cola", error = "", permitirDuplicada = it.permitirDuplicada || confirmDuplicate)) }
        UploadWorker.schedule(context)
    }

    private fun noticeKey(remote: EnvioDto) = "${remote.estado}|${remote.comentario}"
    private fun remoteDate(date: String): Long = runCatching {
        java.text.SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ssXXX", java.util.Locale.US).parse(date.replace(Regex("\\.\\d+"), ""))?.time
    }.getOrNull() ?: System.currentTimeMillis()
}
