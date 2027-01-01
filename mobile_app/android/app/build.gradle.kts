import java.io.File

plugins {
    id("com.android.application")
    id("dev.flutter.flutter-gradle-plugin")
}

android {
    namespace = "com.angelguevara.musica_para_nightbot"
    compileSdk = flutter.compileSdkVersion
    ndkVersion = flutter.ndkVersion

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    defaultConfig {
        applicationId = "com.angelguevara.musicaparanightbot"
        minSdk = 26
        targetSdk = 35
        versionCode = flutter.versionCode
        versionName = flutter.versionName
    }

    signingConfigs {
        create("release") {
            val appData = System.getenv("APPDATA") ?: ""
            val ks = File(appData, "MusicaParaNightbot/android_release.jks")
            if (ks.exists()) {
                storeFile = ks
                storePassword = System.getenv("ANDROID_KS_PASS") ?: "NightbotMod2026!"
                keyAlias = "nightbotmod"
                keyPassword = System.getenv("ANDROID_KEY_PASS") ?: "NightbotMod2026!"
            }
        }
    }

    buildTypes {
        release {
            val relCfg = signingConfigs.getByName("release")
            signingConfig = if (relCfg.storeFile?.exists() == true) relCfg else signingConfigs.getByName("debug")
            isMinifyEnabled = false
            isShrinkResources = false
        }
    }

    lint {
        checkReleaseBuilds = false
        abortOnError = false
    }
}

kotlin {
    compilerOptions {
        jvmTarget = org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17
    }
}

flutter {
    source = "../.."
}
