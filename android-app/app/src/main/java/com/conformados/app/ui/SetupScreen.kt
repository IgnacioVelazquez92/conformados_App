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
internal fun SetupScreen(state: AppState, onConnect: (String) -> Unit) {
    var url by rememberSaveable { mutableStateOf(state.server) }
    Column(Modifier.verticalScroll(rememberScrollState()).padding(vertical = AppSpace.large), verticalArrangement = Arrangement.spacedBy(AppSpace.medium)) {
        Surface(color = MaterialTheme.colorScheme.primaryContainer, shape = MaterialTheme.shapes.extraLarge, modifier = Modifier.size(72.dp)) {
            Box(contentAlignment = Alignment.Center) {
                Icon(Icons.Default.CheckCircle, contentDescription = null, Modifier.size(40.dp), tint = MaterialTheme.colorScheme.primary)
            }
        }
        Text(stringResource(R.string.setup_title), style = MaterialTheme.typography.headlineMedium)
        Text(stringResource(R.string.setup_help), style = MaterialTheme.typography.bodyLarge, color = MaterialTheme.colorScheme.onSurfaceVariant)
        Card(Modifier.fillMaxWidth(), colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceVariant.copy(alpha = 0.5f))) {
            Column(Modifier.padding(AppSpace.medium), verticalArrangement = Arrangement.spacedBy(AppSpace.medium)) {
                OutlinedTextField(value = url, onValueChange = { url = it }, label = { Text(stringResource(R.string.server_url)) },
                    placeholder = { Text("https://conformados.ejemplo.com/") }, singleLine = true, modifier = Modifier.fillMaxWidth(),
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri), enabled = !state.busy)
                Button(onClick = { onConnect(url) }, enabled = !state.busy && url.isNotBlank(), modifier = Modifier.fillMaxWidth().heightIn(min = AppSpace.touch)) {
                    Text(stringResource(R.string.connect))
                }
            }
        }
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(AppSpace.small)) {
            Icon(Icons.Default.Lock, contentDescription = null, Modifier.size(18.dp), tint = MaterialTheme.colorScheme.secondary)
            Text(stringResource(R.string.no_login), style = MaterialTheme.typography.bodySmall)
        }
    }
}
