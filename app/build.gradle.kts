plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.kotlin.compose)
    // alias(libs.plugins.kotlin.serialization) // Unused: JSON handled by org.json
}

fun prop(name: String, default: String = ""): String =
    (project.findProperty(name) as String?) ?: System.getenv(name) ?: default

android {
    namespace = "com.motorboy.ecu"
    compileSdk = 36

    defaultConfig {
        applicationId = "com.aistudio.motorboyecu.mb41kx"
        minSdk = 26
        targetSdk = 36
        versionCode = 41
        versionName = "4.1.0"

        buildConfigField("String", "MB_OTA_URL", "\"${prop("MB_OTA_URL")}\"")
    }

    signingConfigs {
        getByName("debug") {
            // Use the shared debug.keystore at the repo root when present (stable signing
            // across machines); otherwise fall back to the default debug keystore so a
            // fresh clone / CI can still build without extra setup.
            val shared = rootProject.file("debug.keystore")
            if (shared.exists()) {
                storeFile = shared
                storePassword = "android"
                keyAlias = "androiddebugkey"
                keyPassword = "android"
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            signingConfig = signingConfigs.getByName("debug")
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro"
            )
        }
        debug {
            signingConfig = signingConfigs.getByName("debug")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    buildFeatures {
        compose = true
        buildConfig = true
    }
}

dependencies {
    implementation(libs.androidx.core.ktx)
    implementation(libs.androidx.lifecycle.runtime.ktx)
    implementation(libs.androidx.lifecycle.runtime.compose)
    implementation(libs.androidx.lifecycle.viewmodel.compose)
    implementation(libs.androidx.activity.compose)
    implementation(platform(libs.androidx.compose.bom))
    implementation(libs.androidx.ui)
    implementation(libs.androidx.ui.graphics)
    // implementation(libs.androidx.ui.tooling.preview) // Unused
    implementation(libs.androidx.material3)
    implementation(libs.androidx.material.icons.extended)
    // implementation(libs.kotlinx.serialization.json) // Unused
    implementation(libs.coil.compose)
    // USB-OTG provisioning talks to the box over the USB serial port (CH340/CP210x/FTDI/PL2303).
    // v3.8.1: exact JitPack tag (v-prefixed), built with compileSdk 34 (3.12.0 requires 35).
    implementation(libs.usb.serial.for.android)
}
