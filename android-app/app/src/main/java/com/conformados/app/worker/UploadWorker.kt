package com.conformados.app.worker

import android.content.Context
import androidx.work.*
import com.conformados.app.ConformadosApplication
import java.util.concurrent.TimeUnit

class UploadWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        val repository = (applicationContext as ConformadosApplication).repository
        var retry = false
        for (item in repository.dao.pendientes()) {
            retry = repository.upload(item) || retry
        }
        return if (retry) Result.retry() else Result.success()
    }

    companion object {
        fun schedule(context: Context) {
            val request = OneTimeWorkRequestBuilder<UploadWorker>()
                .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
                .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 30, TimeUnit.SECONDS).build()
            WorkManager.getInstance(context).enqueueUniqueWork("subir-conformados", ExistingWorkPolicy.APPEND_OR_REPLACE, request)
        }
    }
}
