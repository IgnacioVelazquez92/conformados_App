package com.conformados.app

import android.app.Application
import com.conformados.app.core.IdentityStore
import com.conformados.app.data.local.EnvioDatabase
import com.conformados.app.data.repository.AppRepository

class ConformadosApplication : Application() {
    val repository by lazy { AppRepository(this, IdentityStore(this), EnvioDatabase.open(this).envios()) }
}
