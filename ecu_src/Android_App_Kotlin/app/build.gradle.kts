plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

fun prop(name: String, default: String = ""): String = (project.findProperty(name) as String?) ?: default

android {
    namespace = "com.motorboy.ecu"
    compileSdk = 34

    defaultConfig {
        applicationId = "com.motorboy.ecu"
        minSdk = 26
        targetSdk = 34
        versionCode = 42
        versionName = "@@VERSION@@"

        buildConfigField("String", "MB_OTA_URL", "\"${prop("MB_OTA_URL")}\"")
    }

    buildFeatures {
        buildConfig = true
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            // Signed with the debug key so `assembleRelease` yields an installable APK.
            // Replace with your own keystore for Play Store distribution.
            signingConfig = signingConfigs.getByName("debug")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
}

dependencies {
    implementation("androidx.core:core-ktx:1.13.1")
    implementation("androidx.appcompat:appcompat:1.7.0")
    // USB-OTG provisioning: talks to the ESP8266 USB serial port (CP210x / CH340 / FTDI / PL2303).
    // v3.8.1: exact JitPack tag (v-prefixed) and built with compileSdk 34, matching this app
    // (3.12.0 requires compileSdk 35 -> checkDebugAarMetadata fails).
    implementation("com.github.mik3y:usb-serial-for-android:v3.8.1")
}
