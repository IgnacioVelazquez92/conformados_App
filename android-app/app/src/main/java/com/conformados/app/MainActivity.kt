package com.conformados.app

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.IntentSenderRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.viewModels
import androidx.activity.compose.setContent
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.core.content.ContextCompat
import androidx.core.content.FileProvider
import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider
import com.conformados.app.feature.AppViewModel
import com.conformados.app.feature.Screen
import com.conformados.app.ui.AppScreen
import com.conformados.app.ui.theme.ConformadosTheme
import com.google.mlkit.vision.documentscanner.*
import java.io.File
import java.util.UUID

class MainActivity : ComponentActivity() {
    private val model by viewModels<AppViewModel> {
        object : ViewModelProvider.Factory {
            @Suppress("UNCHECKED_CAST")
            override fun <T : ViewModel> create(modelClass: Class<T>): T = AppViewModel((application as ConformadosApplication).repository) as T
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // El lanzador local solo puede preconfigurar el loopback de demo en APK debug.
        if (BuildConfig.DEBUG && intent.getStringExtra("servidor_prueba") == "http://127.0.0.1:8020/") {
            (application as ConformadosApplication).repository.identity.server = "http://127.0.0.1:8020/"
        }
        enableEdgeToEdge()
        setContent { ConformadosTheme { Content() } }
        if (intent.getBooleanExtra("envios", false)) model.navigate(Screen.HISTORY)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        if (intent.getBooleanExtra("envios", false)) model.navigate(Screen.HISTORY)
    }
    override fun onStart() { super.onStart(); model.foreground = true; model.refreshNow() }
    override fun onStop() { model.foreground = false; super.onStop() }

    @Composable private fun Content() {
        var cameraUri by rememberSaveable { mutableStateOf<String?>(null) }
        var pendingAction by rememberSaveable { mutableStateOf("") }
        val simplePhoto = rememberLauncherForActivityResult(ActivityResultContracts.TakePicture()) { ok ->
            if (ok) cameraUri?.let { model.image(Uri.parse(it), enhance = true) }
        }
        val gallery = rememberLauncherForActivityResult(ActivityResultContracts.GetContent()) { uri -> uri?.let { model.image(it, enhance = true) } }
        val scannerResult = rememberLauncherForActivityResult(ActivityResultContracts.StartIntentSenderForResult()) { result ->
            if (result.resultCode == RESULT_OK) {
                GmsDocumentScanningResult.fromActivityResultIntent(result.data)?.pages?.firstOrNull()?.imageUri?.let { model.image(it) }
            }
        }
        val notifications = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { /* Siempre se pueden consultar los estados. */ }
        fun cameraPhoto() {
            try {
                val directory = File(cacheDir, "capturas").apply { mkdirs() }
                val uri = FileProvider.getUriForFile(this, "$packageName.files", File(directory, "${UUID.randomUUID()}.jpg"))
                cameraUri = uri.toString()
                simplePhoto.launch(uri)
            } catch (_: Exception) { model.captureError() }
        }
        val cameraPermission = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
            if (granted) {
                if (pendingAction == "photo") cameraPhoto() else model.scan(pendingAction == "hoja")
            } else model.permissionDenied(pendingAction == "photo")
        }
        fun useCamera(action: String) {
            pendingAction = action
            if (ContextCompat.checkSelfPermission(this, Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) {
                if (action == "photo") cameraPhoto() else model.scan(action == "hoja")
            } else cameraPermission.launch(Manifest.permission.CAMERA)
        }
        AppScreen(
            model = model,
            onScan = { hoja -> useCamera(if (hoja) "hoja" else "remito") },
            onSimplePhoto = { useCamera("photo") }, onGallery = { gallery.launch("image/*") },
            onDocument = {
                val options = GmsDocumentScannerOptions.Builder().setPageLimit(1).setGalleryImportAllowed(true)
                    .setResultFormats(GmsDocumentScannerOptions.RESULT_FORMAT_JPEG).setScannerMode(GmsDocumentScannerOptions.SCANNER_MODE_FULL).build()
                GmsDocumentScanning.getClient(options).getStartScanIntent(this)
                    .addOnSuccessListener { scannerResult.launch(IntentSenderRequest.Builder(it).build()) }
                    .addOnFailureListener { model.scannerUnavailable(); useCamera("photo") }
            },
            onNotifications = { if (Build.VERSION.SDK_INT >= 33) notifications.launch(Manifest.permission.POST_NOTIFICATIONS) },
        )
    }
}
