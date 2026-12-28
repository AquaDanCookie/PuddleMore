use std::env;
use std::path::Path;

fn main() {
    link_taglib();
    #[cfg(windows)]
    windows_resources();
}

/// TAGLIB_STATIC_DIR is the prefix build-taglib.sh installed into. Without it
/// the system's shared TagLib is used.
fn link_taglib() {
    println!("cargo:rerun-if-env-changed=TAGLIB_STATIC_DIR");
    let Some(prefix) = env::var_os("TAGLIB_STATIC_DIR") else {
        println!("cargo:rustc-link-lib=tag_c");
        return;
    };
    let msvc = env::var("CARGO_CFG_TARGET_ENV").as_deref() == Ok("msvc");
    let lib = Path::new(&prefix).join("lib");
    println!("cargo:rustc-link-search=native={}", lib.display());
    println!("cargo:rustc-link-lib=static=tag_c");
    println!("cargo:rustc-link-lib=static=tag");
    println!(
        "cargo:rustc-link-lib=static={}",
        if msvc { "zlibstatic" } else { "z" }
    );
    if !msvc {
        println!("cargo:rustc-link-lib=stdc++");
    }
}

#[cfg(windows)]
fn windows_resources() {
    println!("cargo:rerun-if-changed=assets/PuddleMore.ico");
    let mut resource = winresource::WindowsResource::new();
    resource
        .set_icon("assets/PuddleMore.ico")
        .set("ProductName", "PuddleMore")
        .set("FileDescription", "PuddleMore metadata helper");
    resource.compile().expect("embed the icon and version info");
}
