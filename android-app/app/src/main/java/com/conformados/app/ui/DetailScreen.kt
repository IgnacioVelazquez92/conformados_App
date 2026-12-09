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
internal fun DetailScreen(state: AppState, model: AppViewModel, onDocument: () -> Unit, onSimplePhoto: () -> Unit, onGallery: () -> Unit) {
    val remito = state.remito ?: return
    var confirmed by rememberSaveable(remito.id, state.preview) { mutableStateOf(false) }
    var duplicate by rememberSaveable(remito.id) { mutableStateOf(false) }
    var comment by rememberSaveable(remito.id) { mutableStateOf("") }
    var notDelivered by rememberSaveable(remito.id) { mutableStateOf(false) }
    var reason by rememberSaveable(remito.id) { mutableStateOf("cliente_ausente") }
    var reasonsExpanded by remember { mutableStateOf(false) }
    Column(Modifier.fillMaxSize()) {
        Column(Modifier.weight(1f).verticalScroll(rememberScrollState()).padding(top = AppSpace.small), verticalArrangement = Arrangement.spacedBy(AppSpace.medium)) {
            Card(Modifier.fillMaxWidth(), colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.primaryContainer)) {
                Column(Modifier.padding(AppSpace.medium), verticalArrangement = Arrangement.spacedBy(AppSpace.tiny)) {
                    Text(remito.numero, style = MaterialTheme.typography.headlineMedium, color = MaterialTheme.colorScheme.onPrimaryContainer)
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(AppSpace.small)) {
                        Icon(Icons.Default.Person, contentDescription = null, Modifier.size(20.dp))
                        Text(remito.cliente, style = MaterialTheme.typography.titleMedium)
                    }
                    if (remito.subcliente.isNotEmpty()) Text(remito.subcliente)
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(AppSpace.small)) {
                        Icon(Icons.Default.LocationOn, contentDescription = null, Modifier.size(20.dp))
                        Text(remito.direccion)
                    }
                    Text(stringResource(R.string.route_heading, remito.hoja.numero), style = MaterialTheme.typography.bodySmall)
                    if (remito.observacion.isNotEmpty()) Text(remito.observacion, style = MaterialTheme.typography.bodySmall)
                }
            }
            Row(verticalAlignment = Alignment.CenterVertically) {
                Switch(checked = notDelivered, onCheckedChange = { notDelivered = it }, enabled = !state.busy)
                Text(stringResource(R.string.not_delivered), Modifier.padding(horizontal = AppSpace.small))
            }
            if (notDelivered) {
                val reasons = listOf("cliente_ausente", "fuera_de_horario", "direccion_incorrecta", "cliente_rechaza_entrega", "falta_documentacion", "acceso_restringido", "otro")
                val labels = androidx.compose.ui.res.stringArrayResource(R.array.delivery_reasons)
                Box {
                    OutlinedButton(onClick = { reasonsExpanded = true }, modifier = Modifier.heightIn(min = AppSpace.touch)) { Text(labels[reasons.indexOf(reason)]) }
                    DropdownMenu(expanded = reasonsExpanded, onDismissRequest = { reasonsExpanded = false }) {
                        reasons.forEachIndexed { i, value -> DropdownMenuItem(text = { Text(labels[i]) }, onClick = { reason = value; reasonsExpanded = false }) }
                    }
                }
            } else {
                Button(onClick = onDocument, enabled = !state.busy, modifier = Modifier.fillMaxWidth().heightIn(min = 56.dp)) {
                    Icon(Icons.Default.Create, contentDescription = null, Modifier.size(22.dp))
                    Spacer(Modifier.width(AppSpace.small))
                    Text(stringResource(R.string.capture_document), style = MaterialTheme.typography.titleMedium)
                }
                Text(stringResource(R.string.scanner_help), style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                Row(horizontalArrangement = Arrangement.spacedBy(AppSpace.small)) {
                    OutlinedButton(onClick = onSimplePhoto, enabled = !state.busy, modifier = Modifier.heightIn(min = AppSpace.touch)) { Text(stringResource(R.string.simple_camera)) }
                    TextButton(onClick = onGallery, enabled = !state.busy, modifier = Modifier.heightIn(min = AppSpace.touch)) { Text(stringResource(R.string.choose_photo)) }
                }
                state.preview?.let { path ->
                    PreviewImage(path)
                    Card(Modifier.fillMaxWidth(), colors = CardDefaults.cardColors(containerColor = StatusWarningContainer())) {
                        Row(Modifier.padding(AppSpace.medium), horizontalArrangement = Arrangement.spacedBy(AppSpace.small)) {
                            Icon(Icons.Default.Warning, contentDescription = null)
                            Text(stringResource(R.string.legibility_warning), style = MaterialTheme.typography.bodyMedium)
                        }
                    }
                    CheckLine(confirmed, { confirmed = it }, stringResource(R.string.confirm_legibility), !state.busy)
                }
                if (remito.tieneEvidencia) {
                    Text(stringResource(R.string.duplicate_warning), style = MaterialTheme.typography.titleSmall)
                    CheckLine(duplicate, { duplicate = it }, stringResource(R.string.confirm_duplicate), !state.busy)
                }
            }
            OutlinedTextField(value = comment, onValueChange = { comment = it.take(2000) }, label = { Text(stringResource(R.string.comment_optional)) }, modifier = Modifier.fillMaxWidth(), enabled = !state.busy)
            Spacer(Modifier.height(AppSpace.small))
        }
        Button(onClick = { model.submit(comment, duplicate, if (notDelivered) reason else "") },
            enabled = !state.busy && (notDelivered || (confirmed && state.preview != null && (!remito.tieneEvidencia || duplicate))),
            modifier = Modifier.fillMaxWidth().padding(vertical = AppSpace.medium).heightIn(min = 56.dp)) {
            Icon(if (notDelivered) Icons.Default.Check else Icons.Default.Send, contentDescription = null, Modifier.size(20.dp))
            Spacer(Modifier.width(AppSpace.small))
            Text(stringResource(if (notDelivered) R.string.save_attempt else R.string.send_evidence), style = MaterialTheme.typography.titleMedium)
        }
    }
}

@Composable
private fun StatusWarningContainer() = if (androidx.compose.foundation.isSystemInDarkTheme()) com.conformados.app.ui.theme.StatusColors.warningContainerDark else com.conformados.app.ui.theme.StatusColors.warningContainer
