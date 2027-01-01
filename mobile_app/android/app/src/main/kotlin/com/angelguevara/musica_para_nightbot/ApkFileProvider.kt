package com.angelguevara.musica_para_nightbot

import android.content.ContentProvider
import android.content.ContentValues
import android.database.Cursor
import android.database.MatrixCursor
import android.net.Uri
import android.os.ParcelFileDescriptor
import android.provider.OpenableColumns
import java.io.File
import java.io.FileNotFoundException

class ApkFileProvider : ContentProvider() {
    companion object {
        const val AUTHORITY = "com.angelguevara.musicaparanightbot.apkprovider"
        val UPDATE_APK_URI: Uri = Uri.parse("content://$AUTHORITY/update.apk")
    }

    private fun getApkFile(): File {
        val dir = File(context!!.filesDir, "updates")
        return File(dir, "update.apk")
    }

    override fun onCreate(): Boolean = true

    override fun getType(uri: Uri): String = "application/vnd.android.package-archive"

    override fun openFile(uri: Uri, mode: String): ParcelFileDescriptor {
        if (uri.path != "/update.apk") {
            throw FileNotFoundException("Unsupported path: $uri")
        }
        val f = getApkFile()
        if (!f.exists()) throw FileNotFoundException("Update APK not found")
        return ParcelFileDescriptor.open(f, ParcelFileDescriptor.MODE_READ_ONLY)
    }

    override fun query(
        uri: Uri,
        projection: Array<out String>?,
        selection: String?,
        selectionArgs: Array<out String>?,
        sortOrder: String?,
    ): Cursor {
        val f = getApkFile()
        val cols = if (!projection.isNullOrEmpty()) {
            projection
        } else {
            arrayOf(OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE)
        }
        val cursor = MatrixCursor(cols, 1)
        val row = Array<Any?>(cols.size) { i ->
            when (cols[i]) {
                OpenableColumns.DISPLAY_NAME -> "MusicaParaNightbot.apk"
                OpenableColumns.SIZE -> if (f.exists()) f.length() else 0L
                else -> null
            }
        }
        cursor.addRow(row)
        return cursor
    }

    override fun insert(uri: Uri, values: ContentValues?): Uri? = null
    override fun delete(uri: Uri, selection: String?, selectionArgs: Array<out String>?): Int = 0
    override fun update(uri: Uri, values: ContentValues?, selection: String?, selectionArgs: Array<out String>?): Int = 0
}
