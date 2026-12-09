package com.conformados.app.ui

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.List
import androidx.compose.material.icons.filled.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import com.conformados.app.R
import com.conformados.app.data.local.LocalEnvio
import com.conformados.app.data.remote.RemitoDto
import com.conformados.app.feature.*
import com.conformados.app.ui.theme.AppSpace

@Composable
internal fun HistoryScreen(rows: List<LocalEnvio>, refreshError: String, model: AppViewModel, onNotifications: () -> Unit) {
    var retry by remember { mutableStateOf<LocalEnvio?>(null) }
    var duplicate by remember { mutableStateOf(false) }
    LazyColumn(verticalArrangement = Arrangement.spacedBy(AppSpace.medium), contentPadding = PaddingValues(vertical = AppSpace.medium)) {
        item {
            Text(stringResource(R.string.my_submissions), style = MaterialTheme.typography.headlineMedium, color = MaterialTheme.colorScheme.primary)
            Row(horizontalArrangement = Arrangement.spacedBy(AppSpace.small)) {
                FilledTonalButton(onClick = model::refreshNow, modifier = Modifier.heightIn(min = AppSpace.touch)) {
                    Icon(Icons.Default.Refresh, contentDescription = null, Modifier.size(18.dp)); Spacer(Modifier.width(AppSpace.small)); Text(stringResource(R.string.refresh))
                }
                TextButton(onClick = onNotifications, modifier = Modifier.heightIn(min = AppSpace.touch)) {
                    Icon(Icons.Default.Notifications, contentDescription = null, Modifier.size(18.dp)); Spacer(Modifier.width(AppSpace.small)); Text(stringResource(R.string.enable_notices))
                }
            }
        }
        if (refreshError.isNotEmpty()) item { MessageCard(refreshError); Text(stringResource(R.string.saved_states)) }
        if (rows.isEmpty()) item {
            Text(stringResource(R.string.no_submissions))
            Button(onClick = { model.navigate(Screen.HOME) }, modifier = Modifier.heightIn(min = AppSpace.touch)) { Text(stringResource(R.string.first_submission)) }
        }
        items(rows, key = { it.uploadId }) { row ->
            val remito = remember(row.remitoJson) { model.repository.gson.fromJson(row.remitoJson, RemitoDto::class.java) }
            ElevatedCard(Modifier.fillMaxWidth()) {
                Column(Modifier.padding(AppSpace.medium), verticalArrangement = Arrangement.spacedBy(AppSpace.small)) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Column(Modifier.weight(1f)) {
                            Text(remito.numero, style = MaterialTheme.typography.titleLarge)
                            Text(remito.cliente, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                    }
                    StatusChip(statusLabel(row.estado), statusTone(row.estado), statusIcon(row.estado))
                    Text(java.text.DateFormat.getDateTimeInstance(java.text.DateFormat.SHORT, java.text.DateFormat.SHORT).format(java.util.Date(row.createdAt)), style = MaterialTheme.typography.bodySmall)
                    if (row.comentario.isNotEmpty()) Text(row.comentario)
                    if (row.motivo.isNotEmpty()) Text(row.motivo.replace('_', ' '))
                    if (row.error.isNotEmpty()) Text(row.error, color = MaterialTheme.colorScheme.error)
                    if (row.estado in listOf("error", "en_cola")) OutlinedButton(onClick = { retry = row; duplicate = false }, modifier = Modifier.heightIn(min = AppSpace.touch)) {
                        Icon(Icons.Default.Refresh, contentDescription = null, Modifier.size(18.dp)); Spacer(Modifier.width(AppSpace.small)); Text(stringResource(R.string.retry))
                    }
                    if (row.estado in listOf("observada", "rechazada")) Button(onClick = { model.reopen(row) }, modifier = Modifier.heightIn(min = AppSpace.touch)) { Text(stringResource(R.string.capture_again)) }
                }
            }
        }
    }
    retry?.let { row -> AlertDialog(onDismissRequest = { retry = null }, title = { Text(stringResource(R.string.retry_submission)) },
        text = {
            Column {
                Text(stringResource(R.string.photo_preserved))
                if (row.tipo == "evidencia") CheckLine(duplicate, { duplicate = it }, stringResource(R.string.confirm_duplicate))
            }
        },
        confirmButton = { TextButton(onClick = { model.retry(row, duplicate); retry = null }) { Text(stringResource(R.string.retry)) } },
        dismissButton = { TextButton(onClick = { retry = null }) { Text(stringResource(R.string.cancel)) } },
    ) }
}

internal fun statusTone(status: String) = when (status) {
    "validada" -> StatusTone.SUCCESS
    "pendiente_revision", "intento_fallido" -> StatusTone.WARNING
    "observada", "rechazada" -> StatusTone.ERROR
    "en_cola", "enviando" -> StatusTone.NEUTRAL
    else -> StatusTone.ERROR
}

internal fun statusIcon(status: String) = when (status) {
    "validada" -> Icons.Default.CheckCircle
    "pendiente_revision", "intento_fallido" -> Icons.Default.Info
    "en_cola", "enviando" -> Icons.Default.Send
    else -> Icons.Default.Warning
}

@Composable
internal fun statusLabel(status: String): String = stringResource(when (status) {
    "en_cola" -> R.string.status_queued
    "enviando" -> R.string.status_sending
    "pendiente_revision" -> R.string.status_pending
    "validada" -> R.string.status_validated
    "observada" -> R.string.status_observed
    "rechazada" -> R.string.status_rejected
    "intento_fallido" -> R.string.status_attempt
    else -> R.string.status_error
})
