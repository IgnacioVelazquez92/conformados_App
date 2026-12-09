package com.conformados.app.notification

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import com.conformados.app.MainActivity
import com.conformados.app.R
import com.conformados.app.data.remote.EnvioDto

class LocalNotices(private val context: Context) {
    fun show(envio: EnvioDto) {
        if (Build.VERSION.SDK_INT >= 33 && ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) return
        val manager = context.getSystemService(NotificationManager::class.java)
        if (Build.VERSION.SDK_INT >= 26) manager.createNotificationChannel(
            NotificationChannel("estados", "Estado de tus conformados", NotificationManager.IMPORTANCE_DEFAULT).apply { enableVibration(true) }
        )
        val intent = Intent(context, MainActivity::class.java).putExtra("envios", true)
            .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP)
        val pending = PendingIntent.getActivity(context, 0, intent, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        val text = "${envio.remito.numero}: ${envio.estado}. ${envio.comentario}"
        val notification = NotificationCompat.Builder(context, "estados").setSmallIcon(R.drawable.ic_notification)
            .setContentTitle("Conformado actualizado").setContentText(text).setStyle(NotificationCompat.BigTextStyle().bigText(text))
            .setContentIntent(pending).setAutoCancel(true).setVibrate(longArrayOf(0, 180, 80, 180)).build()
        if (NotificationManagerCompat.from(context).areNotificationsEnabled()) {
            try { NotificationManagerCompat.from(context).notify(envio.id.toInt(), notification) } catch (_: SecurityException) { /* La lista sigue actualizada. */ }
        }
    }
}
