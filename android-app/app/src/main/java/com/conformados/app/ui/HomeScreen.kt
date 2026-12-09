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
internal fun HomeScreen(state: AppState, envios: List<LocalEnvio>, model: AppViewModel, onScan: (Boolean) -> Unit) {
    var codigo by rememberSaveable { mutableStateOf("") }
    var hojaCodigo by rememberSaveable { mutableStateOf("") }
    var showHoja by rememberSaveable { mutableStateOf(false) }
    var companyMenu by remember { mutableStateOf(false) }
    LazyColumn(verticalArrangement = Arrangement.spacedBy(AppSpace.medium), contentPadding = PaddingValues(vertical = AppSpace.medium)) {
        item {
            Text(stringResource(R.string.home_title), style = MaterialTheme.typography.headlineMedium, color = MaterialTheme.colorScheme.primary)
            Spacer(Modifier.height(AppSpace.tiny))
            Text(stringResource(R.string.home_help), style = MaterialTheme.typography.bodyLarge, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        item {
            Box {
                FilledTonalButton(onClick = { companyMenu = true }, enabled = state.empresas.isNotEmpty() && !state.busy,
                    modifier = Modifier.fillMaxWidth().heightIn(min = AppSpace.touch)) {
                    Icon(Icons.Default.AccountBox, contentDescription = null, Modifier.size(20.dp))
                    Spacer(Modifier.width(AppSpace.small))
                    Text(state.empresas.firstOrNull { it.slug == state.empresa }?.name ?: state.empresa.ifEmpty { stringResource(R.string.no_company) }, Modifier.weight(1f))
                    Icon(Icons.Default.ArrowDropDown, contentDescription = null)
                }
                DropdownMenu(expanded = companyMenu, onDismissRequest = { companyMenu = false }) {
                    state.empresas.forEach { empresa -> DropdownMenuItem(text = { Text(empresa.name) }, onClick = { model.empresa(empresa.slug); companyMenu = false }) }
                }
            }
        }
        if (state.empresas.isEmpty()) item {
            Text(stringResource(R.string.company_offline))
            OutlinedButton(onClick = { model.connect(state.server) }, enabled = !state.busy) {
                Icon(Icons.Default.Refresh, contentDescription = null, Modifier.size(18.dp)); Spacer(Modifier.width(AppSpace.small)); Text(stringResource(R.string.retry))
            }
        }
        item {
            Card(Modifier.fillMaxWidth(), colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant.copy(alpha = 0.5f))) {
                Column(Modifier.padding(AppSpace.medium), verticalArrangement = Arrangement.spacedBy(AppSpace.small)) {
                    Text(stringResource(R.string.manual_title), style = MaterialTheme.typography.titleMedium)
                    OutlinedTextField(value = codigo, onValueChange = { codigo = it }, label = { Text(stringResource(R.string.remito_number)) }, singleLine = true,
                        supportingText = { Text(stringResource(R.string.remito_example)) }, modifier = Modifier.fillMaxWidth(), enabled = !state.busy)
                    FilledTonalButton(onClick = { model.resolve(codigo) }, enabled = !state.busy && codigo.isNotBlank() && state.empresa.isNotEmpty(),
                        modifier = Modifier.heightIn(min = AppSpace.touch)) {
                        Icon(Icons.Default.Search, contentDescription = null, Modifier.size(18.dp)); Spacer(Modifier.width(AppSpace.small)); Text(stringResource(R.string.find_remito))
                    }
                }
            }
        }
        item {
            TextButton(onClick = { showHoja = !showHoja }, modifier = Modifier.heightIn(min = AppSpace.touch)) {
                Text(stringResource(R.string.open_route)); Icon(if (showHoja) Icons.Default.KeyboardArrowUp else Icons.Default.KeyboardArrowDown, contentDescription = null)
            }
            if (showHoja) Column(verticalArrangement = Arrangement.spacedBy(AppSpace.small)) {
                Text(stringResource(R.string.route_optional))
                OutlinedTextField(value = hojaCodigo, onValueChange = { hojaCodigo = it }, label = { Text(stringResource(R.string.route_code)) }, modifier = Modifier.fillMaxWidth(), enabled = !state.busy)
                Row(horizontalArrangement = Arrangement.spacedBy(AppSpace.small)) {
                    OutlinedButton(onClick = { onScan(true) }, enabled = !state.busy && state.empresa.isNotEmpty(), modifier = Modifier.heightIn(min = AppSpace.touch)) { Text(stringResource(R.string.scan_route)) }
                    TextButton(onClick = { model.resolve(hojaCodigo, hoja = true) }, enabled = !state.busy && hojaCodigo.isNotBlank(), modifier = Modifier.heightIn(min = AppSpace.touch)) { Text(stringResource(R.string.open)) }
                }
            }
        }
        state.hoja?.let { hoja ->
            item { Text(stringResource(R.string.route_heading, hoja.hoja.numero), style = MaterialTheme.typography.titleLarge) }
            items(hoja.remitos, key = { it.id }) { remito ->
                ElevatedCard(onClick = { model.open(remito) }, modifier = Modifier.fillMaxWidth()) {
                    Column(Modifier.padding(AppSpace.medium), verticalArrangement = Arrangement.spacedBy(AppSpace.small)) {
                        Text(remito.numero, style = MaterialTheme.typography.titleMedium)
                        Text(remito.cliente, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        if (remito.tieneEvidencia) StatusChip(stringResource(R.string.has_evidence), StatusTone.SUCCESS, Icons.Default.CheckCircle)
                        else StatusChip(stringResource(R.string.no_evidence), StatusTone.NEUTRAL, Icons.Default.Info)
                    }
                }
            }
        }
        item {
            val pending = envios.count { it.estado == "en_cola" || it.estado == "enviando" }
            Text(stringResource(R.string.pending_count, pending), style = MaterialTheme.typography.bodySmall)
            Text(stringResource(R.string.camera_benefit), style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}
