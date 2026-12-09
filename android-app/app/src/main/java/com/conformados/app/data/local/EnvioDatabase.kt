package com.conformados.app.data.local

import android.content.Context
import androidx.room.*
import kotlinx.coroutines.flow.Flow

/** Solo cola temporal del telefono; las evidencias definitivas viven en el bucket. */
@Entity(tableName = "envios")
data class LocalEnvio(
    @PrimaryKey val uploadId: String,
    val server: String, val empresa: String, val remitoId: Long, val remitoJson: String,
    val tipo: String, val archivo: String?, val comentario: String, val motivo: String = "",
    val permitirDuplicada: Boolean = false, val estado: String = "en_cola",
    val error: String = "", val createdAt: Long = System.currentTimeMillis(),
    val serverId: Long? = null, val lastNotice: String = "",
)

@Dao
interface EnvioDao {
    @Query("SELECT * FROM envios WHERE server = :server ORDER BY createdAt DESC") fun observe(server: String): Flow<List<LocalEnvio>>
    @Query("SELECT * FROM envios WHERE estado IN ('en_cola', 'enviando') ORDER BY createdAt") suspend fun pendientes(): List<LocalEnvio>
    @Query("SELECT * FROM envios WHERE uploadId = :id") suspend fun get(id: String): LocalEnvio?
    @Upsert suspend fun save(row: LocalEnvio)
}

@Database(entities = [LocalEnvio::class], version = 1, exportSchema = true)
abstract class EnvioDatabase : RoomDatabase() {
    abstract fun envios(): EnvioDao
    companion object {
        fun open(context: Context): EnvioDatabase = Room.databaseBuilder(context, EnvioDatabase::class.java, "cola-conformados.db").build()
    }
}
