fn main(){
 println!("cargo:rerun-if-changed=overlay.c");
 println!("cargo:rerun-if-changed=ui");
 cc::Build::new().file("overlay.c").compile("nova_overlay");
 println!("cargo:rustc-link-lib=gdi32");
 println!("cargo:rustc-link-lib=user32");
 tauri_build::build()
}
