package com.conformados.app.feature

import android.net.Uri
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.conformados.app.data.local.LocalEnvio
import com.conformados.app.data.remote.*
import com.conformados.app.data.repository.AppRepository
import com.conformados.app.worker.UploadWorker
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.*
import java.io.File

enum class Screen { SETUP, HOME, DETAIL, HISTORY, QR }
data class AppState(
    val screen: Screen = Screen.SETUP, val busy: Boolean = false, val message: String = "",
    val server: String = "",
    val remito: RemitoDto? = null, val hoja: HojaResponse? = null,
    val preview: String? = null, val choices: List<HojaChoice> = emptyList(),
    val codigo: String = "", val scanHoja: Boolean = false, val success: Boolean = false,
    val refreshError: String = "",
)

class AppViewModel(val repository: AppRepository) : ViewModel() {
    private val mutable = MutableStateFlow(AppState(server = repository.identity.server))
    val state = mutable.asStateFlow()
    private val queue = MutableStateFlow<List<LocalEnvio>>(emptyList())
    val envios = queue.asStateFlow()
    private var observer: Job? = null

    init {
        if (repository.identity.server.isNotEmpty()) {
            mutable.update { it.copy(screen = Screen.HOME) }
            observeQueue()
            connect(repository.identity.server)
        }
        UploadWorker.schedule(repository.context)
        viewModelScope.launch {
            while (isActive) {
                delay(30_000)
                if (foreground && repository.identity.server.isNotEmpty() && !state.value.busy) refresh()
            }
        }
    }
    var foreground = false

    private fun observeQueue() {
        observer?.cancel()
        observer = viewModelScope.launch { repository.dao.observe(repository.identity.server).collect { queue.value = it } }
    }

    private fun operation(block: suspend () -> Unit) {
        if (state.value.busy) return
        viewModelScope.launch {
            mutable.update { it.copy(busy = true, message = "", success = false) }
            try { block() }
            catch (cancelled: CancellationException) { throw cancelled }
            catch (error: Exception) {
                val failure = error.asAppFailure()
                mutable.update { it.copy(message = failure.userMessage, choices = failure.choices) }
            } finally { mutable.update { it.copy(busy = false) } }
        }
    }

    fun connect(server: String) = operation {
        repository.connect(server)
        mutable.update { it.copy(server = repository.identity.server, screen = Screen.HOME, hoja = null, remito = null) }
        observeQueue()
        refresh()
    }

    fun navigate(screen: Screen) {
        if (!state.value.busy) mutable.update { it.copy(screen = screen, message = "", choices = emptyList(), success = false) }
    }

    fun clearMessage() { mutable.update { it.copy(message = "", success = false) } }
    fun dismissChoices() { mutable.update { it.copy(choices = emptyList()) } }
    fun scan(hoja: Boolean) { mutable.update { it.copy(screen = Screen.QR, scanHoja = hoja, message = "") } }

    fun resolve(raw: String, hoja: Boolean = false, hojaOid: String? = null) {
        mutable.update { it.copy(codigo = raw, scanHoja = hoja, screen = Screen.HOME, choices = emptyList()) }
        operation {
            val input = normalizeCode(raw, hoja)
            val result = repository.resolver(input, hoja, hojaOid)
            if (result is HojaResponse) mutable.update { it.copy(hoja = result) }
            if (result is ResolverResponse) open(result.remito)
        }
    }

    fun open(remito: RemitoDto) {
        state.value.preview?.let { File(it).delete() }
        mutable.update { it.copy(remito = remito, preview = null, screen = Screen.DETAIL, message = "", success = false) }
    }

    fun image(uri: Uri) = operation {
        val file = repository.prepareImage(uri)
        state.value.preview?.let { File(it).delete() }
        mutable.update { it.copy(preview = file.absolutePath) }
    }

    fun scannerUnavailable() { mutable.update { it.copy(message = "Este telefono no puede abrir el escaner de documentos. Actualiza Google Play Services o contacta a soporte.", success = false) } }
    fun permissionDenied() { mutable.update { it.copy(screen = Screen.HOME, message = "Sin permiso de camara. Podes ingresar el numero manualmente o habilitarla en Ajustes.") } }

    fun submit(comment: String, duplicate: Boolean, motivo: String = "") = operation {
        val remito = state.value.remito ?: return@operation
        val file = state.value.preview?.let(::File)
        if (motivo.isEmpty() && file == null) throw AppFailure("Primero captura y revisa una foto.")
        repository.enqueue(remito, if (motivo.isEmpty()) file else null, comment, duplicate, motivo)
        if (motivo.isNotEmpty()) file?.delete()
        mutable.update { it.copy(screen = Screen.HOME, remito = null, preview = null, hoja = null, success = true, message = "Envio guardado en el telefono. Se subira cuando haya conexion; todavia no esta validado.") }
    }

    fun retry(row: LocalEnvio, confirmDuplicate: Boolean = false) = operation { repository.retry(row.uploadId, confirmDuplicate) }
    fun reopen(row: LocalEnvio) { resolve(repository.gson.fromJson(row.remitoJson, RemitoDto::class.java).uid) }

    suspend fun refresh() {
        try {
            repository.refresh()
            mutable.update { it.copy(refreshError = "") }
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (error: Exception) { mutable.update { it.copy(refreshError = error.asAppFailure().userMessage) } }
    }
    fun refreshNow() { viewModelScope.launch { refresh() } }
}

/** El QR del remito es un UUID; un link de hoja solo se interpreta como datos, nunca se abre. */
fun normalizeCode(raw: String, hoja: Boolean): String {
    val clean = raw.trim()
    if (!clean.startsWith("http://") && !clean.startsWith("https://")) return clean
    if (!hoja) throw AppFailure("Ese QR es un link de hoja. Usa la opcion Abrir hoja de ruta.")
    val uri = Uri.parse(clean)
    val parts = uri.pathSegments
    if (parts.size != 3 || parts[0] != "conformados" || !(parts[1].endsWith("-logistica") || parts[1].endsWith("-cliente"))) {
        throw AppFailure("Ese link no corresponde a una hoja de conformados.")
    }
    return parts[2]
}
