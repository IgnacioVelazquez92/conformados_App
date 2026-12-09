package com.conformados.app.feature.captura

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Canvas
import android.graphics.ColorMatrix
import android.graphics.ColorMatrixColorFilter
import android.graphics.Paint
import android.graphics.Matrix
import android.media.ExifInterface
import android.net.Uri
import com.conformados.app.data.remote.AppFailure
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.File
import java.util.UUID

/**
 * Normaliza orientacion EXIF y limita memoria/tamano sin modificar la imagen original.
 * Con `enhance` aplica auto-contraste liviano (solo fotos no escaneadas; el escaner ya mejora la imagen).
 */
class ImageProcessor(private val context: Context) {
    suspend fun prepare(uri: Uri, enhance: Boolean = false): File = withContext(Dispatchers.IO) {
        val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        context.contentResolver.openInputStream(uri).use { BitmapFactory.decodeStream(it, null, bounds) }
        if (bounds.outWidth <= 0 || bounds.outHeight <= 0) throw AppFailure("No se pudo leer la imagen. Elegi otra foto.")
        var sample = 1
        while (maxOf(bounds.outWidth, bounds.outHeight) / sample > MAX_DECODE) sample *= 2
        val original = context.contentResolver.openInputStream(uri).use {
            BitmapFactory.decodeStream(it, null, BitmapFactory.Options().apply { inSampleSize = sample })
        } ?: throw AppFailure("No se pudo leer la imagen.")
        val orientation = runCatching {
            context.contentResolver.openInputStream(uri).use { stream ->
                ExifInterface(requireNotNull(stream)).getAttributeInt(ExifInterface.TAG_ORIENTATION, ExifInterface.ORIENTATION_NORMAL)
            }
        }.getOrDefault(ExifInterface.ORIENTATION_NORMAL)
        val matrix = Matrix().apply {
            when (orientation) {
                ExifInterface.ORIENTATION_ROTATE_90 -> postRotate(90f)
                ExifInterface.ORIENTATION_ROTATE_180 -> postRotate(180f)
                ExifInterface.ORIENTATION_ROTATE_270 -> postRotate(270f)
                ExifInterface.ORIENTATION_FLIP_HORIZONTAL -> postScale(-1f, 1f)
                ExifInterface.ORIENTATION_FLIP_VERTICAL -> postScale(1f, -1f)
                ExifInterface.ORIENTATION_TRANSPOSE -> { postRotate(90f); postScale(-1f, 1f) }
                ExifInterface.ORIENTATION_TRANSVERSE -> { postRotate(270f); postScale(-1f, 1f) }
            }
        }
        val scale = minOf(1f, MAX_SIDE / maxOf(original.width, original.height))
        matrix.postScale(scale, scale)
        var transformed = Bitmap.createBitmap(original, 0, 0, original.width, original.height, matrix, true)
        if (transformed !== original) original.recycle()
        if (enhance) transformed = autoContrast(transformed)
        val file = File(context.cacheDir, "preview-${UUID.randomUUID()}.jpg")
        try {
            // Se baja calidad y luego escala solo si supera el limite de carga.
            var current = transformed
            var quality = QUALITY
            while (true) {
                file.outputStream().use { current.compress(Bitmap.CompressFormat.JPEG, quality, it) }
                if (file.length() <= MAX_BYTES) break
                if (quality > MIN_QUALITY) quality -= 10
                else {
                    if (current.width < 1200) throw AppFailure("La foto supera los 8 MB. Volve a capturarla.")
                    val smaller = Bitmap.createScaledBitmap(current, (current.width * 0.8f).toInt(), (current.height * 0.8f).toInt(), true)
                    if (current !== transformed) current.recycle()
                    current = smaller
                }
            }
            if (current !== transformed) current.recycle()
            file
        } catch (error: Exception) { file.delete(); throw error }
        finally { transformed.recycle() }
    }

    /** Estira niveles por histograma (percentiles 1-99 de luminancia) para mejorar legibilidad. */
    private fun autoContrast(src: Bitmap): Bitmap {
        val step = maxOf(1, maxOf(src.width, src.height) / 400)
        val histogram = IntArray(256)
        var total = 0
        for (y in 0 until src.height step step) for (x in 0 until src.width step step) {
            val c = src.getPixel(x, y)
            histogram[(0.299f * ((c shr 16) and 0xFF) + 0.587f * ((c shr 8) and 0xFF) + 0.114f * (c and 0xFF)).toInt().coerceIn(0, 255)]++
            total++
        }
        var low = 0; var acc = 0
        while (low < 255 && acc + histogram[low] < total * 0.01) { acc += histogram[low]; low++ }
        var high = 255; acc = 0
        while (high > 0 && acc + histogram[high] < total * 0.01) { acc += histogram[high]; high-- }
        if (high - low < 40) return src
        val gain = 255f / (high - low)
        val offset = -low * gain
        val out = Bitmap.createBitmap(src.width, src.height, Bitmap.Config.ARGB_8888)
        val paint = Paint(Paint.FILTER_BITMAP_FLAG).apply {
            colorFilter = ColorMatrixColorFilter(ColorMatrix(floatArrayOf(
                gain, 0f, 0f, 0f, offset, 0f, gain, 0f, 0f, offset, 0f, 0f, gain, 0f, offset, 0f, 0f, 0f, 1f, 0f)))
        }
        Canvas(out).drawBitmap(src, 0f, 0f, paint)
        src.recycle()
        return out
    }

    private companion object {
        const val MAX_DECODE = 4000
        const val MAX_SIDE = 2800f
        const val QUALITY = 90
        const val MIN_QUALITY = 70
        const val MAX_BYTES = 8L * 1024 * 1024
    }
}
