package com.conformados.app

import android.content.Context
import android.content.ContextWrapper
import androidx.room.Room
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.conformados.app.core.IdentityStore
import com.conformados.app.data.local.EnvioDatabase
import com.conformados.app.data.local.LocalEnvio
import com.conformados.app.data.remote.*
import com.conformados.app.data.repository.AppRepository
import com.conformados.app.feature.normalizeCode
import kotlinx.coroutines.runBlocking
import okhttp3.OkHttpClient
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.tls.HandshakeCertificates
import okhttp3.tls.HeldCertificate
import org.junit.*
import org.junit.Assert.*
import org.junit.runner.RunWith
import java.io.File
import java.util.UUID

@RunWith(AndroidJUnit4::class)
class RepositoryTest {
    private lateinit var context: Context
    private lateinit var identity: IdentityStore
    private lateinit var server: MockWebServer
    private lateinit var db: EnvioDatabase
    private lateinit var repository: AppRepository
    private val files = mutableListOf<File>()

    @Before fun setup() {
        val app = ApplicationProvider.getApplicationContext<Context>()
        val namespace = "test-${UUID.randomUUID()}"
        context = object : ContextWrapper(app) {
            override fun getSharedPreferences(name: String, mode: Int) = app.getSharedPreferences("$namespace-$name", mode)
        }
        identity = IdentityStore(context)
        val certificate = HeldCertificate.Builder().addSubjectAlternativeName("localhost").build()
        val serverTls = HandshakeCertificates.Builder().heldCertificate(certificate).build()
        val clientTls = HandshakeCertificates.Builder().addTrustedCertificate(certificate.certificate).build()
        server = MockWebServer().apply { useHttps(serverTls.sslSocketFactory(), false); start() }
        identity.server = server.url("/").toString()
        db = Room.inMemoryDatabaseBuilder(context, EnvioDatabase::class.java).build()
        val client = OkHttpClient.Builder().sslSocketFactory(clientTls.sslSocketFactory(), clientTls.trustManager).build()
        repository = AppRepository(context, identity, db.envios(), ApiFactory(identity, client))
    }

    @After fun cleanup() {
        files.forEach { it.delete() }
        db.close()
        server.shutdown()
    }

    private val remito = RemitoDto(7, "11111111-1111-4111-8111-111111111111", "00009-00028315", "pharma", "Cliente", "Calle 123", estado = "pendiente", tieneEvidencia = false, hoja = HojaDto("66d4ff99-0081-4d15-b04d-37b51c26dbae", "ER0010017635", "abierta"))

    private suspend fun row(): LocalEnvio {
        val file = File.createTempFile("test-photo", ".jpg", context.cacheDir).apply { writeBytes(byteArrayOf(1, 2, 3)) }
        files.add(file)
        val result = LocalEnvio(UUID.randomUUID().toString(), identity.server, "pharma", 7, repository.gson.toJson(remito), "evidencia", file.absolutePath, "")
        db.envios().save(result)
        return result
    }

    private fun response(row: LocalEnvio, status: String = "pendiente_revision", comment: String = "") = EnvioDto(9, row.uploadId, "evidencia", status, comment, "", "2026-12-08T12:30:00-03:00", remito)
    private fun json(value: Any, code: Int = 200) = MockResponse().setResponseCode(code).setHeader("Content-Type", "application/json").setBody(repository.gson.toJson(value))

    @Test fun temporaryFailurePreservesPhotoAndRetryUsesSameUuid() = runBlocking {
        val row = row()
        server.enqueue(json(mapOf("detail" to "Servidor ocupado"), 503))
        assertTrue(repository.upload(row))
        assertTrue(File(row.archivo!!).exists())
        assertEquals("en_cola", db.envios().get(row.uploadId)!!.estado)
        val request1 = server.takeRequest()
        assertTrue(request1.body.readUtf8().contains(row.uploadId))
        assertTrue(request1.getHeader("Authorization")!!.startsWith("Device "))
        server.enqueue(json(response(row), 201))
        assertFalse(repository.upload(row))
        assertTrue(server.takeRequest().body.readUtf8().contains(row.uploadId))
        assertFalse(File(row.archivo).exists())
        assertEquals("pendiente_revision", db.envios().get(row.uploadId)!!.estado)
        assertFalse(repository.upload(row))
        assertEquals(2, server.requestCount)
    }

    @Test fun closedSheetIsPermanentErrorAndKeepsPhoto() = runBlocking {
        val row = row()
        server.enqueue(json(mapOf("detail" to "La hoja esta cerrada."), 409))
        assertFalse(repository.upload(row))
        assertEquals("error", db.envios().get(row.uploadId)!!.estado)
        assertTrue(File(row.archivo!!).exists())
        assertFalse(repository.upload(row))
        assertEquals(1, server.requestCount)
    }

    @Test fun wrongAcknowledgementNeverDeletesPhoto() = runBlocking {
        val row = row()
        server.enqueue(json(response(row).copy(clientUploadId = UUID.randomUUID().toString()), 201))
        assertTrue(repository.upload(row))
        assertTrue(File(row.archivo!!).exists())
    }

    @Test fun refreshRecoversAuthoritativeStateAndDoesNotUploadAgain() = runBlocking {
        val row = row()
        server.enqueue(json(mapOf("results" to listOf(response(row, "rechazada", "Foto borrosa")), "next" to null)))
        repository.refresh()
        val saved = db.envios().get(row.uploadId)!!
        assertEquals("rechazada", saved.estado)
        assertEquals("Foto borrosa", saved.comentario)
        assertFalse(File(row.archivo!!).exists())
        assertFalse(repository.upload(row))
        assertEquals(1, server.requestCount)
    }

    @Test fun identityIsPersistentEncryptedAndSeparatePerServer() {
        val first = identity.credentials(identity.server)
        assertEquals(first, IdentityStore(context).credentials(identity.server))
        assertNotEquals(first, identity.credentials("https://otro.ejemplo/"))
        val stored = context.getSharedPreferences("instalacion", Context.MODE_PRIVATE).all.values.joinToString()
        assertFalse(stored.contains(first.secret))
        assertEquals(43, first.secret.length)
    }

    @Test fun serverRejectsInsecureOrCredentialBearingUrls() {
        listOf("http://ejemplo.com/", "https://usuario:clave@ejemplo.com/", "https://ejemplo.com/panel/", "https://ejemplo.com/?key=x").forEach {
            assertThrows(IllegalArgumentException::class.java) { IdentityStore.normalizeServer(it) }
        }
    }

    @Test fun qrRouteAcceptsAnyCompanyChannelAndIsNeverOpened() {
        val uid = "66d4ff99-0081-4d15-b04d-37b51c26dbae"
        assertEquals(uid, normalizeCode("https://ejemplo.com/conformados/pharma-logistica/$uid/", true))
        assertEquals(uid, normalizeCode("https://ejemplo.com/conformados/otra-cliente/$uid/", true))
        assertThrows(AppFailure::class.java) { normalizeCode("https://ejemplo.com/conformados/otra/$uid/", true) }
        assertThrows(AppFailure::class.java) { normalizeCode("https://ejemplo.com/conformados/pharma-logistica/$uid/", false) }
    }
}
