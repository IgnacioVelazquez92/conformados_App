package com.conformados.app.core

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import java.security.KeyStore
import java.security.MessageDigest
import java.security.SecureRandom
import java.util.UUID
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull
import com.conformados.app.BuildConfig

/** Secreto por servidor, cifrado en reposo con una clave no exportable de Android Keystore. */
class IdentityStore(context: Context) {
    private val prefs = context.getSharedPreferences("instalacion", Context.MODE_PRIVATE)
    var server: String
        get() = prefs.getString("server", "") ?: ""
        set(value) { check(prefs.edit().putString("server", normalizeServer(value)).commit()) }
    var empresa: String
        get() = prefs.getString("empresa:$server", "") ?: ""
        set(value) { prefs.edit().putString("empresa:$server", value).apply() }

    private fun key(): SecretKey {
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (store.getKey("conformados-device", null) as? SecretKey)?.let { return it }
        return KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore").run {
            init(KeyGenParameterSpec.Builder("conformados-device", KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).build())
            generateKey()
        }
    }

    @Synchronized fun credentials(base: String): RegistroIdentity {
        val id = MessageDigest.getInstance("SHA-256").digest(base.toByteArray()).joinToString("") { "%02x".format(it) }
        val encoded = prefs.getString("identity:$id", null)
        if (encoded != null) {
            val parts = encoded.split(":")
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, Base64.decode(parts[1], Base64.NO_WRAP)))
            return RegistroIdentity(parts[0], String(cipher.doFinal(Base64.decode(parts[2], Base64.NO_WRAP))))
        }
        val installId = UUID.randomUUID().toString()
        val secret = Base64.encodeToString(ByteArray(32).also { SecureRandom().nextBytes(it) }, Base64.URL_SAFE or Base64.NO_WRAP or Base64.NO_PADDING)
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, key())
        val encrypted = cipher.doFinal(secret.toByteArray())
        check(prefs.edit().putString("identity:$id", "$installId:${Base64.encodeToString(cipher.iv, Base64.NO_WRAP)}:${Base64.encodeToString(encrypted, Base64.NO_WRAP)}").commit())
        return RegistroIdentity(installId, secret)
    }

    companion object {
        fun normalizeServer(raw: String): String {
            val url = raw.trim().toHttpUrlOrNull() ?: error("Ingresa una URL HTTPS valida.")
            val localDemo = BuildConfig.DEBUG && url.scheme == "http" && url.host == "127.0.0.1" && url.port == 8020
            require((url.isHttps || localDemo) && url.username.isEmpty() && url.password.isEmpty() && url.query == null && url.fragment == null && url.encodedPath == "/") {
                "Usa solo el dominio HTTPS del backend, sin rutas ni credenciales."
            }
            return url.toString()
        }
    }
}

data class RegistroIdentity(val installId: String, val secret: String)
