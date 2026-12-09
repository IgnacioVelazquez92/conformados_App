package com.conformados.app.ui

import android.content.Intent
import android.graphics.BitmapFactory
import android.net.Uri
import android.provider.Settings
import androidx.compose.foundation.selection.toggleable
import androidx.compose.ui.semantics.Role
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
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
import androidx.compose.ui.unit.dp
import com.conformados.app.ui.theme.AppSpace
import com.conformados.app.ui.theme.StatusColors
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

@Composable
internal fun MessageCard(message: String, success: Boolean = false) {
    Card(colors = CardDefaults.cardColors(containerColor = if (success) MaterialTheme.colorScheme.secondaryContainer else MaterialTheme.colorScheme.errorContainer),
        modifier = Modifier.fillMaxWidth().padding(vertical = AppSpace.small)) {
        Text(message, Modifier.padding(AppSpace.medium))
    }
}

@Composable
internal fun CheckLine(checked: Boolean, onChecked: (Boolean) -> Unit, text: String, enabled: Boolean = true) {
    Row(Modifier.fillMaxWidth().heightIn(min = AppSpace.touch).toggleable(value = checked, enabled = enabled, role = Role.Checkbox, onValueChange = onChecked), verticalAlignment = Alignment.CenterVertically) {
        Checkbox(checked = checked, onCheckedChange = null, enabled = enabled)
        Text(text)
    }
}

@Composable
internal fun PreviewImage(path: String) {
    val bitmap by produceState<android.graphics.Bitmap?>(initialValue = null, path) {
        value = withContext(Dispatchers.IO) { BitmapFactory.decodeFile(path) }
    }
    Card(Modifier.fillMaxWidth(), elevation = CardDefaults.cardElevation(defaultElevation = 6.dp),
        colors = CardDefaults.cardColors(containerColor = androidx.compose.ui.graphics.Color.White),
        border = androidx.compose.foundation.BorderStroke(1.dp, MaterialTheme.colorScheme.outline.copy(alpha = 0.4f))) {
        bitmap?.let { Image(it.asImageBitmap(), contentDescription = stringResource(R.string.preview_description),
            modifier = Modifier.fillMaxWidth().heightIn(max = AppSpace.previewHeight).padding(AppSpace.small), contentScale = ContentScale.Fit) }
            ?: Box(Modifier.fillMaxWidth().height(AppSpace.previewHeight / 2), contentAlignment = Alignment.Center) { CircularProgressIndicator() }
    }
}

/** Chip de estado con color semantico e icono; el texto siempre acompana al color. */
@Composable
internal fun StatusChip(text: String, tone: StatusTone, icon: androidx.compose.ui.graphics.vector.ImageVector) {
    val dark = androidx.compose.foundation.isSystemInDarkTheme()
    val scheme = MaterialTheme.colorScheme
    val (bg, fg) = when (tone) {
        StatusTone.SUCCESS -> if (dark) StatusColors.successContainerDark to StatusColors.successDark else StatusColors.successContainer to StatusColors.success
        StatusTone.WARNING -> if (dark) StatusColors.warningContainerDark to StatusColors.warningDark else StatusColors.warningContainer to StatusColors.warning
        StatusTone.ERROR -> scheme.errorContainer to scheme.onErrorContainer
        StatusTone.NEUTRAL -> if (dark) StatusColors.neutralContainerDark to StatusColors.neutralDark else StatusColors.neutralContainer to StatusColors.neutral
    }
    Surface(color = bg, contentColor = fg, shape = androidx.compose.foundation.shape.RoundedCornerShape(50)) {
        Row(Modifier.padding(horizontal = AppSpace.small + AppSpace.tiny, vertical = AppSpace.tiny + 2.dp), verticalAlignment = Alignment.CenterVertically) {
            Icon(icon, contentDescription = null, Modifier.size(16.dp))
            Spacer(Modifier.width(AppSpace.tiny))
            Text(text, style = MaterialTheme.typography.labelLarge)
        }
    }
}

internal enum class StatusTone { SUCCESS, WARNING, ERROR, NEUTRAL }

/** Logo vectorial de Conformados (hoja con tilde); mismo dibujo que el icono de la app. */
@Composable
internal fun LogoMark(size: androidx.compose.ui.unit.Dp) {
    Image(androidx.compose.ui.res.painterResource(R.drawable.ic_logo), contentDescription = stringResource(R.string.app_name), modifier = Modifier.size(size))
}
