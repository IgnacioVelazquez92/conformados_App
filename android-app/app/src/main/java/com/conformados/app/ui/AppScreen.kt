package com.conformados.app.ui

import android.content.Intent
import android.graphics.BitmapFactory
import android.net.Uri
import android.provider.Settings
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.automirrored.filled.List
import androidx.compose.material.icons.filled.Home
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material.icons.filled.Search
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.foundation.text.KeyboardOptions
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.conformados.app.R
import com.conformados.app.data.local.LocalEnvio
import com.conformados.app.data.remote.RemitoDto
import com.conformados.app.feature.*
import com.conformados.app.feature.escaneo.QrScanner
import com.conformados.app.ui.theme.AppSpace
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun AppScreen(model: AppViewModel, onScan: (Boolean) -> Unit, onDocument: () -> Unit, onNotifications: () -> Unit) {
    val state by model.state.collectAsStateWithLifecycle()
    val envios by model.envios.collectAsStateWithLifecycle()
    val context = LocalContext.current
    BackHandler(enabled = state.screen != Screen.HOME && !state.busy) { model.navigate(Screen.HOME) }
    Scaffold(
        topBar = {
            TopAppBar(title = { Text(stringResource(R.string.app_name), style = MaterialTheme.typography.titleLarge) },
                colors = TopAppBarDefaults.topAppBarColors(containerColor = MaterialTheme.colorScheme.primary, titleContentColor = MaterialTheme.colorScheme.onPrimary,
                    navigationIconContentColor = MaterialTheme.colorScheme.onPrimary, actionIconContentColor = MaterialTheme.colorScheme.onPrimary),
                navigationIcon = {
                    if (state.screen in listOf(Screen.DETAIL, Screen.QR)) IconButton(onClick = { model.navigate(Screen.HOME) }, enabled = !state.busy) {
                        Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = stringResource(R.string.back))
                    }
                }, actions = {
                    if (state.screen != Screen.SETUP) IconButton(onClick = { model.navigate(Screen.SETUP) }, enabled = !state.busy) {
                        Icon(Icons.Default.Settings, contentDescription = stringResource(R.string.settings))
                    }
                })
        },
        bottomBar = {
            if (state.screen != Screen.QR && state.screen != Screen.DETAIL) Column {
                if (state.screen == Screen.HOME) Surface(tonalElevation = AppSpace.tiny) {
                    Button(onClick = { onScan(false) }, enabled = !state.busy,
                        modifier = Modifier.fillMaxWidth().padding(AppSpace.medium).heightIn(min = 56.dp)) {
                        Icon(Icons.Default.Search, contentDescription = null, Modifier.size(22.dp))
                        Spacer(Modifier.width(AppSpace.small))
                        Text(stringResource(R.string.scan_remito), style = MaterialTheme.typography.titleMedium)
                    }
                }
                if (state.server.isNotEmpty()) NavigationBar {
                    NavigationBarItem(selected = state.screen == Screen.HOME, onClick = { model.navigate(Screen.HOME) },
                        icon = { Icon(Icons.Default.Home, contentDescription = null) }, label = { Text(stringResource(R.string.deliver)) })
                    NavigationBarItem(selected = state.screen == Screen.HISTORY, onClick = { model.navigate(Screen.HISTORY); model.refreshNow() },
                        icon = { Icon(Icons.AutoMirrored.Filled.List, contentDescription = null) }, label = { Text(stringResource(R.string.my_submissions)) })
                }
            }
        },
    ) { insets ->
        Column(Modifier.padding(insets).widthIn(max = AppSpace.contentWidth).fillMaxSize().padding(horizontal = AppSpace.medium)) {
            if (state.busy) LinearProgressIndicator(Modifier.fillMaxWidth())
            if (state.message.isNotEmpty()) MessageCard(state.message, state.success)
            when (state.screen) {
                Screen.SETUP -> SetupScreen(state, model::connect)
                Screen.HOME -> HomeScreen(state, envios, model, onScan)
                Screen.DETAIL -> DetailScreen(state, model, onDocument)
                Screen.HISTORY -> HistoryScreen(envios, state.refreshError, model, onNotifications)
                Screen.QR -> QrScanner(onCode = { model.resolve(it, state.scanHoja) }, onManual = { model.navigate(Screen.HOME) })
            }
        }
    }
    if (state.choices.isNotEmpty()) AlertDialog(
        onDismissRequest = model::dismissChoices,
        title = { Text(stringResource(R.string.choose_route)) },
        text = {
            Column {
                Text(stringResource(R.string.multiple_routes))
                state.choices.forEach { choice -> TextButton(onClick = { model.resolve(state.codigo, hoja = state.scanHoja, hojaOid = choice.oid) }) {
                    Text(if (choice.empresa.isNotEmpty()) "${choice.numero} · ${choice.empresa}" else choice.numero)
                } }
            }
        }, confirmButton = {}, dismissButton = { TextButton(onClick = model::dismissChoices) { Text(stringResource(R.string.cancel)) } },
    )
    // Recuperacion disponible incluso tras denegar la camara permanentemente.
    if (state.message.contains("permiso de camara")) AlertDialog(
        onDismissRequest = model::clearMessage, title = { Text(stringResource(R.string.camera_permission_title)) },
        text = { Text(stringResource(R.string.camera_permission_help)) },
        confirmButton = { TextButton(onClick = {
            context.startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:${context.packageName}")))
            model.clearMessage()
        }) { Text(stringResource(R.string.open_settings)) } },
        dismissButton = { TextButton(onClick = model::clearMessage) { Text(stringResource(R.string.enter_manually)) } },
    )
}

