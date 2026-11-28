//! Experimental native PipeWire stream control; opt-in writes only.
use std::process::ExitCode;

fn usage() {
    eprintln!("Usage: bam-node-control <gain|mute> <node-id> <value> [--apply]");
    eprintln!("gain: 0.0..1.0; mute: true|false. Only application stream nodes.");
    eprintln!("Without --apply this is a dry-run and does NOT change audio.");
}

#[link(name = "bam_pw_control", kind = "static")]
#[link(name = "pipewire-0.3")]
extern "C" { fn bam_pw_set_stream_prop(node: u32, is_mute: i32, value: f32) -> i32; }

fn main() -> ExitCode {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 4 && args.len() != 5 { usage(); return ExitCode::FAILURE; }
    if args.len() == 5 && args[4] != "--apply" { usage(); return ExitCode::FAILURE; }
    let Ok(node) = args[2].parse::<u32>() else { usage(); return ExitCode::FAILURE; };
    let (is_mute, value) = match args[1].as_str() {
        "gain" => match args[3].parse::<f32>() {
            Ok(value) if value.is_finite() && (0.0..=1.0).contains(&value) => (0, value),
            _ => { usage(); return ExitCode::FAILURE; }
        },
        "mute" => match args[3].as_str() {
            "true" => (1, 1.0),
            "false" => (1, 0.0),
            _ => { usage(); return ExitCode::FAILURE; }
        },
        _ => { usage(); return ExitCode::FAILURE; }
    };
    if args.len() == 4 {
        println!("DRY RUN: node={node}, mute_field={is_mute}, value={value}");
        return ExitCode::SUCCESS;
    }
    let result = unsafe { bam_pw_set_stream_prop(node, is_mute, value) };
    if result == 0 {
        println!("Submitted SPA Props; PipeWire state NOT YET independently confirmed.");
        ExitCode::SUCCESS
    } else {
        eprintln!("PipeWire request not completed (code {result}).");
        ExitCode::FAILURE
    }
}
