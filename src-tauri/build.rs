fn main() {
    println!("cargo:rerun-if-env-changed=VE_UPDATER_PUBKEY");
    tauri_build::build()
}
