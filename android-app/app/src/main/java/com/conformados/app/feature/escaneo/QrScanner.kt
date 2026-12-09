package com.conformados.app.feature.escaneo

import androidx.camera.core.CameraSelector
import androidx.camera.core.ImageAnalysis
import androidx.camera.core.Preview
import androidx.camera.lifecycle.ProcessCameraProvider
import androidx.camera.view.PreviewView
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.viewinterop.AndroidView
import androidx.core.content.ContextCompat
import androidx.lifecycle.compose.LocalLifecycleOwner
import com.conformados.app.R
import com.conformados.app.ui.theme.AppSpace
import com.google.mlkit.vision.barcode.BarcodeScannerOptions
import com.google.mlkit.vision.barcode.BarcodeScanning
import com.google.mlkit.vision.barcode.common.Barcode
import com.google.mlkit.vision.common.InputImage
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean

@androidx.annotation.OptIn(androidx.camera.core.ExperimentalGetImage::class)
@Composable
fun QrScanner(onCode: (String) -> Unit, onManual: () -> Unit) {
    val context = LocalContext.current
    val lifecycle = LocalLifecycleOwner.current
    val previewView = remember { PreviewView(context) }
    var torch by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf(false) }
    var camera by remember { mutableStateOf<androidx.camera.core.Camera?>(null) }
    val latestCode by rememberUpdatedState(onCode)
    DisposableEffect(lifecycle) {
        val scanner = BarcodeScanning.getClient(BarcodeScannerOptions.Builder().setBarcodeFormats(Barcode.FORMAT_QR_CODE).build())
        val executor = Executors.newSingleThreadExecutor()
        val processing = AtomicBoolean(false)
        val completed = AtomicBoolean(false)
        val disposed = AtomicBoolean(false)
        val preview = Preview.Builder().build().apply { surfaceProvider = previewView.surfaceProvider }
        val analysis = ImageAnalysis.Builder().setBackpressureStrategy(ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST).build()
        var provider: ProcessCameraProvider? = null
        analysis.setAnalyzer(executor) { proxy ->
            val media = proxy.image
            if (media == null || completed.get() || !processing.compareAndSet(false, true)) {
                proxy.close()
            } else {
                scanner.process(InputImage.fromMediaImage(media, proxy.imageInfo.rotationDegrees))
                    .addOnSuccessListener { codes ->
                        codes.firstOrNull()?.rawValue?.let { if (!disposed.get() && completed.compareAndSet(false, true)) latestCode(it) }
                    }
                    .addOnFailureListener { if (!disposed.get()) error = true }
                    .addOnCompleteListener { processing.set(false); proxy.close() }
            }
        }
        val future = ProcessCameraProvider.getInstance(context)
        future.addListener({
            if (!disposed.get()) {
                try {
                    provider = future.get()
                    camera = provider?.bindToLifecycle(lifecycle, CameraSelector.DEFAULT_BACK_CAMERA, preview, analysis)
                } catch (_: Exception) { error = true }
            }
        }, ContextCompat.getMainExecutor(context))
        onDispose {
            disposed.set(true)
            camera?.cameraControl?.enableTorch(false)
            provider?.unbind(preview, analysis)
            analysis.clearAnalyzer()
            scanner.close()
            executor.shutdown()
        }
    }
    Column(Modifier.fillMaxSize(), verticalArrangement = Arrangement.spacedBy(AppSpace.medium)) {
        Text(stringResource(R.string.qr_help))
        if (camera == null && !error) LinearProgressIndicator(Modifier.fillMaxWidth())
        if (error) Text(stringResource(R.string.qr_failed), color = MaterialTheme.colorScheme.error)
        AndroidView(factory = { previewView }, modifier = Modifier.weight(1f).fillMaxWidth())
        Row(horizontalArrangement = Arrangement.spacedBy(AppSpace.small)) {
            OutlinedButton(onClick = { torch = !torch; camera?.cameraControl?.enableTorch(torch) }, enabled = camera?.cameraInfo?.hasFlashUnit() == true) {
                Text(stringResource(if (torch) R.string.torch_off else R.string.torch_on))
            }
            Button(onClick = onManual) { Text(stringResource(R.string.enter_manually)) }
        }
    }
}
