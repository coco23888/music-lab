plugins {
    id("com.android.application")
}

val handpanVersion = "0.2.12"

android {
    namespace = "vip.rocom.handpan"
    compileSdk = 36

    defaultConfig {
        applicationId = "vip.rocom.handpan"
        minSdk = 30
        targetSdk = 36
        versionCode = 14
        versionName = handpanVersion
    }

    buildTypes {
        release {
            isMinifyEnabled = false
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}

dependencies {
    implementation("androidx.webkit:webkit:1.12.1")
    testImplementation("junit:junit:4.13.2")
}

val syncHandpanPage = tasks.register<Copy>("syncHandpanPage") {
    into(layout.projectDirectory.dir("src/main/assets/www"))
    from(rootProject.file("page")) {
        include("index.html", "hp2.js", "play.js", "stage.js")
    }
    from(rootProject.file("../web")) {
        include("note-colors.js", "audio.js", "sheet.js", "judge.js", "style.css")
        include("assets/notes.json", "assets/audio/**", "assets/icons/**")
        include("assets/scores/builtin.js")
    }
    duplicatesStrategy = DuplicatesStrategy.EXCLUDE
    doFirst {
        layout.projectDirectory.dir("src/main/assets/www").asFile.deleteRecursively()
    }
    outputs.upToDateWhen { false }
}

tasks.named("preBuild").configure {
    dependsOn(syncHandpanPage)
}

val versionedApkDir = rootProject.layout.projectDirectory.dir("../dist")
val versionedApkName = "手碟-$handpanVersion.apk"

tasks.register("copyVersionedApk") {
    dependsOn("assembleDebug")
    doLast {
        val from = layout.buildDirectory.file("outputs/apk/debug/app-debug.apk").get().asFile
        val destDir = versionedApkDir.asFile
        destDir.mkdirs()
        val dest = destDir.resolve(versionedApkName)
        from.copyTo(dest, overwrite = true)
        println("APK: " + dest.absolutePath)
    }
}

afterEvaluate {
    tasks.named("assembleDebug").configure {
        finalizedBy("copyVersionedApk")
    }
}
