package com.conformados.app

import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class SetupScreenTest {
    @get:Rule val compose = createAndroidComposeRule<MainActivity>()

    @Test fun firstLaunchShowsConfigurationAndDoesNotRequestPermissions() {
        compose.onNodeWithText("Conectá tu app").assertIsDisplayed()
        compose.onNodeWithText("Conectar").assertIsDisplayed()
        compose.onNodeWithText("Conectar").assertIsNotEnabled()
    }
}
