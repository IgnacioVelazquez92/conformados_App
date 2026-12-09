package com.conformados.app.ui.theme

import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

/** Tokens compartidos: dimensiones, paleta de marca (azul profundo + teal) y tema claro/oscuro del sistema. */
object AppSpace {
    val tiny = 4.dp
    val small = 8.dp
    val medium = 16.dp
    val large = 24.dp
    val touch = 48.dp
    val contentWidth = 840.dp
    val previewHeight = 420.dp
}

/** Colores semanticos de estado, independientes del esquema de marca. */
object StatusColors {
    val success = Color(0xFF1B7F4B); val successContainer = Color(0xFFD7F2E3)
    val warning = Color(0xFF9A6200); val warningContainer = Color(0xFFFFEDC7)
    val neutral = Color(0xFF3F5A73); val neutralContainer = Color(0xFFDDE8F2)
    val successDark = Color(0xFF7DD9A5); val successContainerDark = Color(0xFF0F3D26)
    val warningDark = Color(0xFFFFC95C); val warningContainerDark = Color(0xFF4A3200)
    val neutralDark = Color(0xFFA9C6E0); val neutralContainerDark = Color(0xFF1F3347)
}

private val Light = lightColorScheme(
    primary = Color(0xFF0B3C6F), onPrimary = Color.White,
    primaryContainer = Color(0xFFD3E4FA), onPrimaryContainer = Color(0xFF001C38),
    secondary = Color(0xFF00796B), onSecondary = Color.White,
    secondaryContainer = Color(0xFFC4EFE8), onSecondaryContainer = Color(0xFF00201C),
    tertiary = Color(0xFF4B5F7A), tertiaryContainer = Color(0xFFD8E3F8),
    background = Color(0xFFF6F8FB), surface = Color(0xFFF6F8FB), onSurface = Color(0xFF191C20),
    surfaceVariant = Color(0xFFDFE3EB), onSurfaceVariant = Color(0xFF42474F), outline = Color(0xFF727780),
    error = Color(0xFFB3261E), errorContainer = Color(0xFFF9DEDC), onErrorContainer = Color(0xFF410E0B),
)
private val Dark = darkColorScheme(
    primary = Color(0xFFA4C8FF), onPrimary = Color(0xFF00315C),
    primaryContainer = Color(0xFF004880), onPrimaryContainer = Color(0xFFD3E4FA),
    secondary = Color(0xFF6FD6C6), onSecondary = Color(0xFF003731),
    secondaryContainer = Color(0xFF005048), onSecondaryContainer = Color(0xFFC4EFE8),
    tertiary = Color(0xFFB4C8E4), tertiaryContainer = Color(0xFF334862),
    background = Color(0xFF101418), surface = Color(0xFF101418), onSurface = Color(0xFFE1E2E8),
    surfaceVariant = Color(0xFF42474F), onSurfaceVariant = Color(0xFFC2C7D0), outline = Color(0xFF8C919A),
    error = Color(0xFFFFB4AB), errorContainer = Color(0xFF93000A), onErrorContainer = Color(0xFFFFDAD6),
)

private val AppShapes = Shapes(
    extraSmall = RoundedCornerShape(8.dp), small = RoundedCornerShape(12.dp), medium = RoundedCornerShape(16.dp),
    large = RoundedCornerShape(20.dp), extraLarge = RoundedCornerShape(28.dp),
)

private val base = Typography()
private val AppTypography = Typography(
    headlineMedium = base.headlineMedium.copy(fontWeight = FontWeight.Bold, fontSize = 28.sp, lineHeight = 34.sp),
    titleLarge = base.titleLarge.copy(fontWeight = FontWeight.SemiBold),
    titleMedium = base.titleMedium.copy(fontWeight = FontWeight.SemiBold),
    labelLarge = base.labelLarge.copy(fontWeight = FontWeight.SemiBold, fontSize = 15.sp),
    bodyLarge = TextStyle(fontSize = 16.sp, lineHeight = 24.sp),
)

@Composable
fun ConformadosTheme(content: @Composable () -> Unit) {
    MaterialTheme(colorScheme = if (isSystemInDarkTheme()) Dark else Light, shapes = AppShapes, typography = AppTypography, content = content)
}
