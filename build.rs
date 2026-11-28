fn main() {
    println!("cargo:rerun-if-changed=native/control.c");
    println!("cargo:rerun-if-changed=native/session.c");
    if std::env::var_os("CARGO_FEATURE_PULSE").is_some() {
        println!("cargo:rerun-if-changed=native/pulse.c");
        let lib = pkg_config::Config::new().probe("libpulse")
            .expect("Install libpulse development headers");
        let mut build = cc::Build::new();
        build.file("native/pulse.c").warnings(true);
        for path in lib.include_paths { build.include(path); }
        build.compile("bam_pulse_control");
    }
    if std::env::var_os("CARGO_FEATURE_NATIVE").is_none() { return; }
    let lib = pkg_config::Config::new()
        .probe("libpipewire-0.3")
        .expect("Install libpipewire-0.3 development headers");
    let mut build = cc::Build::new();
    build.file("native/control.c").file("native/session.c").warnings(true);
    for path in lib.include_paths { build.include(path); }
    build.compile("bam_pw_control");
}
